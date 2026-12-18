#pragma once
#include <cstring>
#include "tracker.hpp"
#include "timing.hpp"
#include <chrono>
#include <cstdio>
#include <cstdlib>

inline void step_motion(App& a) {
    using namespace std::chrono;
#ifndef BALL_SECONDS
#define BALL_SECONDS 0
#endif
    constexpr int64_t duration=1000LL*BALL_SECONDS;
    static const auto begin=steady_clock::now();
    static Timing perf;
    static Tracker tracker;
    static int64_t start=-1, previous=-1;
    static double initial[4]{}, prior[4]{}, travel=0;
    static ball::Detection d{};
    static int64_t seen=0;
    // LWRCL's single-threaded spin serializes this callback and the control
    // timer. Only retain the computed result, never a second pixel buffer.
    static Proposal computed{};
#ifndef BALL_TEST_PATTERN
    static int64_t image_us=0, callback_us=0, inference_us=0;
    if(!a.on_camera_yuy2_) {
        a.on_camera_yuy2_=[&a](const fixedsized_msgs::msg::FixedImage360pYuy2& m) {
            const auto arrival=Timing::us(CLOCK_REALTIME);
            const auto t=Timing::us();
            image_us=int64_t(m.header.stamp.sec)*1000000+m.header.stamp.nanosec/1000;
            callback_us=arrival-image_us;
            d={};
            computed={};
            if(m.width!=640 || m.height!=360 || m.step!=1280 || m.is_bigendian ||
               !ball::yuy2(m.encoding) || m.data.size()!=460800 ||
               callback_us<0 || callback_us>100000) return;
            auto joints=a.joints;
            if(!joints || joints->position.size()!=6 || a.joints_age_ms()>100) return;
            d=ball::observe(m.data.data(),joints->position[4]);
            computed=follow(d);
            inference_us=Timing::us()-t;
        };
    }
#endif
    const int64_t ms=duration_cast<milliseconds>(steady_clock::now()-begin).count();
    const auto now=duration_cast<milliseconds>(system_clock::now().time_since_epoch()).count();
    auto stamp=[](const auto& m) {return int64_t(m.header.stamp.sec)*1000+m.header.stamp.nanosec/1000000;};
    geometry_msgs::msg::TwistStamped out{};
    out.header.stamp.sec=now/1000;
    out.header.stamp.nanosec=(now%1000)*1000000;
    std_msgs::msg::ColorRGBA color{};
    auto j=a.joints;
    auto im=a.camera_yuy2;
    const bool valid=j && j->position.size()==6 && im && im->width==640 &&
        im->height==360 && im->step==1280 && !im->is_bigendian && ball::yuy2(im->encoding) && im->data.size()==460800;
    const char* once=std::getenv("S1_ONESHOT");
    if(!once || std::strcmp(once,"1") || (previous>=0 && ms-previous>120)) tracker.fault=true;
    previous=ms;
    if(valid && ms>=1200 && !tracker.fault) {
        if(start<0) {
            start=ms;
            for(int i=0;i<4;++i) initial[i]=prior[i]=j->position[i];
        }
        double distance=0;
        for(int i=0;i<4;++i) {
            distance+=(j->position[i]-initial[i])*.05/4;
            travel+=std::abs(j->position[i]-prior[i])*.05/4;
            prior[i]=j->position[i];
        }
        bool measure=!duration || ms-start<duration;
        if(measure) perf.tick();
        bool fresh=measure && seen!=stamp(*im);
        auto t=Timing::us();
        if(fresh) {
            seen=stamp(*im);
            perf.frames++;
            perf.age.add(Timing::us(CLOCK_REALTIME)-seen*1000-im->header.stamp.nanosec%1000000/1000);
#ifdef BALL_TEST_PATTERN
            static const bool left=j->position[4]<-.025;
            d=fixture(ms-start,left,j->position[4]);
            computed=follow(d);
#else
            if(image_us!=seen*1000+im->header.stamp.nanosec%1000000/1000) {
                d={};
                computed={};
            } else if(callback_us>=0 && callback_us<=100000) {
                perf.arrival.add(callback_us);
                perf.inference.add(inference_us);
                perf.policy.add(callback_us+inference_us);
            }
#endif
        }
        if(!measure) d={};
        auto u=!measure ? Proposal{} : tracker.tick(now,seen,stamp(*j),d,j->position[4],j->position[5],travel,&computed);
#ifdef BALL_TEST_PATTERN
        // Short, fixed-speed wheel response check, gated by the tracker.
        int elapsed=ms-start;
        if ((elapsed>=900 && elapsed<1460 && u.vx>0) ||
            (elapsed>=2650 && elapsed<3210 && u.vx<0))
            u.vx=std::copysign(.074f,u.vx);
        else u.vx=0;
        u.vy=tracker.turn=0;
#endif
        if(fresh) {
            auto guard_us=Timing::us()-t;
#ifndef BALL_TEST_PATTERN
            if(callback_us>=0 && callback_us<=100000) guard_us+=inference_us;
#endif
            perf.compute.add(guard_us);
            perf.decision.add(Timing::us(CLOCK_REALTIME)-seen*1000-im->header.stamp.nanosec%1000000/1000);
            perf.detected+=d.valid();
        }
        color.r=u.r; color.g=u.g; color.b=u.b; color.a=1;
        out.twist.angular.x=measure ? tracker.turn : 0;
        out.twist.linear.x=u.vx;
        out.twist.linear.y=u.vy;
        out.twist.angular.z=u.yaw;
        out.twist.angular.y=u.pitch;
        static int64_t report=-100;
        if(ms-report>=145 || tracker.fault) {
            report=ms;
            std::fprintf(stderr,"enc %.4f %.4f %.4f %.4f\n",
                j->position[0]-initial[0],j->position[1]-initial[1],
                j->position[2]-initial[2],j->position[3]-initial[3]);
            std::fprintf(stderr,"track ms=%lld x=%.1f y=%.1f d=%.1f vx=%.3f vy=%.3f wz=%.3f yaw=%.3f pitch=%.3f pan=%.4f tilt=%.4f meters=%.4f travel=%.4f fault=%d led=%.0f,%.0f,%.0f\n",
                (long long)(ms-start),d.x,d.y,d.diameter,u.vx,u.vy,out.twist.angular.x,u.yaw,u.pitch,j->position[4],j->position[5],distance,travel,tracker.fault,255*u.r,255*u.g,255*u.b);
        }
    } else if(start>=0) tracker.fault=true;
    if(tracker.fault) std::fprintf(stderr,"tracking fault=1 ms=%lld age=%lld joint=%lld\n",(long long)ms,(long long)(now-seen),(long long)(j?now-stamp(*j):-1));
#ifndef BALL_CHECK_ONLY
#ifndef BALL_LED_ONLY
    a.follow_rates->publish(out);
#endif
    static int64_t sent=-100;
    static bool lit=false;
    bool on=color.r || color.g || color.b;
    if(ms-sent>=100 || on!=lit || tracker.fault) {
        a.led_color->publish(color);
        ++perf.sent; perf.lit+=on;
        sent=ms; lit=on;
    }
#endif
    if(!duration && perf.frames>=1800) {
        perf.report();
        perf=Timing{};
    }
    if(tracker.fault) { perf.report(); rclcpp::shutdown(); return; }
    if(duration && (ms>=duration+3000 || (start>=0 && ms-start>=duration+200))) {
        perf.report();
        std::fprintf(stderr,"tracking complete start=%lld\n", (long long)start);
        rclcpp::shutdown();
    }
}
