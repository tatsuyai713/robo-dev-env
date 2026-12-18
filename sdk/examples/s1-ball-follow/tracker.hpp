#pragma once
#include "follow.hpp"
#include <cstdint>

struct Tracker {
    int64_t frame=0;
    Proposal u{};
    bool fault=false;
    float turn=0;

    Proposal tick(int64_t now, int64_t stamp, int64_t telemetry, ball::Detection d,
                  double pan, double tilt, double travel, const Proposal* computed=nullptr) {
        turn=0;
        if (!std::isfinite(pan) || !std::isfinite(tilt) || !std::isfinite(travel) ||
            now<stamp || now<telemetry || stamp<frame) fault=true;
        if (fault || !stamp || !telemetry || now-stamp>100 || now-telemetry>100) {
#ifndef BALL_RAISED
            if(frame) fault=true;
#endif
            return u={};
        }
        frame=stamp;
        if(!d.valid()) return u={};
        u=computed?*computed:follow(d);
        turn=u.wz;
        // Only inhibit outward travel at the S1 controllable endpoints (ROS pitch is positive down).
        if ((pan>=4.36332313 && u.yaw>0)||(pan<=-4.36332313 && u.yaw<0)) u.yaw=0;
        if ((tilt>=.34906585 && u.pitch>0)||(tilt<=-.61086524 && u.pitch<0)) u.pitch=0;
        return u;
    }
};

#ifndef BALL_PLAN_ONLY
inline ball::Detection fixture(int ms,bool left=false,float pan=0) {
    if(ms<0 || ms>=3800) return {};
    const int scale=ms<600?2:ms<1750?1:ms<2350?2:ms<3450?3:2;
    const int cx=ms<600?(left?240:384):320,cy=ms<600?(left?216:144):180;
    static uint8_t image[460800];
    for(int y=0;y<360;++y) for(int x=0;x<640;x+=2) {
        auto p=image+y*1280+2*x;
        bool inside=(y-cy)*(y-cy)+(x-cx)*(x-cx)<=256*scale*scale;
        p[0]=p[2]=inside?95:32;
        p[1]=inside?100:128;
        p[3]=inside?211:128;
    }
    return ball::observe(image,pan);
}
#endif
