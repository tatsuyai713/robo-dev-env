#pragma once
#include <sensor_msgs/msg/imu.hpp>
#include "battery.hpp"
#include <sensor_msgs/msg/joint_state.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <tf2_msgs/msg/tf_message.hpp>
#include <std_msgs/msg/u_int32.hpp>
#include <cmath>
#include <chrono>
#include <cstring>
#include <array>
#include <vector>

namespace onboard {
using namespace sensor_msgs::msg;
using nav_msgs::msg::Odometry;
using tf2_msgs::msg::TFMessage;
using std_msgs::msg::UInt32;
template<class T> using Pub = std::shared_ptr<rclcpp::Publisher<T>>;

// Same 151-byte little-endian subscription as feedback.py. No unaligned loads on ARM.
template<class T> T field(const uint8_t* body, int offset) {
    T v;
    std::memcpy(&v,body+offset,sizeof v);
    return v;
}
struct Sensors {
    Pub<Imu> imu;
    Pub<Odometry> odom;
    Pub<Power> battery;
    Pub<JointState> wheels,joints;
    Pub<UInt32> flags;
    Pub<TFMessage> tf;
    std::string prefix;
    bool first=true;
    std::array<double,4> previous{};
    Sensors(rclcpp::Node& n, std::string ns) :
        imu(n.create_publisher<Imu>("imu",1)),
        odom(n.create_publisher<Odometry>("odom",1)),
        battery(n.create_publisher<Power>("battery",1)),
        wheels(n.create_publisher<JointState>("sdk/wheels",1)),
        joints(n.create_publisher<JointState>("joint_states",1)),
        flags(n.create_publisher<UInt32>("sdk/chassis_flags",1)),
        tf(n.create_publisher<TFMessage>("tf",1)), prefix(ns.substr(1)+"/") {}
    void publish(const std::vector<uint8_t>& data) {
        if(data.size()!=151) return;
        auto b=data.data()+2;
        const auto ns=std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        Imu m{};
        m.header.stamp.sec=ns/1000000000;
        m.header.stamp.nanosec=ns%1000000000;
        m.header.frame_id=prefix+"base_link";
        constexpr double tau=6.283185307179586;
        JointState j{};
        j.header=m.header;
        j.name={"front_left_wheel_joint","front_right_wheel_joint","rear_left_wheel_joint","rear_right_wheel_joint"};
        for(int i:{1,0,2,3}) {
            const double sign=(i==1||i==2)?-1:1;
            const double angle=sign*field<int16_t>(b,8+2*i)*tau/32768.;
            previous[i]=first?angle:previous[i]+std::remainder(angle-previous[i],tau);
            j.position.push_back(previous[i]);
            j.velocity.push_back(sign*field<int16_t>(b,2*i)*tau/60.);
        }
        first=false;
        wheels->publish(j);
        joints->publish(j);
        UInt32 status{};
        status.data=field<uint32_t>(b,108);
        flags->publish(status);
        if(field<uint16_t>(b,139)>0 && b[147]<=100) {
            Power power{};
            power.header=m.header;
            power.voltage=field<uint16_t>(b,139)/1000.f;
            power.temperature=field<int16_t>(b,141)/10.f;
            power.current=field<int32_t>(b,143)/1000.f;
            power.percentage=b[147]/100.f;
            power.present=true;
            power.charge=power.capacity=NAN;
            power.design_capacity=2.4f;
            battery->publish(power);
        }
        float a[18];
        std::memcpy(a,b+36,sizeof a);
        for(float value:a) if(!std::isfinite(value)) return;
        const double y=-a[15]*tau/720,p=-a[16]*tau/720,r=a[17]*tau/720;
        auto& q=m.orientation;
        q.x=sin(r)*cos(p)*cos(y)-cos(r)*sin(p)*sin(y);
        q.y=cos(r)*sin(p)*cos(y)+sin(r)*cos(p)*sin(y);
        q.z=cos(r)*cos(p)*sin(y)-sin(r)*sin(p)*cos(y);
        q.w=cos(r)*cos(p)*cos(y)+sin(r)*sin(p)*sin(y);
        m.linear_acceleration.x=a[9]*9.81;
        m.linear_acceleration.y=-a[10]*9.81;
        m.linear_acceleration.z=-a[11]*9.81;
        m.angular_velocity.x=a[12];
        m.angular_velocity.y=-a[13];
        m.angular_velocity.z=-a[14];
        imu->publish(m);
        Odometry o{};
        o.header=m.header;
        o.header.frame_id=prefix+"odom";
        o.child_frame_id=m.header.frame_id;
        o.pose.pose.position.x=a[0];
        o.pose.pose.position.y=-a[1];
        o.pose.pose.orientation=q;
        o.twist.twist.angular=m.angular_velocity;
        o.twist.twist.linear.x=a[6];
        o.twist.twist.linear.y=-a[7];
        odom->publish(o);
        TFMessage transforms{};
        geometry_msgs::msg::TransformStamped t{};
        t.header=o.header;
        t.child_frame_id=o.child_frame_id;
        t.transform.translation.x=a[0];
        t.transform.translation.y=-a[1];
        t.transform.rotation=q;
        transforms.transforms.push_back(t);
        tf->publish(transforms);
    }
};
}
