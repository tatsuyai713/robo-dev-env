// s1/motion_source.hpp over a real Zenoh link. pub: an LWRCL app publishing cmd_vel, started with or without the
// resident Zenoh id of the S1 Launcher (robot_units.resident_id). sub: subscribes as the hardware node does, with
// rclcpp::MessageInfo, and applies resident_publisher to each message's publisher gid.
#include <rclcpp/rclcpp.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <s1/motion_source.hpp>
#include <atomic>
#include <chrono>
#include <cstring>
#include <iostream>
#include <thread>

namespace {
// The template overload, on a stand-in with the members of rclcpp::MessageInfo that it reads.
struct Info {
    struct { struct { uint8_t data[16]; } publisher_gid; } rmw{};
    const decltype(rmw)& get_rmw_message_info() const { return rmw; }
};
}

int main(int argc, char** argv) {
    if(argc!=2) return 2;
    if(std::string(argv[1])=="sub") {
        Info info;
        std::memcpy(info.rmw.publisher_gid.data,s1::resident_marker,4);
        if(!s1::resident_publisher(info)) return 3;
        info.rmw.publisher_gid.data[0]^=1;
        if(s1::resident_publisher(info)) return 3;
        if(s1::motion_permission("BENCH")!=s1::Motion::Session || s1::motion_permission("RESIDENT")!=s1::Motion::Resident)
            return 3;
        for(const char* line:{"IDLE","","bench","RESIDENT ","STOP"})
            if(s1::motion_permission(line)!=s1::Motion::None) return 3;
        rclcpp::init(0,nullptr);
        auto node=std::make_shared<rclcpp::Node>("sub");
        std::atomic<int> resident{0}, other{0};
        auto sub=node->create_subscription<geometry_msgs::msg::Twist>("/s1_test/cmd_vel",10,
            [&](const geometry_msgs::msg::Twist&,const rclcpp::MessageInfo& mi){
                ++(s1::resident_publisher(mi)?resident:other);
            });
        rclcpp::executors::SingleThreadedExecutor exec;
        exec.add_node(node);
        const auto end=std::chrono::steady_clock::now()+std::chrono::seconds(4);
        while(std::chrono::steady_clock::now()<end) exec.spin_some(std::chrono::milliseconds(50));
        std::cout<<"resident="<<resident<<" other="<<other<<std::endl;
        rclcpp::shutdown();
        return 0;
    }
    rclcpp::init(0,nullptr);
    auto node=std::make_shared<rclcpp::Node>("pub");
    auto pub=node->create_publisher<geometry_msgs::msg::Twist>("/s1_test/cmd_vel",10);
    geometry_msgs::msg::Twist m;
    m.linear.x=.1;
    for(int i=0;i<50;++i) {
        pub->publish(m);
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    rclcpp::shutdown();
}
