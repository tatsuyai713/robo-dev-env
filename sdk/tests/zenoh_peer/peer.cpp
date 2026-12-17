// Two independent LWRCL apps. No router, DDS daemon, ROS CLI or gateway.
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#include <atomic>
#include <chrono>
#include <iostream>
#include <thread>

int main(int argc, char** argv) {
    if (argc!=2) return 2;
    const bool first = std::string(argv[1])=="first";
    const std::string name = first ? "first" : "second";
    const std::string other = first ? "second" : "first";
    rclcpp::init(argc,argv);
    auto node = std::make_shared<rclcpp::Node>(name);
    using Message = std_msgs::msg::String;
    std::atomic<int> received{0};
    auto sub = node->create_subscription<Message>("/peer/"+other,10,
        [&](Message::SharedPtr msg){ if (msg->data == other) ++received; });
    auto pub = node->create_publisher<Message>("/peer/"+name,10);
#ifdef DUCK_ACL_TEST
    // Use the same two peers for both a positive control and a restricted topic.
    std::atomic<int> commands{0};
    const std::string topic = "/duck_123456789012/microduck/cmd_vel";
    auto cmd_sub = node->create_subscription<Message>(topic, 10,
        [&](Message::SharedPtr msg){ if (msg->data.compare(0, other.size(), other) == 0) ++commands; });
    auto cmd_pub = node->create_publisher<Message>(topic, 10);
#endif
    Message message;
    message.data = name;
    for(int i=0; i<100; ++i) {
        pub->publish(message);
#ifdef DUCK_ACL_TEST
        cmd_pub->publish(message);
#endif
        rclcpp::spin_some(node);
        std::this_thread::sleep_for(std::chrono::milliseconds(40));
    }
    std::cout << name << " received=" << received << std::endl;
#ifdef DUCK_ACL_TEST
    std::cout << name << " commands=" << commands << std::endl;
#endif
    rclcpp::shutdown();
    return received>=3 ? 0 : 1;
}
