#pragma once
#include "detector.hpp"
#include <cmath>
namespace ball {
inline bool check() {
    uint8_t frame[90*160]{};
    if(detect(frame).diameter) return false;
    for(int step=1;step<=3;++step) {
        int cx=72,cy=36,r=4*step;
        for(int y=0;y<90;++y)
            for(int x=0;x<160;++x)
                frame[160*y+x]=((x-cx)*(x-cx)+(y-cy)*(y-cy)<=r*r)?220:45;
        auto d=detect(frame);
        if(std::abs(d.x-cx)>step || std::abs(d.y-cy)>step || d.diameter!=2*r) return false;
    }
    return true;
}
}
