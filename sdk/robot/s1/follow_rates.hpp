#pragma once
// local/follow_rates (geometry_msgs/TwistStamped): the timestamped drive command of an app.
//   linear.x, linear.y   chassis velocity m/s        angular.x   chassis yaw rate rad/s
//   angular.z, angular.y gimbal yaw and pitch rate rad/s
// One check for both ways it reaches the robot: the relay of a Native app (relay/relay.cpp)
// and the hardware node's own Zenoh subscription (s1/onboard/controls.hpp).
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>

namespace s1 {
struct FollowRates {
    double vx=0, vy=0, wz=0;   // chassis
    double yaw=0, pitch=0;     // gimbal
    const char* rejected=nullptr;  // why the command became a stop; nullptr when accepted
};

// A command that is newer than the last one, at most 80 ms old and finite, limited to the
// robot's range. Anything else is a stop (all zero) with the reason in rejected.
// last keeps the newest accepted stamp.
template<class Message> FollowRates follow_rates(const Message& in, int64_t now_ns, int64_t& last) {
    const auto& s=in.header.stamp;
    const int64_t stamp=int64_t(s.sec)*1000000000LL+s.nanosec;
    const int64_t age=now_ns-stamp;
    const auto& v=in.twist;
    auto finite=[](const auto& p) { return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z); };
    // The wall clock stepped back (NTP, a manual set): last is ahead of now and would refuse
    // every command until the clock passed it again. Forget it. This reopens replay in a
    // bounded way: a stamp is still accepted only within 0-80 ms before now, so right after
    // the step the old commands (stamped after the new now) lie in the future and are
    // refused. But with no live publisher refreshing last, as the clock runs through the old
    // interval again each recorded command comes back into the 80 ms window and is accepted
    // in stamp order, as if it were live. A fresh command from a live publisher sets last to
    // the present and orders everything older out again. follow_rates is not authenticated
    // anyway, and motion still needs the bench lease.
    if(now_ns<last) last=0;
    FollowRates out;
    if(s.nanosec>=1000000000) out.rejected="nanosec out of range";
    else if(!finite(v.linear) || !finite(v.angular)) out.rejected="non-finite value";
    else if(v.linear.z) out.rejected="nonzero linear.z";
    else if(age<0) out.rejected="stamp in the future";
    else if(age>80000000) out.rejected="stale (older than 80 ms)";
    else if(stamp<=last) out.rejected="duplicate or out-of-order stamp";
    if(out.rejected) return out;
    last=stamp;
    constexpr double omega=1.5707963267948966;
    const double scale=std::max(1.,std::hypot(v.linear.x,v.linear.y)/1.5);
    out.vx=v.linear.x/scale;
    out.vy=v.linear.y/scale;
    out.wz=std::clamp(v.angular.x,-omega,omega);
    out.yaw=std::clamp(v.angular.z,-omega,omega);
    out.pitch=std::clamp(v.angular.y,-omega,omega);
    return out;
}

// At most one line per second about refused commands: the latest reason and how many.
class FollowRejectLog {
    std::chrono::steady_clock::time_point next{};
    unsigned count=0;
public:
    void operator()(const FollowRates& rates, const char* who) {
        if(!rates.rejected) return;
        ++count;
        const auto now=std::chrono::steady_clock::now();
        if(now<next) return;
        std::fprintf(stderr,"%s: local/follow_rates refused (%s), %u since the last report; stopping\n",
                     who,rates.rejected,count);
        count=0;
        next=now+std::chrono::seconds(1);
    }
};
}
