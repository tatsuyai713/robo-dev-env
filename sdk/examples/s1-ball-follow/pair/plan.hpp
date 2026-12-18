#pragma once
#include "channel.hpp"
#include "tracker.hpp"

template<class Node> void plan_step(Node& node,duo::Channel& channel) {
    static int64_t last=0;
    static unsigned count=0;
    const auto frame=channel.read();
    const auto now=duo::now_ns();
    const auto joint=node.joints;
    const auto stamp=joint ? duo::time_ns(joint->header.stamp) : 0;
    bool valid=joint && joint->position.size()==6 && stamp>0 && stamp<=now &&
        now-stamp<=100000000 && frame.stamp_ns>0 && now>=frame.stamp_ns && now-frame.stamp_ns<=100000000 &&
        std::isfinite(joint->position[4]) && std::isfinite(joint->position[5]);
    ball::Detection d{};
    Proposal cmd{};
    if(valid) {
        d=ball::decode(frame.data,joint->position[4]);
        cmd=follow(d);
        if(frame.stamp_ns!=last) {
            last=frame.stamp_ns;
            if(count++%30==0)
                std::fprintf(stderr,"track ms=%lld samples=%u age_us=%lld seen=%d vx=%.3f vy=%.3f wz=%.3f yaw=%.3f pitch=%.3f led=%.0f,%.0f,%.0f\n",
                    (long long)(now/1000000),count,(long long)((now-last)/1000),d.valid(),
                    cmd.vx,cmd.vy,cmd.wz,cmd.yaw,cmd.pitch,255*cmd.r,255*cmd.g,255*cmd.b);
        }
    }
#ifdef PAIR_DRIVE_SECONDS
    static const auto begin=std::chrono::steady_clock::now();
    const auto elapsed=std::chrono::steady_clock::now()-begin;
    const bool done=elapsed>=std::chrono::seconds(PAIR_DRIVE_SECONDS);
    static Tracker guard;
    if(!valid || done) cmd={};
    else cmd=guard.tick(now/1000000,frame.stamp_ns/1000000,stamp/1000000,d,
                         joint->position[4],joint->position[5],0,&cmd);
    std_msgs::msg::ColorRGBA light{};
    light.r=cmd.r; light.g=cmd.g; light.b=cmd.b; light.a=1;
    static unsigned tick=0;
    if(tick++%5==0 || done || !valid || !d.valid()) node.led_color->publish(light);
#ifdef PAIR_NATIVE
    geometry_msgs::msg::TwistStamped out{};
    out.header.stamp.sec=now/1000000000; out.header.stamp.nanosec=now%1000000000;
    out.twist.linear.x=cmd.vx; out.twist.linear.y=cmd.vy;
    out.twist.angular.x=cmd.wz; out.twist.angular.z=cmd.yaw; out.twist.angular.y=cmd.pitch;
    node.follow_rates->publish(out);
#else
    geometry_msgs::msg::Twist wheels{};
    wheels.linear.x=cmd.vx; wheels.linear.y=cmd.vy; wheels.angular.z=cmd.wz;
    robomaster_msgs::msg::GimbalCommand head{};
    head.yaw_speed=cmd.yaw; head.pitch_speed=cmd.pitch;
    node.cmd_vel->publish(wheels); node.gimbal->publish(head);
#endif
    if(elapsed>std::chrono::seconds(PAIR_DRIVE_SECONDS)+std::chrono::milliseconds(200)) {
        std::fprintf(stderr,"tracking complete samples=%u fault=%d\n",count,guard.fault);
        rclcpp::shutdown();
    }
#endif
}
