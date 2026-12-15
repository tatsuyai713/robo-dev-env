#pragma once
#include "package_health.hpp"
#include <rclcpp/rclcpp.hpp>
#include <diagnostic_msgs/msg/diagnostic_array.hpp>
#include <diagnostic_msgs/msg/diagnostic_status.hpp>
#include <diagnostic_msgs/msg/key_value.hpp>

namespace robot {
inline auto diagnostics(const std::shared_ptr<rclcpp::Node>& node) {
    using Array = diagnostic_msgs::msg::DiagnosticArray;
    auto pub = node->create_publisher<Array>("diagnostics", 10);
    std::string name = node->get_fully_qualified_name();
    return [pub, name](uint8_t level, const char* state, const PackageHealth::Values& values) {
        Array message;
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        message.header.stamp.sec = ns / 1000000000;
        message.header.stamp.nanosec = ns % 1000000000;
        diagnostic_msgs::msg::DiagnosticStatus status;
        status.name = name + "/watchdog";
        status.hardware_id = name;
        status.level = level;
        status.message = state;
        for (const auto& pair : values) {
            diagnostic_msgs::msg::KeyValue item;
            item.key = pair.first;
            item.value = pair.second;
            status.values.push_back(item);
        }
        message.status.push_back(status);
        pub->publish(message);
    };
}
}
