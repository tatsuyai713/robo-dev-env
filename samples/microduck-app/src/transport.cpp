#include "transport.hpp"
#include <chrono>
#include <cstdlib>
#include <memory>
#include <rclcpp/rclcpp.hpp>
#include <diagnostics.hpp>
#ifdef DUCK_ONBOARD
#include <microduck/telemetry.hpp>
#endif
#ifdef ROBOT_SIM_TIME
#include <sim_clock.hpp>
#endif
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
    const char* ns = std::getenv("DUCK_NAMESPACE");
    auto node = std::make_shared<rclcpp::Node>(DUCK_NODE_NAME, ns && *ns ? ns : ROBOT_NODE_NAMESPACE);
#ifdef ROBOT_SIM_TIME
    auto sim_clock = robot::follow_sim_clock(node);
#endif
#ifdef DUCK_ONBOARD
    microduck::Telemetry telemetry(*node);
#endif
    robot::PackageHealth health(robot::diagnostics(node));
    auto publisher = node->create_publisher<String>("microduck/sdk/state", 10);
    auto input = node->create_subscription<Twist>("microduck/sdk/cmd_vel", 1,
        [&](Twist::SharedPtr msg) {
            command = {msg->linear.x, msg->linear.y, msg->angular.z};
            received = Clock::now();
        });
    run([&](const std::string& data) {
        health.received();
        rclcpp::spin_some(node);
        String frame;
        frame.data = data;
        publisher->publish(frame);
#ifdef DUCK_ONBOARD
        telemetry.publish(nlohmann::json::parse(data));
#endif
        health.sent();
        return Clock::now() - received < std::chrono::milliseconds(250) ? command : Velocity{};
    });
}
