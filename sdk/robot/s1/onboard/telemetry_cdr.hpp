#pragma once
#include <rclcpp/rclcpp.hpp>
#include <cstring>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <tf2_msgs/msg/tf_message.hpp>

// Local publishers only. Append directly to the vector moved into Zenoh.
// CDR1 alignment starts after the encapsulation header. Never store through
// a double pointer into the byte buffer (ARMv7 requires aligned accesses).
namespace onboard {
class TelemetryCdr {
    std::vector<uint8_t> bytes;
    void append(const void* src, size_t size, size_t alignment) {
        while ((bytes.size()-4)%alignment) bytes.push_back(0);
        const auto p=static_cast<const uint8_t*>(src);
        bytes.insert(bytes.end(),p,p+size);
    }
    void word(uint32_t v) { append(&v,4,4); }
    void string(const std::string& s) {
        word(s.size()+1);
        append(s.c_str(),s.size()+1,1);
    }
    void header(const std_msgs::msg::Header& h) {
        word(h.stamp.sec);
        word(h.stamp.nanosec);
        string(h.frame_id);
    }
    template<class V> void xyz(const V& v) {
        const double values[]={v.x,v.y,v.z};
        append(values,sizeof values,8);
    }
    void rotation(const geometry_msgs::msg::Quaternion& q) {
        const double values[]={q.x,q.y,q.z,q.w};
        append(values,sizeof values,8);
    }
    template<class A> void doubles(const A& a) {
        if (!a.empty()) append(a.data(),a.size()*sizeof(double),8);
    }
    void sequence(const std::vector<double>& a) {
        word(a.size());
        doubles(a);
    }
public:
    explicit TelemetryCdr(size_t capacity) {
        bytes.reserve(capacity);
        bytes.insert(bytes.end(),{0,1,0,0});
    }
    std::vector<uint8_t> encode(const sensor_msgs::msg::Imu& m) {
        header(m.header);
        rotation(m.orientation);
        doubles(m.orientation_covariance);
        xyz(m.angular_velocity);
        doubles(m.angular_velocity_covariance);
        xyz(m.linear_acceleration);
        doubles(m.linear_acceleration_covariance);
        return std::move(bytes);
    }
    std::vector<uint8_t> encode(const nav_msgs::msg::Odometry& m) {
        header(m.header);
        string(m.child_frame_id);
        xyz(m.pose.pose.position);
        rotation(m.pose.pose.orientation);
        doubles(m.pose.covariance);
        xyz(m.twist.twist.linear);
        xyz(m.twist.twist.angular);
        doubles(m.twist.covariance);
        return std::move(bytes);
    }
    std::vector<uint8_t> encode(const sensor_msgs::msg::JointState& m) {
        header(m.header);
        word(m.name.size());
        for(const auto& name:m.name) string(name);
        sequence(m.position);
        sequence(m.velocity);
        sequence(m.effort);
        return std::move(bytes);
    }
    std::vector<uint8_t> encode(const tf2_msgs::msg::TFMessage& m) {
        word(m.transforms.size());
        for(const auto& t:m.transforms) {
            header(t.header);
            string(t.child_frame_id);
            xyz(t.transform.translation);
            rotation(t.transform.rotation);
        }
        return std::move(bytes);
    }
};
}

// LWRCL type support (onboard/CMakeLists.txt force-includes this header into the s1-zenoh build):
// LWRCL's Serialization<T> takes these encoders. Real rclcpp has no such customisation point.
// The encoder writes the host's byte order as little-endian CDR.
#if __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
namespace onboard {
inline void put_cdr(const std::vector<uint8_t>& bytes,lwrcl::SerializedMessage* out) {
    out->reserve(bytes.size());
    auto& raw=out->get_rcl_serialized_message();
    std::memcpy(raw.buffer,bytes.data(),bytes.size());
    raw.length=bytes.size();
}
}
namespace lwrcl {
// Capacity hints cover the S1 frame IDs and four/six joint layouts.
// rclcpp::Serialization<T>::serialize_message (the signed telemetry, sensors.hpp) uses them too.
template<> inline void Serialization<sensor_msgs::msg::Imu>::serialize_message(const sensor_msgs::msg::Imu* m,SerializedMessage* out) {
    onboard::put_cdr(onboard::TelemetryCdr(352).encode(*m),out);
}
template<> inline void Serialization<nav_msgs::msg::Odometry>::serialize_message(const nav_msgs::msg::Odometry* m,SerializedMessage* out) {
    onboard::put_cdr(onboard::TelemetryCdr(768).encode(*m),out);
}
template<> inline std::vector<uint8_t> Serialization<sensor_msgs::msg::Imu>::serialize_to_vector(const sensor_msgs::msg::Imu& m) {
    return onboard::TelemetryCdr(352).encode(m);
}
template<> inline std::vector<uint8_t> Serialization<nav_msgs::msg::Odometry>::serialize_to_vector(const nav_msgs::msg::Odometry& m) {
    return onboard::TelemetryCdr(768).encode(m);
}
template<> inline std::vector<uint8_t> Serialization<sensor_msgs::msg::JointState>::serialize_to_vector(const sensor_msgs::msg::JointState& m) {
    return onboard::TelemetryCdr(336).encode(m);
}
template<> inline std::vector<uint8_t> Serialization<tf2_msgs::msg::TFMessage>::serialize_to_vector(const tf2_msgs::msg::TFMessage& m) {
    return onboard::TelemetryCdr(160).encode(m);
}
}
#endif
