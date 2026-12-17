// Same program on S1 and in SIM. No host-side velocity loop.
#include <rclcpp/rclcpp.hpp>
#ifdef __ANDROID__
#include <s1/cpu_placement.h>
#endif
#include <geometry_msgs/msg/twist.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <mutex>
#include <thread>
#include <numeric>
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Wheels = sensor_msgs::msg::JointState;
using Twist = geometry_msgs::msg::Twist;
using Color = std_msgs::msg::ColorRGBA;

int main() {
    const char* ns = std::getenv("S1_NAMESPACE");
    if (!ns || !*ns) return 2;
    constexpr double weights[]={POLICY_WEIGHTS};
    static_assert(sizeof(weights)/sizeof(double)==5);
    const auto [cruise,rise,fall,offset,shape]=weights;
#ifdef __ANDROID__
    // Keep this single inference loop off the firmware and media cores.
    if(s1_place_current(1u<<2)) std::cerr<<"CPU placement unavailable"<<std::endl;
#endif
    rclcpp::init(0,nullptr);
    auto node=std::make_shared<rclcpp::Node>("smooth_roundtrip",ns);
    auto drive=node->create_publisher<Twist>("cmd_vel",1);
    auto leds=node->create_publisher<Color>("leds/color",1);
    std::mutex mutex;
    double distance=0;
    Clock::time_point stamp{};
    auto sub=node->create_subscription<Wheels>("sdk/wheels",1,[&](Wheels::SharedPtr w){
        if(w->position.size()!=4) return;
        double x=std::accumulate(w->position.begin(),w->position.end(),0.)*.05/4;
        if(!std::isfinite(x)) return;
        std::lock_guard<std::mutex> lock(mutex);
        distance=x;
        stamp=Clock::now();
    });
    auto color=[&](float r,float g,float b){
        Color c{}; c.r=r;c.g=g;c.b=b;c.a=1;leds->publish(c);
    };
    constexpr float palette[][3]={{0,1,0},{0,.4,1},{1,.35,0},{.65,0,1}};
    const auto start=Clock::now()+5s;
    auto next=start;
    double origin=0,base=0,change=0,brake=-1;
    int leg=0,last=-1;
    bool started=false;
    std::cout<<"Round trip on "<<ns<<" in 5 seconds"<<std::endl;
    while(rclcpp::ok() && leg<2) {
        rclcpp::spin_some(node);
        auto now=Clock::now();
        if(now<next) {
            std::this_thread::sleep_until(std::min(next,now+10ms));
            continue;
        }
        // Absorb small wake-up delays without sending a burst after a stall.
        next=std::max(next+50ms,now+45ms);
        double x;
        {
            std::lock_guard<std::mutex> lock(mutex);
            if(now-stamp>500ms) {std::cerr<<"Wheel feedback expired"<<std::endl;break;}
            x=distance;
        }
        if(!started){base=origin=x;started=true;}
        double t=std::chrono::duration<double>(now-start).count();
        double sign=leg?-1:1, travel=sign*(x-origin);
        if(t-change>30 || travel<-.035 || travel>1.6 || (t-change>3 && travel<.01)) {
            std::cerr<<"Invalid progress: "<<travel<<" m at "<<t<<std::endl;
            break;
        }
        if(brake<0 && 1.5-travel<=cruise*fall/2+offset) brake=t;
        double u=std::clamp(brake<0?(t-change)/rise:1-(t-brake)/fall,0.,1.);
        Twist cmd{};
        cmd.linear.x=sign*cruise*(u*u*(3-2*u)+shape*u*u*(1-u)*(1-u)*(2*u-1));
        drive->publish(cmd);
        int index=int(t/2)%4;
        if(index!=last) {
            auto c=palette[index]; color(c[0],c[1],c[2]); last=index;
        }
        if(brake>=0 && u==0) {
            std::cout<<"LEG "<<travel<<" "<<t<<" "<<x-base<<std::endl;
            ++leg;origin=x;change=t;brake=-1;
        }
    }
    drive->publish(Twist{});
    if(started) color(0,.78,.78);
    std::this_thread::sleep_for(250ms);
    rclcpp::shutdown();
    return leg==2?0:1;
}
