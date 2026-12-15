#include "io.hpp"
#include <sim_clock.hpp>
#include "control.hpp"
#include <chrono>
#include <cstdlib>
#include <cmath>
#include <iostream>
#include <memory>
#include <mutex>
#include <geometry_msgs/msg/point.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>
#include <diagnostics.hpp>
#include "signal_control.hpp"

using namespace std::chrono_literals;
using Goal = geometry_msgs::msg::Point;
using Twist = geometry_msgs::msg::Twist;
using Odometry = nav_msgs::msg::Odometry;

int main(int argc, char** argv) try {
    rclcpp::init(argc, argv);
    struct Shutdown { ~Shutdown() { rclcpp::shutdown(); } } shutdown;
#ifdef __ANDROID__
    const char* ns = std::getenv("S1_NAMESPACE");
    const char* project = std::getenv("S1_PROJECT_NODE");
    auto node = std::make_shared<rclcpp::Node>(project ? project : "s1_goal_policy", ns ? ns : "/");
#else
    const char* project = std::getenv("S1_PROJECT_NODE");
    auto node = std::make_shared<rclcpp::Node>(project ? project : "s1_goal_policy", "/sim");
    auto sim_clock = robot::follow_sim_clock(node);
#endif
    robot::PackageHealth health(robot::diagnostics(node), 200);
    RobotSignals signals(node);
    std::mutex lock;
    int64_t last{};
    float x{}, y{}, yaw{}, gx{}, gy{};
    bool valid = false, target = false;
    auto goal = node->create_subscription<Goal>(robot_io::target_relative, 1, [&](Goal::SharedPtr msg) {
        std::lock_guard<std::mutex> guard(lock);
        gx = msg->x;
        gy = msg->y;
        target = std::isfinite(gx) && std::isfinite(gy);
    });
    auto odom = node->create_subscription<Odometry>(robot_io::pose_relative, 1, [&](Odometry::SharedPtr msg) {
        const auto& pose = msg->pose.pose;
        const auto& q = pose.orientation;
        std::lock_guard<std::mutex> guard(lock);
        x = pose.position.x;
        y = pose.position.y;
        valid = std::isfinite(x) && std::isfinite(y) &&
                std::abs(q.x*q.x + q.y*q.y + q.z*q.z + q.w*q.w - 1.) <= .01;
        if (!valid) return;
        yaw = std::atan2(2*(q.w*q.z + q.x*q.y), 1 - 2*(q.y*q.y + q.z*q.z));
        health.received();
        last = node->now().nanoseconds();
    });
    auto out = node->create_publisher<Twist>(robot_io::velocity_relative, 1);
    auto timer = node->create_timer(50ms, [&] {
        on_signals(signals);
        Twist cmd{};
        {
            std::lock_guard<std::mutex> guard(lock);
            const auto age = node->now().nanoseconds() - last;
            if (valid && target && age >= 0 && age < 200000000) {
                auto v = robot::step(robot::Policy{}, robot::observe(x,y,yaw,gx,gy), control);
                cmd.linear.x = v.x;
                cmd.linear.y = v.y;
            }
        }
        out->publish(cmd);
        health.sent();
    });
    rclcpp::spin(node);
    return 0;
} catch (const std::exception& error) {
    std::cerr << "S1 policy: " << error.what() << '\n';
    return 1;
}
