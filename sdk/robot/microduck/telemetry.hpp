#pragma once
#include <array>
#include <cmath>
#include <chrono>
#include <nlohmann/json.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <geometry_msgs/msg/pose_stamped.hpp>
#include <tf2_msgs/msg/tf_message.hpp>

namespace microduck {
// The robot publishes standard, namespaced ROS messages directly. In SIL the
// simulation driver supplies the same frames from the MuJoCo model.
class Telemetry {
    using Imu = sensor_msgs::msg::Imu;
    using Joint = sensor_msgs::msg::JointState;
    using Pose = geometry_msgs::msg::PoseStamped;
    using TF = tf2_msgs::msg::TFMessage;
    struct Link { const char *parent, *child, *joint; double x,y,z,qw,qx,qy,qz; };
    inline static constexpr Link links[] = {
#include "links.inc"
    };
    static_assert(std::size(links)==15);
    template<class T> using Pub = std::shared_ptr<rclcpp::Publisher<T>>;
    Pub<Imu> imu;
    Pub<Joint> joints;
    Pub<Pose> pose;
    Pub<TF> transforms;
public:
    explicit Telemetry(rclcpp::Node& node)
      : imu(node.create_publisher<Imu>("microduck/imu", 1)),
        joints(node.create_publisher<Joint>("microduck/joint_states", 1)),
        pose(node.create_publisher<Pose>("microduck/base_pose", 1)),
        transforms(node.create_publisher<TF>("tf", 1)) {}

    void publish(const nlohmann::json& frame) {
        if (!frame.contains("joints")) return;
        const auto angles = frame.at("joints").get<std::array<double,15>>();
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        Pose base{};
        base.header.stamp.sec = ns/1000000000;
        base.header.stamp.nanosec = ns%1000000000;
        base.header.frame_id = "world";
        auto& q = base.pose.orientation;
        q.w=1;
        if (frame.contains("odom") && frame["odom"].is_object()) {
            auto& odom = frame.at("odom");
            auto xyz = odom.at("position").get<std::array<double,3>>();
            base.pose.position.x=xyz[0];
            base.pose.position.y=xyz[1];
            base.pose.position.z=xyz[2];
            double half = odom.at("yaw").get<double>()*.5;
            q.w=std::cos(half);
            q.z=std::sin(half);
        }
        if (frame.contains("imu") && frame["imu"].is_object()) {
            auto& state = frame.at("imu");
            Imu m{};
            m.header = base.header;
            m.header.frame_id = "trunk_base";
            if (state.contains("quat")) {
                const auto a = state.at("quat").get<std::array<double,4>>();
                const auto norm = std::hypot(std::hypot(a[0],a[1]),std::hypot(a[2],a[3]));
                if (norm>1e-4) {
                    q.w=a[0]/norm; q.x=a[1]/norm; q.y=a[2]/norm; q.z=a[3]/norm;
                    m.orientation=q;
                } else m.orientation_covariance[0]=-1;
            } else m.orientation_covariance[0]=-1;
            const auto gyro = state.at("gyro").get<std::array<double,3>>();
            m.angular_velocity.x=gyro[0];
            m.angular_velocity.y=gyro[1];
            m.angular_velocity.z=gyro[2];
            m.linear_acceleration_covariance[0]=-1;
            imu->publish(m);
        }
        if (frame.contains("odom") && frame["odom"].is_object()) pose->publish(base);
        Joint j{};
        j.header=base.header;
        j.position.assign(angles.begin(),angles.end());
        TF tf{};
        geometry_msgs::msg::TransformStamped t{};
        t.header=base.header;
        t.child_frame_id="trunk_base";
        t.transform.translation.x=base.pose.position.x;
        t.transform.translation.y=base.pose.position.y;
        t.transform.translation.z=base.pose.position.z;
        t.transform.rotation=q;
        tf.transforms.push_back(t);
        for (size_t i=0; i<angles.size(); ++i) {
            const auto& link=links[i];
            j.name.push_back(link.joint);
            t.header.frame_id=link.parent;
            t.child_frame_id=link.child;
            auto& xyz=t.transform.translation;
            xyz.x=link.x; xyz.y=link.y; xyz.z=link.z;
            const double c=std::cos(angles[i]*.5), s=std::sin(angles[i]*.5);
            auto& r=t.transform.rotation;
            r.w=link.qw*c-link.qz*s; r.x=link.qx*c+link.qy*s;
            r.y=link.qy*c-link.qx*s; r.z=link.qw*s+link.qz*c;
            tf.transforms.push_back(t);
        }
        joints->publish(j);
        transforms->publish(tf);
    }
};
}
