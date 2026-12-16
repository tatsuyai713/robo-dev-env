#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>
#include <sys/prctl.h>
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#include <std_msgs/msg/int16_multi_array.hpp>
#include "microphone.hpp"
#include "raw.hpp"
#include "system.hpp"
#include "services.hpp"
#include "input_state.hpp"
#include "sensors.hpp"
#include "controls.hpp"
#include "preview.hpp"

using Node = std::shared_ptr<rclcpp::Node>;

// Only telemetry consumes the control lease. Other processes observe EOF only.
static bool running(int ms) {
    pollfd parent{0,0,0};
    int result=poll(&parent,1,ms);
    return rclcpp::ok() && (!result || (result<0 && errno==EINTR));
}

static void hardware(Node node) {
    using Message=std_msgs::msg::String;
    auto raw=node->create_publisher<Message>("sdk/raw",1);
    auto system=node->create_publisher<Message>("sdk/system",1);
    auto services=node->create_publisher<Message>("sdk/services",1);
    auto inputs=node->create_publisher<Message>("sdk/inputs",1);
    auto emit=[](const auto& pub,auto sample) {
        if(!pub->get_subscription_count()) return;
        Message m;
        m.data=sample();
        pub->publish(m);
    };
    unsigned tick=0;
    do {
        emit(raw,s1::raw_json);
        emit(inputs,s1::input_state_json);
        if(tick++%10==0) {
            emit(system,s1::system_json);
            emit(services,s1::services_json);
        }
    } while(running(100));
}

static void microphone(Node node) {
    using Message=std_msgs::msg::Int16MultiArray;
    auto pub=node->create_publisher<Message>("audio",1);
    Message m;
    s1::Microphone::Block block;
    while(running(250)) {
        if(!pub->get_subscription_count()) continue;
        try {
            s1::Microphone input;
            while(running(0) && pub->get_subscription_count()) {
                input.read(block);
                m.data.assign(block.begin(),block.end());
                pub->publish(m);
            }
        } catch(const std::exception& e) {
            std::cerr<<"s1_mic: "<<e.what()<<std::endl;
            if(!running(1000)) break;
        }
    }
}

static void telemetry(Node node,const std::string& ns) {
    onboard::Sensors sensors(*node,ns);
    s1::SensorSubscription bus;
    bus.start({},[&](const auto& data){ sensors.publish(data); });
    onboard::Controls controls(*node,bus);
    std::string lease;
    while(rclcpp::ok() && std::getline(std::cin,lease)) {
        controls.authorize(lease=="BENCH");
        rclcpp::spin_some(node);
    }
}

int main(int argc,char** argv) {
    const char* ns=std::getenv("S1_NAMESPACE");
    if(!ns || !*ns || argc!=1) return 2;
    std::string role=argv[0];
    prctl(PR_SET_NAME,role.c_str(),0,0,0);
    rclcpp::init(0,nullptr);
    {
        auto node=std::make_shared<rclcpp::Node>(role,ns);
        if(role=="s1_hw") hardware(node);
        else if(role=="s1_mic") microphone(node);
        else if(role=="s1_camera") onboard::preview(*node,ns,running);
        else if(role=="s1_telemetry") telemetry(node,ns);
        else return 2;
    }
    rclcpp::shutdown();
}
