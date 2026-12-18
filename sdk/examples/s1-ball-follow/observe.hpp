#pragma once
#include "follow.hpp"
#include <chrono>
#include <cstdio>
inline void observe(const fixedsized_msgs::msg::FixedImage360pYuy2& m,float pan) {
    using namespace std::chrono;
    static int64_t last=0;
    const int64_t t=int64_t(m.header.stamp.sec)*1000000000+m.header.stamp.nanosec;
    const auto age=duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count()-t;
    if(m.width!=640 || m.height!=360 || m.step!=1280 || m.is_bigendian || !ball::yuy2(m.encoding) ||
       m.data.size()!=460800 || t<=last || age<0 || age>200000000) return;
    last=t;
    const auto d=ball::observe(m.data.data(),pan);
    const auto u=follow(d);
    static unsigned n=0;
    if(n++%6==0) std::fprintf(stderr,"preview x=%.1f y=%.1f d=%.1f yaw=%.3f pitch=%.3f vx=%.3f vy=%.3f wz=%.3f led=%.0f,%.0f,%.0f\n",
                             d.x,d.y,d.diameter,u.yaw,u.pitch,u.vx,u.vy,u.wz,u.r*255,u.g*255,u.b*255);
}
