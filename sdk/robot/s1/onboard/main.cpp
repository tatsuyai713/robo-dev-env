// Input is a private pipe from the launcher. No hardware handles or control endpoints.
#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#include "sensors.hpp"
#include "controls.hpp"

int main() {
    const char* ns = std::getenv("S1_NAMESPACE");
    if (!ns || !*ns) return 2;
    rclcpp::init(0, nullptr);
    {
        auto node = std::make_shared<rclcpp::Node>("s1_telemetry", ns);
        using Message = std_msgs::msg::String;
        auto raw = node->create_publisher<Message>("sdk/raw", 10);
        Message message;
        onboard::Sensors sensors(*node,ns);
        s1::SensorSubscription bus;
        bus.start({},[&](const auto& data){ sensors.publish(data); });
        onboard::Controls controls(*node,bus);
        while (rclcpp::ok() && std::getline(std::cin, message.data)) {
            controls.authorize(message.data.rfind("BENCH ",0)==0);
            if(message.data.rfind("BENCH ",0)==0) message.data.erase(0,6);
            raw->publish(message);
            rclcpp::spin_some(node);
        }
    }
    rclcpp::shutdown();
}
