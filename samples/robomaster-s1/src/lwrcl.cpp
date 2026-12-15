#include <chrono>
#include <memory>
#include <thread>
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>

int main(int argc, char** argv) {
    rclcpp::init(argc, argv);
    auto node = std::make_shared<rclcpp::Node>("s1_diagnostic");
    auto pub = node->create_publisher<std_msgs::msg::String>("/s1/lwrcl_status", 10);
    for (int i = 0; i < 30; ++i) {
        std_msgs::msg::String msg;
        msg.data = "S1 Android " + std::to_string(i);
        pub->publish(msg);
        std::this_thread::sleep_for(std::chrono::milliseconds(500));
    }
    rclcpp::shutdown();
}
