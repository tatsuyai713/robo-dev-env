// s1/follow_rates.hpp on the host: no robot, no transport. The message is a stand-in with the
// fields of geometry_msgs/msg/TwistStamped that the check reads.
#include <s1/follow_rates.hpp>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>

namespace {
struct Vector { double x=0, y=0, z=0; };
struct Message {
    struct { struct { int32_t sec=0; uint32_t nanosec=0; } stamp; } header;
    struct { Vector linear, angular; } twist;
};
constexpr int64_t ms=1000000;
const int64_t base=1766100000LL*1000000000LL;  // a wall-clock time, 2025-12

Message at(int64_t ns) {
    Message m;
    m.header.stamp.sec=int32_t(ns/1000000000);
    m.header.stamp.nanosec=uint32_t(ns%1000000000);
    m.twist.linear.x=.5;
    return m;
}
int failures=0;
void expect(bool ok, const char* what) {
    if(!ok) { std::fprintf(stderr,"FAIL: %s\n",what); ++failures; }
}
bool near(double a, double b) { return std::abs(a-b)<1e-9; }
// Rejected: all zero and the expected reason.
void refused(const s1::FollowRates& r, const char* reason, const char* what) {
    expect(r.rejected && !std::strcmp(r.rejected,reason) && !r.vx && !r.vy && !r.wz && !r.yaw && !r.pitch, what);
    if(r.rejected && std::strcmp(r.rejected,reason)) std::fprintf(stderr,"  reason: %s\n",r.rejected);
}
}

int main() {
    const double nan=std::numeric_limits<double>::quiet_NaN(), inf=std::numeric_limits<double>::infinity();
    int64_t last=0;
    auto r=s1::follow_rates(at(base),base+10*ms,last);
    expect(!r.rejected && near(r.vx,.5) && last==base,"fresh command accepted");

    refused(s1::follow_rates(at(base),base+20*ms,last),"duplicate or out-of-order stamp","duplicate stamp");
    refused(s1::follow_rates(at(base-5*ms),base+20*ms,last),"duplicate or out-of-order stamp","out-of-order stamp");
    expect(last==base,"refused commands leave last");
    refused(s1::follow_rates(at(base+30*ms-81*ms),base+30*ms,last),"stale (older than 80 ms)","81 ms old");
    expect(!s1::follow_rates(at(base+100*ms-80*ms),base+100*ms,last).rejected,"exactly 80 ms old accepted");
    refused(s1::follow_rates(at(base+200*ms+1),base+200*ms,last),"stamp in the future","1 ns in the future");
    expect(!s1::follow_rates(at(base+200*ms),base+200*ms,last).rejected,"age 0 accepted");

    for(double bad:{nan,inf,-inf}) {
        for(int field=0;field<6;++field) {
            auto m=at(base+300*ms+field);
            double* slots[]={&m.twist.linear.x,&m.twist.linear.y,&m.twist.linear.z,
                             &m.twist.angular.x,&m.twist.angular.y,&m.twist.angular.z};
            *slots[field]=bad;
            refused(s1::follow_rates(m,base+310*ms,last),"non-finite value","NaN/Inf in a field");
        }
    }
    auto lifted=at(base+400*ms);
    lifted.twist.linear.z=.1;
    refused(s1::follow_rates(lifted,base+400*ms,last),"nonzero linear.z","nonzero linear.z");
    auto bad_ns=at(base+500*ms);
    bad_ns.header.stamp.sec-=1;
    bad_ns.header.stamp.nanosec+=1000000000;  // the same instant, written with nanosec >= 1e9
    refused(s1::follow_rates(bad_ns,base+500*ms,last),"nanosec out of range","nanosec >= 1e9");

    // Speed: the planar speed is scaled to 1.5 m/s keeping its direction; rates are clamped to pi/2.
    const double omega=1.5707963267948966;
    auto fast=at(base+600*ms);
    fast.twist.linear.x=3; fast.twist.linear.y=4;
    fast.twist.angular.x=5; fast.twist.angular.y=-5; fast.twist.angular.z=-.25;
    r=s1::follow_rates(fast,base+600*ms,last);
    expect(!r.rejected && near(r.vx,.9) && near(r.vy,1.2),"speed scaled to 1.5 m/s");
    expect(near(r.wz,omega) && near(r.pitch,-omega) && near(r.yaw,-.25),"rates clamped to +-pi/2");
    auto slow=at(base+601*ms);
    slow.twist.linear.x=-1; slow.twist.linear.y=1;
    r=s1::follow_rates(slow,base+601*ms,last);
    expect(!r.rejected && near(r.vx,-1) && near(r.vy,1),"speed under 1.5 m/s kept");

    // The wall clock steps back by 10 s. Fresh commands are accepted again at once.
    const int64_t before=base+700*ms;
    expect(!s1::follow_rates(at(before),before,last).rejected && last==before,"before the step");
    const int64_t stepped=before-10000*ms;
    r=s1::follow_rates(at(stepped),stepped+5*ms,last);
    expect(!r.rejected && last==stepped,"fresh command after a backward step");
    // Stamps from before the step are now in the future and stay refused.
    refused(s1::follow_rates(at(before),stepped+10*ms,last),"stamp in the future","old stamp after the step");
    refused(s1::follow_rates(at(before-50*ms),stepped+10*ms,last),"stamp in the future","older stamp after the step");
    // And ordering holds again from the fresh command on.
    refused(s1::follow_rates(at(stepped),stepped+20*ms,last),"duplicate or out-of-order stamp","duplicate after the step");
    expect(!s1::follow_rates(at(stepped+15*ms),stepped+20*ms,last).rejected,"next command after the step");
    refused(s1::follow_rates(at(stepped-100*ms),stepped+20*ms,last),"stale (older than 80 ms)","stale after the step");

    // The throttled log: one line for a burst of refusals.
    s1::FollowRejectLog log;
    for(int i=0;i<100;++i) log(s1::follow_rates(at(base),base,last),"test");
    log(s1::FollowRates{},"test");  // accepted: nothing

    if(failures) { std::fprintf(stderr,"%d failure(s)\n",failures); return 1; }
    std::puts("follow_rates OK");
}
