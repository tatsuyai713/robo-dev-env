#pragma once
// robot.state -> standard ROS messages. Every message is allocated once with
// its names and frame ids; a frame only overwrites numbers, so the hot path
// performs no allocation of its own (LWRCL still serializes into a buffer).
#include "frame.hpp"

#include <array>
#include <cmath>
#include <cstdint>
#include <string_view>

#include <geometry_msgs/msg/pose_stamped.hpp>
#include <geometry_msgs/msg/transform_stamped.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rosgraph_msgs/msg/clock.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/string.hpp>
#include <tf2_msgs/msg/tf_message.hpp>

namespace duck_bridge {

// Fixed transforms of the Microduck MJCF: parent, child, joint, xyz, wxyz.
// The joint rotates the child around its local Z axis.
struct LinkFrame { const char *parent, *child, *joint; double x, y, z, qw, qx, qy, qz; };
inline constexpr LinkFrame kLinks[] = {
#include <microduck/links.inc>
};
static_assert(sizeof(kLinks) / sizeof(kLinks[0]) == kJoints);

struct Stamp {
    std::int32_t sec = 0;
    std::uint32_t nanosec = 0;
    static Stamp from_ns(std::int64_t ns) {
        if (ns < 0) ns = 0;
        return {static_cast<std::int32_t>(ns / 1000000000), static_cast<std::uint32_t>(ns % 1000000000)};
    }
};

template <class Header>
inline void set_stamp(Header& header, Stamp stamp) {
    header.stamp.sec = stamp.sec;
    header.stamp.nanosec = stamp.nanosec;
}

class Messages {
public:
    using JointState = sensor_msgs::msg::JointState;
    using Imu = sensor_msgs::msg::Imu;
    using Odometry = nav_msgs::msg::Odometry;
    using PoseStamped = geometry_msgs::msg::PoseStamped;
    using Twist = geometry_msgs::msg::Twist;
    using Clock = rosgraph_msgs::msg::Clock;
    using TF = tf2_msgs::msg::TFMessage;
    using String = std_msgs::msg::String;

    JointState joints, targets;
    Imu imu;
    Odometry odom;
    PoseStamped pose;
    Twist applied;
    Clock clock;
    TF tf;
    String raw;

    Messages() {
        for (auto* m : {&joints, &targets}) {
            m->header.frame_id = "world";
            m->name.reserve(kJoints);
            for (const char* name : kJointNames) m->name.emplace_back(name);
            m->position.resize(kJoints);
        }
        joints.velocity.reserve(kJoints);
        joints.effort.reserve(kJoints);
        imu.header.frame_id = "trunk_base";
        imu.linear_acceleration_covariance[0] = -1;
        odom.header.frame_id = "odom";
        odom.child_frame_id = "trunk_base";
        pose.header.frame_id = "world";
        tf.transforms.resize(kJoints + 1);
        tf.transforms[0].header.frame_id = "world";
        tf.transforms[0].child_frame_id = "trunk_base";
        for (std::size_t i = 0; i < kJoints; ++i) {
            auto& t = tf.transforms[i + 1];
            t.header.frame_id = kLinks[i].parent;
            t.child_frame_id = kLinks[i].child;
            t.transform.translation.x = kLinks[i].x;
            t.transform.translation.y = kLinks[i].y;
            t.transform.translation.z = kLinks[i].z;
        }
        raw.data.reserve(16384);
    }

