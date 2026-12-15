#include <atomic>
#include <chrono>
#include <thread>
#include <iostream>
#include <memory>
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/string.hpp"

int main(int argc, char **argv) {
    int result = 0;
#ifdef LWRCL_NATIVE_IPC
    const bool listen = argc == 2 && std::string(argv[1]) == "--receive";
    const bool send = argc == 2 && std::string(argv[1]) == "--send";
#endif
    rclcpp::init(argc, argv);
    {
        auto node = std::make_shared<rclcpp::Node>("microduck_status");
        auto publisher = node->create_publisher<std_msgs::msg::String>("/microduck/status", 10);
        std_msgs::msg::String message;
        message.data = "Microduck lwrcl";
#ifdef LWRCL_NATIVE_IPC
        using namespace std::chrono_literals;
        std::atomic<bool> received{false};
        if (send) {
            for (int i = 0; i < 20; ++i) {
                publisher->publish(message);
                std::this_thread::sleep_for(50ms);
            }
        } else {
            auto sub = node->create_subscription<std_msgs::msg::String>(
                "/microduck/status", 10, [&](std_msgs::msg::String::SharedPtr msg) {
                    if (msg->data == message.data) received = true;
                });
            auto deadline = std::chrono::steady_clock::now() + 5s;
            while (!received && std::chrono::steady_clock::now() < deadline) {
                if (!listen) publisher->publish(message);
                rclcpp::spin_some(node);
                std::this_thread::sleep_for(10ms);
            }
            if (received) std::cout << (listen ? "Native IPC OK" : "Native loopback OK") << std::endl;
            else result = 1;
        }
#else
        publisher->publish(message);
#endif
#ifdef LWRCL_NATIVE_IPC
        if (!listen)
#endif
        std::cout << "Published /microduck/status: " << message.data << std::endl;
    }
    rclcpp::shutdown();
    return result;
}
