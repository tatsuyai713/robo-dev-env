#pragma once
#include <memory>
#include <stdexcept>
#include <string>
#include <rclcpp/rclcpp.hpp>
#include <rosgraph_msgs/msg/clock.hpp>

namespace robot {
// LWRCL's built-in use_sim_time source subscribes to absolute /clock.
// Drive the same ROS_TIME clock from the node's simulation namespace instead.
// Keep the returned subscription alive for the lifetime of all ROS timers.
inline auto follow_sim_clock(const std::shared_ptr<rclcpp::Node>& node) {
    using Tick = rosgraph_msgs::msg::Clock;
    if (std::string(node->get_fully_qualified_name()).rfind("/sim/", 0) != 0)
        throw std::runtime_error("Simulation clock requires the /sim namespace");
    auto clock = node->get_clock();
    clock->enable_ros_time_override();
    return node->create_subscription<Tick>("clock", 1, [clock](Tick::SharedPtr msg) {
        clock->set_ros_time_override(rclcpp::Time(msg->clock.sec, msg->clock.nanosec));
    });
}
}
