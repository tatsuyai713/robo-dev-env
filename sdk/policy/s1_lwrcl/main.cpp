#include "control.hpp"
#include <chrono>
#include <cmath>
#include <iostream>
#include <memory>
#include <mutex>
#include <geometry_msgs/msg/point.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>

using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Goal = geometry_msgs::msg::Point;
using Twist = geometry_msgs::msg::Twist;
using Odometry = nav_msgs::msg::Odometry;

int main(int argc, char** argv) try {
    rclcpp::init(argc, argv);
    struct Shutdown { ~Shutdown() { rclcpp::shutdown(); } } shutdown;
    auto node = std::make_shared<rclcpp::Node>("s1_goal_policy");
    std::mutex lock;
    Clock::time_point last{};
    float x{}, y{}, yaw{}, gx{}, gy{};
    bool valid = false, target = false;
    auto goal = node->create_subscription<Goal>("/rl/goal", 1, [&](Goal::SharedPtr msg) {
        std::lock_guard<std::mutex> guard(lock);
        gx = msg->x;
        gy = msg->y;
        target = std::isfinite(gx) && std::isfinite(gy);
    });
    auto odom = node->create_subscription<Odometry>("/odom", 1, [&](Odometry::SharedPtr msg) {
        const auto& pose = msg->pose.pose;
        const auto& q = pose.orientation;
        std::lock_guard<std::mutex> guard(lock);
        x = pose.position.x;
        y = pose.position.y;
        valid = std::isfinite(x) && std::isfinite(y) &&
                std::abs(q.x*q.x + q.y*q.y + q.z*q.z + q.w*q.w - 1.) <= .01;
        if (!valid) return;
        yaw = std::atan2(2*(q.w*q.z + q.x*q.y), 1 - 2*(q.y*q.y + q.z*q.z));
        last = Clock::now();
    });
    auto out = node->create_publisher<Twist>("/rl/cmd_vel", 1);
    auto timer = node->create_wall_timer(50ms, [&] {
        Twist cmd{};
        {
            std::lock_guard<std::mutex> guard(lock);
            if (valid && target && Clock::now()-last < 200ms) {
                auto v = robot::step(robot::Policy{}, robot::observe(x,y,yaw,gx,gy), control);
                cmd.linear.x = v.x;
                cmd.linear.y = v.y;
            }
        }
        out->publish(cmd);
    });
    rclcpp::spin(node);
    return 0;
} catch (const std::exception& error) {
    std::cerr << "S1 policy: " << error.what() << '\n';
    return 1;
}