    // Trunk orientation: the IMU quaternion when valid, else odometry yaw.
    static void trunk_orientation(const State& s, double q[4], bool& from_imu) {
        from_imu = false;
        const double half = s.has_odom ? s.odom_yaw * 0.5 : 0.0;
        q[0] = std::cos(half); q[1] = 0; q[2] = 0; q[3] = std::sin(half);
        if (s.has_imu) {
            const auto& a = s.quat;
            const double norm = std::sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2] + a[3] * a[3]);
            if (norm > 1e-4) {
                for (int i = 0; i < 4; ++i) q[i] = a[i] / norm;
                from_imu = true;
            }
        }
    }

    // Fills every message from one validated state. `line_params` is the raw
    // robot.state params JSON. Returns false for the IMU when it is absent.
    void fill(const State& s, Stamp stamp, std::string_view line_params) {
        raw.data.assign(line_params.data(), line_params.size());
        clock.clock.sec = stamp.sec;
        clock.clock.nanosec = stamp.nanosec;

        set_stamp(joints.header, stamp);
        for (std::size_t i = 0; i < kJoints; ++i) joints.position[i] = s.joints[i];
        if (s.has_velocities) joints.velocity.assign(s.velocities.begin(), s.velocities.end());
        else joints.velocity.clear();
        joints.effort.clear();
        if (s.has_currents)
            for (double ma : s.currents_ma) joints.effort.push_back(ma * 1e-3);  // A

        set_stamp(targets.header, stamp);
        for (std::size_t i = 0; i < kJoints; ++i) targets.position[i] = s.targets[i];

        double q[4];
        bool from_imu;
        trunk_orientation(s, q, from_imu);
        set_stamp(imu.header, stamp);
        if (s.has_imu) {
            if (from_imu) {
                imu.orientation.w = q[0]; imu.orientation.x = q[1];
                imu.orientation.y = q[2]; imu.orientation.z = q[3];
                imu.orientation_covariance[0] = 0;
            } else {
                imu.orientation.w = 1; imu.orientation.x = imu.orientation.y = imu.orientation.z = 0;
                imu.orientation_covariance[0] = -1;
            }
            imu.angular_velocity.x = s.gyro[0];
            imu.angular_velocity.y = s.gyro[1];
            imu.angular_velocity.z = s.gyro[2];
        }

        set_stamp(pose.header, stamp);
        pose.pose.position.x = s.odom_position[0];
        pose.pose.position.y = s.odom_position[1];
        pose.pose.position.z = s.odom_position[2];
        pose.pose.orientation.w = q[0]; pose.pose.orientation.x = q[1];
        pose.pose.orientation.y = q[2]; pose.pose.orientation.z = q[3];

        fill_odom(s, stamp);

        applied.linear.x = s.applied[0];
        applied.linear.y = s.applied[1];
        applied.angular.z = s.applied[2];

        auto& base = tf.transforms[0];
        set_stamp(base.header, stamp);
        base.transform.translation.x = s.odom_position[0];
        base.transform.translation.y = s.odom_position[1];
        base.transform.translation.z = s.odom_position[2];
        base.transform.rotation.w = q[0]; base.transform.rotation.x = q[1];
        base.transform.rotation.y = q[2]; base.transform.rotation.z = q[3];
        for (std::size_t i = 0; i < kJoints; ++i) {
            const LinkFrame& l = kLinks[i];
            auto& t = tf.transforms[i + 1];
            set_stamp(t.header, stamp);
            const double c = std::cos(s.joints[i] * 0.5), sn = std::sin(s.joints[i] * 0.5);
            auto& r = t.transform.rotation;  // link quaternion * rotation about local Z
            r.w = l.qw * c - l.qz * sn;
            r.x = l.qx * c + l.qy * sn;
            r.y = l.qy * c - l.qx * sn;
            r.z = l.qw * sn + l.qz * c;
        }
    }

private:
    void fill_odom(const State& s, Stamp stamp) {
        set_stamp(odom.header, stamp);
        const double half = s.odom_yaw * 0.5;
        auto& p = odom.pose.pose;
        p.position.x = s.odom_position[0];
        p.position.y = s.odom_position[1];
        p.position.z = s.odom_position[2];
        p.orientation.w = std::cos(half); p.orientation.x = 0;
        p.orientation.y = 0; p.orientation.z = std::sin(half);
        // Body-frame velocity from consecutive odometry samples (reference only:
        // robotd reports a pose, not a velocity).
        auto& v = odom.twist.twist;
        if (has_previous_ && s.t_ns > previous_t_ns_ && s.t_ns - previous_t_ns_ < 500000000ULL) {
            const double dt = (s.t_ns - previous_t_ns_) * 1e-9;
            const double dx = s.odom_position[0] - previous_[0], dy = s.odom_position[1] - previous_[1];
            const double c = std::cos(s.odom_yaw), sn = std::sin(s.odom_yaw);
            v.linear.x = (c * dx + sn * dy) / dt;
            v.linear.y = (-sn * dx + c * dy) / dt;
            const double turn = s.odom_yaw - previous_[2];  // wrapped to [-pi, pi]
            v.angular.z = std::atan2(std::sin(turn), std::cos(turn)) / dt;
        } else {
            v.linear.x = v.linear.y = v.angular.z = 0;
        }
        previous_ = {s.odom_position[0], s.odom_position[1], s.odom_yaw};
        previous_t_ns_ = s.t_ns;
        has_previous_ = s.has_odom && s.t_ns;
    }

    std::array<double, 3> previous_{};
    std::uint64_t previous_t_ns_ = 0;
    bool has_previous_ = false;
};

}  // namespace duck_bridge
