#pragma once
// microduck/battery as the ROS 2 Jazzy sensor_msgs/msg/BatteryState, with a normal rclcpp publisher.
// The message type and its type support are in battery_type_support.hpp (see there why the SDK
// carries its own definition instead of the generated BatteryState).
#include "battery_type_support.hpp"

#include <memory>
#include <string>

namespace duck_bridge {

class BatteryPublisher {
public:
    BatteryPublisher(rclcpp::Node& node, const std::string& topic)
        : pub_(node.create_publisher<Battery>(topic, rclcpp::QoS(5))) {}

    void publish(const Battery& b) { pub_->publish(b); }

private:
    rclcpp::Publisher<Battery>::SharedPtr pub_;
};

}  // namespace duck_bridge
