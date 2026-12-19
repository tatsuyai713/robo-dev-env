#include <chrono>
#include <memory>
#include <cstring>
#include <string>
#include "rclcpp/rclcpp.hpp"
#include "rmw/rmw.h"
#include "std_msgs/msg/string.hpp"

int main(int argc, char **argv) {
    rclcpp::init(argc, argv);
    auto node = std::make_shared<rclcpp::Node>("lwrcl_diagnostic");
    auto publisher = node->create_publisher<std_msgs::msg::String>("/sil/lwrcl_status", 10);
    // The middleware this build runs on, as rmw reports it (LWRCL Zenoh is rmw_zenoh_cpp-compatible).
    const bool native = std::strcmp(rmw_get_implementation_identifier(), "rmw_lwrcl_native") == 0;
    const std::string status = native ? "lwrcl Native alive" : "lwrcl Zenoh alive";
    auto timer = node->create_wall_timer(std::chrono::milliseconds(200), [publisher, status]() {
        std_msgs::msg::String message;
        message.data = status;
        publisher->publish(message);
    });
    rclcpp::spin(node);
    rclcpp::shutdown();
}
