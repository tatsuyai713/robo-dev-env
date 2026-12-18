// Static goal verifier. Only odometry is subscribed, model outputs stay local.
#include "model.hpp"
#include "reference.hpp"

#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>

static float checked_yaw(double x, double y, double z, double w) {
    const double norm2 = x*x + y*y + z*z + w*w;
    // A finite sum of squares also rules out nonfinite components and overflow.
    if (!std::isfinite(norm2) || std::abs(norm2 - 1.0) > 1e-3)
        throw std::runtime_error("invalid odometry quaternion");
    return std::atan2(2 * (w*z + x*y), norm2 - 2 * (y*y + z*z));
}

#ifndef VERIFY_OFFLINE
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>

using Clock = std::chrono::steady_clock;

class Probe : public rclcpp::Node {
    using Odometry = nav_msgs::msg::Odometry;
    rclcpp::Subscription<Odometry>::SharedPtr odom;
    rclcpp::TimerBase::SharedPtr timer;
    Odometry::SharedPtr latest;
    std::array<double, 200> latency{};
    size_t n = 0;
    Clock::time_point start;
    const float error;

    void sample() {
        if (!latest || n >= latency.size()) return;
        auto message = std::move(latest);
        const auto& pose = message->pose.pose;
        const auto& q = pose.orientation;
        float x = pose.position.x, y = pose.position.y;
        float yaw = checked_yaw(q.x, q.y, q.z, q.w);
        float input[] = {x, y, yaw, x + (n % 2 ? -.2f : .2f), y + .1f};
        for (float v : input) if (!std::isfinite(v)) throw std::runtime_error("invalid odometry");
        float output[2];
        auto before = Clock::now();
        model::forward(input, output);
        auto after = Clock::now();
        for (float v : output) if (!std::isfinite(v)) throw std::runtime_error("invalid output");
        if (!n) start = before;
        latency[n++] = std::chrono::duration<double, std::micro>(after - before).count();
        if (n == latency.size()) {
            std::sort(latency.begin(), latency.end());
            std::printf("S1_VERIFY %s %.9g %zu %.9g %.9g %.9g %.9g\n", digest, error, n,
                        (n - 1) / std::chrono::duration<double>(before - start).count(),
                        latency[99], latency[189], latency.back());
            std::fflush(stdout);
            rclcpp::shutdown();
        }
    }

public:
    explicit Probe(float e) : Node(std::getenv("S1_PROJECT_NODE"), std::getenv("S1_NAMESPACE")), error(e) {
        odom = create_subscription<Odometry>("odom", 1, [this](Odometry::SharedPtr msg) { latest = msg; });
        timer = create_wall_timer(std::chrono::milliseconds(50), [this] { sample(); });
    }
};
#endif

int main(int argc, char** argv) try {
    float error = 0;
    for (const auto& row : samples) {
        float output[2];
        model::forward(row, output);
        for (int j = 0; j < 2; ++j) {
            if (!std::isfinite(output[j])) throw std::runtime_error("invalid reference output");
            error = std::max(error, std::abs(output[j] - row[5+j]));
        }
    }
    if (error > tolerance) throw std::runtime_error("reference mismatch");
#ifdef VERIFY_OFFLINE
    std::printf("S1_VERIFY %s %.9g 0\n", digest, error);
#else
    if (!std::getenv("S1_NAMESPACE") || !std::getenv("S1_PROJECT_NODE")) return 1;
    rclcpp::init(argc, argv);
    rclcpp::spin(std::make_shared<Probe>(error));
    rclcpp::shutdown();
#endif
    return 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "S1 verify: %s\n", e.what());
    return 1;
}
