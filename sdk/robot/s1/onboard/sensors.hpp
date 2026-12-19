#pragma once
#include <sensor_msgs/msg/imu.hpp>
#include "battery.hpp"
#include "gimbal_travel.hpp"  // /sdk/robot/s1
#ifdef S1_TELEMETRY_AUTH
#include "telemetry_auth.hpp"
#include <std_msgs/msg/byte_multi_array.hpp>
#endif
#include <sensor_msgs/msg/joint_state.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <tf2_msgs/msg/tf_message.hpp>
#include <std_msgs/msg/u_int32.hpp>
#include <algorithm>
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
// Angles of the gimbal relative to the chassis, in the units of the frame (0.1 deg).
// The layout is GimbalPosSubject ('<hhhhB') of DJI's public SDK: yaw and pitch
// against the ground, then yaw and pitch against the chassis. The frame carries no
// gimbal rate, so it is the difference over up to five earlier frames: 100 ms at
// 50 Hz, a resolution of 1 deg/s. A gap above 100 ms starts a new window.
class GimbalJoints {
    using Clock=std::chrono::steady_clock;
    struct Sample { Clock::time_point time; int yaw,pitch; };
    std::array<Sample,6> window{};
    unsigned newest=0,count=0;
public:
    std::array<double,2> position{},velocity{}; // gimbal_joint, blaster_joint
    void update(const uint8_t* body,Clock::time_point now=Clock::now()) {
        // DJI: +yaw right, +pitch up. URDF: yaw about +z (left), pitch about +y (down).
        constexpr double scale=-6.283185307179586/3600;
        if(count && now-window[newest].time>std::chrono::milliseconds(100)) count=0;
        newest=(newest+1)%window.size();
        window[newest]={now,field<int16_t>(body,116),field<int16_t>(body,118)};
        count=std::min<unsigned>(count+1,window.size());
        const auto& last=window[newest];
        const auto& first=window[(newest+window.size()+1-count)%window.size()];
        const double dt=std::chrono::duration<double>(last.time-first.time).count();
        position={scale*last.yaw,scale*last.pitch};
        velocity={dt>0?scale*(last.yaw-first.yaw)/dt:0,dt>0?scale*(last.pitch-first.pitch)/dt:0};
    }
};
struct Sensors {
#ifdef S1_TELEMETRY_AUTH
    using Envelope=std_msgs::msg::ByteMultiArray;
    s1::TelemetryAuth auth;
    Pub<Envelope> signed_imu,signed_odom;
    Envelope packet;
    rclcpp::SerializedMessage cdr;  // reused: no allocation once it has grown
    template<class T> void publish_signed(const Pub<Envelope>& out, unsigned char signal, const T& value) {
        rclcpp::Serialization<T>().serialize_message(&value,&cdr);
        const auto& raw=cdr.get_rcl_serialized_message();
        auth.sign(signal,reinterpret_cast<const uint8_t*>(raw.buffer),raw.buffer_length,packet.data);
        out->publish(packet);
    }
#endif
    Pub<Imu> imu;
    Pub<Odometry> odom;
    Pub<Power> battery;
    Pub<JointState> wheels,joints;
    Pub<UInt32> flags;
    Pub<TFMessage> tf;
    // The newest gimbal angles (pan, tilt), for the travel limits of gimbal commands (controls.hpp).
    s1::GimbalAngles angles;
    // One bus reader owns these objects. publish() serializes before return.
    Imu m{};
    JointState wheel{},j{};
    Odometry o{};
    TFMessage transforms{};
    Power power{};
    bool first=true;
    std::array<double,4> previous{};
    GimbalJoints gimbal;
    Sensors(rclcpp::Node& n, std::string ns) :
        imu(n.create_publisher<Imu>("imu",1)),
        odom(n.create_publisher<Odometry>("odom",1)),
        battery(n.create_publisher<Power>("battery",1)),
        wheels(n.create_publisher<JointState>("sdk/wheels",1)),
        joints(n.create_publisher<JointState>("joint_states",1)),
        flags(n.create_publisher<UInt32>("sdk/chassis_flags",1)),
        tf(n.create_publisher<TFMessage>("tf",1)) {
#ifdef S1_TELEMETRY_AUTH
        signed_imu=n.create_publisher<Envelope>("sdk/auth/imu",1);
        signed_odom=n.create_publisher<Envelope>("sdk/auth/odom",1);
#endif
        const auto prefix=ns.substr(1)+"/";
        m.header.frame_id=prefix+"base_link";
        wheel.header.frame_id=j.header.frame_id=power.header.frame_id=m.header.frame_id;
        wheel.name={"front_left_wheel_joint","front_right_wheel_joint","rear_left_wheel_joint","rear_right_wheel_joint"};
        j.name=wheel.name;
        j.name.insert(j.name.end(),{"gimbal_joint","blaster_joint"});
        wheel.position.resize(4); wheel.velocity.resize(4);
        j.position.resize(6); j.velocity.resize(6);
        o.header.frame_id=prefix+"odom";
        o.child_frame_id=m.header.frame_id;
        transforms.transforms.resize(1);
        transforms.transforms[0].header.frame_id=o.header.frame_id;
        transforms.transforms[0].child_frame_id=o.child_frame_id;
    }
    void publish(const std::vector<uint8_t>& data) {
        if(data.size()!=151) return;
        auto b=data.data()+2;
        const auto ns=std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        m.header.stamp.sec=ns/1000000000;
        m.header.stamp.nanosec=ns%1000000000;
        constexpr double tau=6.283185307179586;
        wheel.header.stamp=j.header.stamp=m.header.stamp;
        int index=0;
        for(int i:{1,0,2,3}) {
            const double sign=(i==1||i==2)?-1:1;
            const double angle=sign*field<int16_t>(b,8+2*i)*tau/32768.;
            previous[i]=first?angle:previous[i]+std::remainder(angle-previous[i],tau);
            wheel.position[index]=j.position[index]=previous[i];
            wheel.velocity[index]=j.velocity[index]=sign*field<int16_t>(b,2*i)*tau/60.;
            ++index;
        }
        first=false;
        if(wheels->get_subscription_count()) wheels->publish(wheel);
        gimbal.update(b);
        angles.set(gimbal.position[0],gimbal.position[1]);
        if(joints->get_subscription_count()) {
            std::copy_n(gimbal.position.begin(),2,j.position.begin()+4);
            std::copy_n(gimbal.velocity.begin(),2,j.velocity.begin()+4);
            joints->publish(j);
        }
        UInt32 status{};
        status.data=field<uint32_t>(b,108);
        if(flags->get_subscription_count()) flags->publish(status);
        if(battery->get_subscription_count() && field<uint16_t>(b,139)>0 && b[147]<=100) {
            power.header.stamp=m.header.stamp;
            power.voltage=field<uint16_t>(b,139)/1000.f;
            power.temperature=field<int16_t>(b,141)/10.f;
            power.current=field<int32_t>(b,143)/1000.f;
            power.percentage=b[147]/100.f;
            power.present=true;
            power.charge=power.capacity=NAN;
            power.design_capacity=2.4f;
            battery->publish(power);
        }
        const bool send_imu=imu->get_subscription_count(),send_odom=odom->get_subscription_count(),send_tf=tf->get_subscription_count();
#ifdef S1_TELEMETRY_AUTH
        const bool sign_imu=signed_imu->get_subscription_count(),sign_odom=signed_odom->get_subscription_count();
#else
        constexpr bool sign_imu=false,sign_odom=false;
#endif
        if(!send_imu && !send_odom && !send_tf && !sign_imu && !sign_odom) return;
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
        if(send_imu) imu->publish(m);
#ifdef S1_TELEMETRY_AUTH
        if(sign_imu) publish_signed(signed_imu,1,m);
#endif
        if(!send_odom && !send_tf && !sign_odom) return;
        o.header.stamp=m.header.stamp;
        o.pose.pose.position.x=a[0];
        o.pose.pose.position.y=-a[1];
        o.pose.pose.orientation=q;
        o.twist.twist.angular=m.angular_velocity;
        o.twist.twist.linear.x=a[6];
        o.twist.twist.linear.y=-a[7];
        if(send_odom) odom->publish(o);
#ifdef S1_TELEMETRY_AUTH
        if(sign_odom) publish_signed(signed_odom,2,o);
#endif
        if(!send_tf) return;
        auto& t=transforms.transforms.front();
        t.header.stamp=m.header.stamp;
        t.transform.translation.x=a[0];
        t.transform.translation.y=-a[1];
        t.transform.rotation=q;
        tf->publish(transforms);
    }
};
}
