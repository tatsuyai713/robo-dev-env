#include "control.hpp"
#include <microduck/client.hpp>
#include <chrono>
#include <iostream>
#ifdef ROBOT_LWRCL
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#endif

int main(int argc,char** argv) try {
    using Clock = std::chrono::steady_clock;
    robot::Policy model;
    if (argc==2 && std::string(argv[1])=="--self-test") {
        auto v=robot::step(model,robot::observe(0,0,0,.2f,0),control);
        std::cout<<"forward="<<v.x<<" lateral="<<v.y<<std::endl;
        return v.x>0 && v.x<=s1_policy::speed ? 0:1;
    }
#ifdef ROBOT_LWRCL
    rclcpp::init(argc,argv);
    struct Shutdown { ~Shutdown(){ rclcpp::shutdown(); } } shutdown;
    using String=std_msgs::msg::String;
    auto node=std::make_shared<rclcpp::Node>("goal_policy");
    auto state=node->create_publisher<String>("/microduck/sdk/state",10);
    auto out=node->create_publisher<String>("/microduck/sdk/policy",10);
#endif
    microduck::Client client;
    client.subscribe(50);
    struct Stop {
        microduck::Client& c;
        ~Stop(){try{c.move(0,0,0);}catch(...){}}
    } stop{client};
    float gx=0,gy=0;
    bool initialized=false, reached=false;
    float distance=0;
    const auto start=Clock::now();
    unsigned frames=0, active=0;
    while (Clock::now()-start < std::chrono::seconds(12)) {
        auto before=Clock::now();
        auto raw=client.state();
        if (Clock::now()-before>std::chrono::milliseconds(200)) throw std::runtime_error("stale state");
        auto& odom=raw.at("odom");
        auto& pos=odom.at("position");
        float x=pos.at(0),y=pos.at(1),yaw=odom.at("yaw");
        if (!std::isfinite(x+y+yaw)) throw std::runtime_error("invalid pose");
        robot::Velocity v{};
        if (Clock::now()-start>=std::chrono::seconds(7)) {
            if (!initialized) {
                gx=x+.20f*std::cos(yaw); gy=y+.20f*std::sin(yaw); initialized=true;
            }
            distance=std::hypot(gx-x,gy-y);
            reached = reached || distance <= s1_policy::goal_tolerance;
            if (!reached) v=robot::step(model,robot::observe(x,y,yaw,gx,gy),control);
            v.y=std::clamp(v.y,-.05f,.05f);
            if (v.x>0) ++active;
        }
        client.move(v.x,v.y,0);
#ifdef ROBOT_LWRCL
        String msg;
        msg.data=raw.dump(); state->publish(msg);
        msg.data=nlohmann::json{{"distance",distance},{"reached",reached},{"vx",v.x},{"vy",v.y},{"active",initialized},{"x",x},{"y",y},{"goal_x",gx},{"goal_y",gy}}.dump();
        out->publish(msg);
        rclcpp::spin_some(node);
        if(!rclcpp::ok()) return 1;
#endif
        if (++frames%50==0) std::cout<<"pose="<<x<<","<<y<<" vx="<<v.x<<std::endl;
    }
    std::cout<<"frames="<<frames<<" active="<<active<<" reached="<<reached<<" distance="<<distance<<std::endl;
    return active>0 && reached ? 0:1;
} catch(const std::exception& e) { std::cerr<<e.what()<<std::endl; return 1; }
