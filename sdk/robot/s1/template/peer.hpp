#pragma once
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <thread>
#include <mutex>
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#include <diagnostics.hpp>
#include <sim_clock.hpp>

template<class Control>
int run_application(Control control) {
    using namespace std::chrono_literals;
    using Message = std_msgs::msg::String;
    rclcpp::init(0, nullptr);
    struct Shutdown { ~Shutdown() { rclcpp::shutdown(); } } shutdown;
#ifdef __ANDROID__
    const char* ns = std::getenv("S1_NAMESPACE");
    const char* project = std::getenv("S1_PROJECT_NODE");
    auto node = std::make_shared<rclcpp::Node>(project ? project : "s1_app", ns ? ns : "/");
#else
    const char* project = std::getenv("S1_PROJECT_NODE");
    auto node = std::make_shared<rclcpp::Node>(project ? project : "s1_app", "/sim");
    auto clock = robot::follow_sim_clock(node);
#endif
    robot::PackageHealth health(robot::diagnostics(node), 1000);
    std::mutex mutex;
    std::string raw;
    auto input = node->create_subscription<Message>("sdk/raw", 10, [&](Message::SharedPtr msg) {
        std::lock_guard<std::mutex> guard(mutex);
        raw = msg->data;
        health.received();
    });
    auto output = node->create_publisher<Message>("user/hello", 10);
    const bool once = !project || std::getenv("S1_ONESHOT");
    // Give the example viewer time to discover this short-lived publisher.
    if (once) std::this_thread::sleep_for(5s);
    unsigned sent = 0;
    while (rclcpp::ok()) {
        rclcpp::spin_some(node);
        std::string latest;
        {
            std::lock_guard<std::mutex> guard(mutex);
            latest = raw;
        }
        if (!latest.empty()) {
            Message msg;
            msg.data = control(latest);
            output->publish(msg);
            health.sent();
            if (once && ++sent == 3) {
                std::cout << "user/hello published=3 " << msg.data << std::endl;
                return 0;
            }
        }
        std::this_thread::sleep_for(100ms);
    }
    return 0;
}
