#include "control.hpp"
#ifdef ROBOT_SIM_TIME
#include <sim_clock.hpp>
#include <cstdlib>
#endif
#include <microduck/client.hpp>
#include <chrono>
#include <iostream>
#ifdef ROBOT_LWRCL
#include <rclcpp/rclcpp.hpp>
#include <diagnostics.hpp>
#include "signal_control.hpp"
#include <std_msgs/msg/string.hpp>
#endif

int main(int argc,char** argv) try {
    using Clock = std::chrono::steady_clock;
    robot::Policy model;
    if (argc==2 && std::string(argv[1])=="--self-test") {
        auto v=robot::checked_action(model,robot::observe(0,0,0,.2f,0),control);
        std::cout<<"forward="<<v.x<<" lateral="<<v.y<<std::endl;
        return v.x>0 ? 0:1;
    }
#ifdef ROBOT_LWRCL
    rclcpp::init(argc,argv);
    struct Shutdown { ~Shutdown(){ rclcpp::shutdown(); } } shutdown;
    using String=std_msgs::msg::String;
    auto node=std::make_shared<rclcpp::Node>("goal_policy", ROBOT_NODE_NAMESPACE);
#ifdef ROBOT_SIM_TIME
    // Direct SIL frames carry the exact physics tick. Avoid racing the
    // corresponding ROS message against the socket delivering the frame.
    const bool synchronous = std::getenv("DUCK_FRAME_CLOCK") != nullptr;
    decltype(robot::follow_sim_clock(node)) sim_clock;
    if (synchronous) node->get_clock()->enable_ros_time_override();
    else sim_clock = robot::follow_sim_clock(node);
#endif
    robot::PackageHealth health(robot::diagnostics(node));
    RobotSignals signals(node);
    auto state=node->create_publisher<String>("microduck/sdk/state",10);
    auto out=node->create_publisher<String>("microduck/sdk/policy",10);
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
#ifdef ROBOT_SIM_TIME
    int64_t first_tick = 0, previous_tick = 0;
    auto last_update = start;
#endif
    while (true) {
        auto before=Clock::now();
        auto raw=client.state();
#ifdef ROBOT_LWRCL
        health.received();
#endif
        if (Clock::now()-before>std::chrono::milliseconds(200)) throw std::runtime_error("stale state");
#ifdef ROBOT_SIM_TIME
        rclcpp::spin_some(node);
        if (synchronous)
            node->get_clock()->set_ros_time_override(rclcpp::Time(raw.at("t_ns").get<int64_t>()));
        const auto tick = node->now().nanoseconds();
        if (tick < previous_tick) throw std::runtime_error("SIM clock moved backwards");
        if (tick == previous_tick) {
            if (Clock::now()-last_update > std::chrono::seconds(5))
                throw std::runtime_error("No progress on /sim/clock");
            continue;
        }
        last_update = Clock::now();
        if (!synchronous && !first_tick) first_tick = tick;
        previous_tick = tick;
        const auto elapsed = std::chrono::nanoseconds(tick-first_tick);
#else
        const auto elapsed = Clock::now()-start;
#endif
        auto& odom=raw.at("odom");
        auto& pos=odom.at("position");
        float x=pos.at(0),y=pos.at(1),yaw=odom.at("yaw");
        if (!std::isfinite(x+y+yaw)) throw std::runtime_error("invalid pose");
        if (elapsed >= std::chrono::seconds(12)) {
            if (initialized) distance=std::hypot(gx-x,gy-y);
            break;
        }
        robot::Velocity v{};
        if (elapsed>=std::chrono::seconds(7)) {
            if (!initialized) {
                gx=x+.20f*std::cos(yaw); gy=y+.20f*std::sin(yaw); initialized=true;
            }
            distance=std::hypot(gx-x,gy-y);
            reached = reached || distance <= s1_policy::goal_tolerance;
            if (!reached) {
                const auto obs=robot::observe(x,y,yaw,gx,gy);
                if (client.uses_robotd()) {
                    v=robot::checked_action(model,obs,control);
                } else {
                    v=robot::step(model,obs,control);
                    v.y=std::clamp(v.y,-.05f,.05f);
                }
            }
            if (v.x>0) ++active;
        }
        client.move(v.x,v.y,0);
#ifdef ROBOT_LWRCL
        on_signals(signals);
        String msg;
        msg.data=raw.dump(); state->publish(msg);
        msg.data=nlohmann::json{{"distance",distance},{"reached",reached},{"vx",v.x},{"vy",v.y},{"active",initialized},{"x",x},{"y",y},{"goal_x",gx},{"goal_y",gy}}.dump();
        out->publish(msg);
        health.sent();
        rclcpp::spin_some(node);
        if(!rclcpp::ok()) return 1;
#endif
        if (++frames%50==0) std::cout<<"pose="<<x<<","<<y<<" vx="<<v.x<<std::endl;
    }
    std::cout<<"frames="<<frames<<" active="<<active<<" reached="<<reached<<" distance="<<distance<<std::endl;
#ifdef ROBOT_SIM_TIME
    if (reached && distance > s1_policy::goal_tolerance) {
        std::cerr << "Goal reached but outside tolerance at SIM end" << std::endl;
        return 1;
    }
#endif
    return active>0 && reached ? 0:1;
} catch(const std::exception& e) { std::cerr<<e.what()<<std::endl; return 1; }
