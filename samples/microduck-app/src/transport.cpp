#include "transport.hpp"
#include <chrono>
#include <memory>
#include <rclcpp/rclcpp.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <std_msgs/msg/string.hpp>

void start_transport(int argc, char** argv, const std::function<void(Exchange)>& run) {
    using Clock = std::chrono::steady_clock;
    using Twist = geometry_msgs::msg::Twist;
    using String = std_msgs::msg::String;
    rclcpp::init(argc, argv);
    struct Shutdown { ~Shutdown() { rclcpp::shutdown(); } } shutdown;
    Velocity command{};
    auto received = Clock::now();
    auto node = std::make_shared<rclcpp::Node>("duck_node");
    auto publisher = node->create_publisher<String>("/microduck/sdk/state", 10);
    auto input = node->create_subscription<Twist>("/microduck/sdk/cmd_vel", 1,
        [&](Twist::SharedPtr msg) {
            command = {msg->linear.x, msg->linear.y, msg->angular.z};
            received = Clock::now();
        });
    run([&](const std::string& data) {
        rclcpp::spin_some(node);
        String frame;
        frame.data = data;
        publisher->publish(frame);
        return Clock::now() - received < std::chrono::milliseconds(250) ? command : Velocity{};
    });
}
