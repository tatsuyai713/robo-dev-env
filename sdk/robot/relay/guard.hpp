#pragma once
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <cstdio>
#include <string>
#include <algorithm>

// The compiler only instantiates these checks for the SDK's timestamped observations.
// A valid observation is not proof of identity. Commands have no ingress route.
enum class Sensor { odometry, pose, imu, joints, gal_yuy2, gal_gray, features };

template<class P> bool finite_vector(const P& p) {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z);
}
template<class Q> bool unit_quaternion(const Q& q) {
    double norm = q.x*q.x + q.y*q.y + q.z*q.z + q.w*q.w;
    return std::abs(norm - 1.) <= .02;
}
template<class C> bool finite_covariance(const C& c) {
    for (double x : c) if (!std::isfinite(x)) return false;
    return true;
}
template<Sensor kind, class T> bool valid_sensor(const T& msg) {
    if constexpr (kind == Sensor::joints) {
        return msg.name.size()==6 && msg.name[4]=="gimbal_joint" && msg.name[5]=="blaster_joint" &&
               msg.position.size()==6 && msg.velocity.size()==6 && finite_covariance(msg.position) &&
               finite_covariance(msg.velocity);
    } else if constexpr (kind == Sensor::gal_yuy2) {
        return msg.width==640 && msg.height==360 && msg.step==1280 &&
               msg.encoding=="yuv422_yuy2" && !msg.is_bigendian;
    } else if constexpr (kind == Sensor::gal_gray) {
        return msg.width == 640 && msg.height == 360 && msg.step == 640 &&
               msg.encoding == "mono8" && !msg.is_bigendian;
    } else if constexpr (kind == Sensor::features) {
        // S1 ball-follow pair: 20 float32 features, the model ID in frame_id.
        if (msg.width != 20 || msg.height != 1 || msg.step != 80 || msg.encoding != "32FC1" ||
            msg.is_bigendian || msg.data.size() != 80 || msg.header.frame_id.empty() ||
            msg.header.frame_id.size() > 20 ||
            msg.header.frame_id.find_first_not_of("0123456789") != std::string::npos) return false;
        for (size_t i = 0; i < 80; i += 4) {
            float value;
            std::memcpy(&value, msg.data.data() + i, 4);
            if (!std::isfinite(value)) return false;
        }
        return true;
    } else if constexpr (kind == Sensor::imu) {
        return unit_quaternion(msg.orientation) && finite_vector(msg.angular_velocity)
            && finite_vector(msg.linear_acceleration) && finite_covariance(msg.orientation_covariance)
            && finite_covariance(msg.angular_velocity_covariance) && finite_covariance(msg.linear_acceleration_covariance);
    } else if constexpr (kind == Sensor::pose) {
        return finite_vector(msg.pose.position) && unit_quaternion(msg.pose.orientation);
    } else {
        return finite_vector(msg.pose.pose.position) && unit_quaternion(msg.pose.pose.orientation)
            && finite_vector(msg.twist.twist.linear) && finite_vector(msg.twist.twist.angular)
            && finite_covariance(msg.pose.covariance) && finite_covariance(msg.twist.covariance);
    }
}

using Monotonic = std::chrono::steady_clock;

inline int64_t wall_ns() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}

struct Ingress {
    int64_t last = 0;

    template<Sensor kind, class T> bool accept(const T& msg, int64_t now) {
        const auto& stamp = msg.header.stamp;
        if (stamp.sec < 0 || stamp.nanosec >= 1000000000u) return false;
        const int64_t source = int64_t(stamp.sec) * 1000000000LL + stamp.nanosec;
        if (source <= last || source > now || now - source > 200000000 || !valid_sensor<kind>(msg)) return false;
        last = source;
        return true;
    }
};

// One producer per route. Report local costs separately from the age of the source stamp.
struct Monitor {
    explicit Monitor(const std::string& name) : topic(name) {}
    const std::string topic;
    std::mutex mutex;
    int64_t accepted = 0, rejected = 0, age_us = -1, processing_us = -1;
    Monotonic::time_point last{};

    void drop() {
        std::lock_guard<std::mutex> lock(mutex);
        ++rejected;
    }

    void record(int64_t now, int64_t source, Monotonic::time_point start) {
        auto end = Monotonic::now();
        std::lock_guard<std::mutex> lock(mutex);
        ++accepted;
        if (source > 0 && source <= now) age_us = std::max<int64_t>(age_us, (now - source)/1000);
        processing_us = std::max<int64_t>(processing_us,
            std::chrono::duration_cast<std::chrono::microseconds>(end - start).count());
        last = end;
    }

    void report() {
        std::lock_guard<std::mutex> lock(mutex);
        long long silent = last == Monotonic::time_point{} ? -1 :
            std::chrono::duration_cast<std::chrono::milliseconds>(Monotonic::now() - last).count();
        std::fprintf(stderr, "relay topic=%s forwarded=%lld rejected=%lld max_source_age_us=%lld "
                     "max_forward_us=%lld silent_ms=%lld\n", topic.c_str(), (long long)accepted,
                     (long long)rejected, (long long)age_us, (long long)processing_us, silent);
        accepted = rejected = 0;
        age_us = processing_us = -1;
    }
};

// The bridge remains the authority for limits, watchdog and re-arming. Its
// status is consumed here only, never published as a Native control input.
enum class Motion { none, velocity, auxiliary };
struct MotionGate {
    std::mutex mutex;
    Monotonic::time_point clear_until{};
    void status(const std::string& text, Monotonic::time_point now) {
        const auto key = text.find("\"motion_blocked\":");
        const bool clear = text.size() <= 8192 && key != std::string::npos &&
            text.find("\"motion_blocked\":null,", key) == key &&
            text.find("\"motion_blocked\":", key+1) == std::string::npos &&
            text.find("\"bridge\":{\"connected\":true,") != std::string::npos;
        std::lock_guard<std::mutex> lock(mutex);
        clear_until = clear ? now + std::chrono::milliseconds(300) : Monotonic::time_point{};
    }
    bool allow(Monotonic::time_point now, int64_t wall, int64_t source) {
        std::lock_guard<std::mutex> lock(mutex);
        return now < clear_until && source > 0 && source <= wall && wall-source <= 100000000;
    }
};
