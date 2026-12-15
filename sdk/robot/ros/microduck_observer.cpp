#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <memory>
#include <string>

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/joint_state.hpp"
#include "std_msgs/msg/string.hpp"

int main(int argc, char **argv) {
    rclcpp::init(argc, argv);
    const char *isaac = std::getenv("MICRODUCK_ISAAC_OBSERVER");
    const bool observe_isaac = isaac != nullptr && std::string(isaac) == "1";
    const std::string prefix = observe_isaac ? "/microduck/isaac" : "/microduck";
    auto node = std::make_shared<rclcpp::Node>(
        observe_isaac ? "microduck_isaac_lwrcl_observer" : "microduck_lwrcl_observer");
    auto status = node->create_publisher<std_msgs::msg::String>(prefix + "/lwrcl_status", 10);
    unsigned long valid = 0;
    unsigned long invalid = 0;
    auto subscription = node->create_subscription<sensor_msgs::msg::JointState>(
        prefix + "/joint_states", 10, [&](sensor_msgs::msg::JointState::SharedPtr state) {
            const bool finite = std::all_of(state->position.begin(), state->position.end(),
                                            [](double value) { return std::isfinite(value); });
            if (state->name.size() == 15 && state->position.size() == state->name.size() && finite) {
                ++valid;
            } else {
                ++invalid;
            }
        });
    auto timer = node->create_wall_timer(std::chrono::seconds(1), [&] {
        std_msgs::msg::String message;
        message.data = "{\"valid_joint_states\":" + std::to_string(valid) +
                       ",\"invalid_joint_states\":" + std::to_string(invalid) + "}";
        status->publish(message);
    });
    rclcpp::spin(node);
    rclcpp::shutdown();
}
