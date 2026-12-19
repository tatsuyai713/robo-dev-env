#include <chrono>
#include <condition_variable>
#include <iostream>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <cstring>
#include "rclcpp/rclcpp.hpp"
#include "rmw/rmw.h"
#include "std_msgs/msg/string.hpp"

using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Message = std_msgs::msg::String;

int main(int argc, char **argv) {
    const bool echo = argc == 2 && std::string(argv[1]) == "--echo";
    if (std::strcmp(rmw_get_implementation_identifier(), "rmw_lwrcl_native") != 0) {
        std::cerr << "Native transport required, not " << rmw_get_implementation_identifier() << std::endl;
        return 2;
    }
    rclcpp::init(argc, argv);
    auto node = std::make_shared<rclcpp::Node>(echo ? "ci_echo" : "ci_probe");
    if (echo) {
        auto reply = node->create_publisher<Message>("/ci/reply", 10);
        auto sub = node->create_subscription<Message>("/ci/request", 10,
            [&](Message::SharedPtr msg) { reply->publish(*msg); });
        std::cout << "ready" << std::endl;
        rclcpp::spin(node);
        rclcpp::shutdown();
        return 0;
    }

    auto publisher = node->create_publisher<Message>("/ci/request", 10);
    std::mutex mutex;
    std::condition_variable event;
    std::string received;
    Clock::time_point done;
    auto sub = node->create_subscription<Message>("/ci/reply", 10, [&](Message::SharedPtr msg) {
        std::lock_guard lock(mutex);
        done = Clock::now();
        received = msg->data;
        event.notify_one();
    });
    std::thread worker([&] { rclcpp::spin(node); });
    int status = 0;
    auto release = Clock::now();
    std::cout << "sequence,latency_us,completion_us\n";
    for (int i = 0; i < 320; ++i) {
        Message sample;
        sample.data = std::to_string(i);
        std::this_thread::sleep_until(release);
        const auto sent = Clock::now();
        publisher->publish(sample);
        std::unique_lock lock(mutex);
        if (!event.wait_until(lock, sent + 100ms, [&] { return !received.empty(); }) || received != sample.data) {
            std::cerr << "Missing or mismatched Native reply " << i << std::endl;
            status = 1;
            break;
        }
        received.clear();
        if (i >= 20) {
            const auto us = [](auto dt) { return std::chrono::duration<double, std::micro>(dt).count(); };
            std::cout << i - 20 << ',' << us(done - sent) << ',' << us(done - release) << '\n';
        }
        release += 20ms;
    }
    rclcpp::shutdown();
    worker.join();
    return status;
}
