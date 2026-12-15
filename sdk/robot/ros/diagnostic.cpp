#include <chrono>
#include <memory>
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/string.hpp"

int main(int argc, char **argv) {
    rclcpp::init(argc, argv);
    auto node = std::make_shared<rclcpp::Node>("lwrcl_diagnostic");
    auto publisher = node->create_publisher<std_msgs::msg::String>("/sil/lwrcl_status", 10);
    auto timer = node->create_wall_timer(std::chrono::milliseconds(200), [publisher]() {
        std_msgs::msg::String message;
#ifdef LWRCL_NATIVE_IPC
        message.data = "lwrcl Native alive";
#else
        message.data = "lwrcl Zenoh alive";
#endif
        publisher->publish(message);
    });
    rclcpp::spin(node);
    rclcpp::shutdown();
}
