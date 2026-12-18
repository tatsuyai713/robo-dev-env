#include "detector.hpp"
#include "weights.hpp"
#include <algorithm>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace ball {
static float classify(const uint8_t* p, int step) {
    float input[144];
    int total=0;
    for(int y=0;y<12;y++)
        for(int x=0;x<12;x++) {
            int v=p[step*(160*y+x)];
            total+=v;
            input[y*12+x]=v;
        }
    float mean=total*(1.f/144);
    float hidden[32];
#ifdef __ARM_NEON
    float32x4_t h[8];
    for(int k=0;k<8;k++) h[k]=vld1q_f32(bias+4*k);
    for(int i=0;i<144;i++) {
        float v=(input[i]-mean)*(1.f/128);
        for(int k=0;k<8;k++)
            h[k]=vmlaq_n_f32(h[k],vld1q_f32(weights+32*i+4*k),v);
    }
    for(int k=0;k<8;k++) vst1q_f32(hidden+4*k,h[k]);
#else
    std::copy_n(bias,32,hidden);
    for(int i=0;i<144;i++)
        for(int k=0;k<32;k++)
            hidden[k]+=weights[i*32+k]*(input[i]-mean)*(1.f/128);
#endif
    float score=offset[0];
    for(int k=0;k<32;k++) score+=std::max(0.f,hidden[k])*head[k];
    return score;
}

// Four central samples must stand out from the background on every side.
// Reject straight edges and uniform regions before evaluating the MLP.
static bool candidate(const uint8_t* p, int step) {
    auto at=[=](int x,int y){return int(p[(160*y+x)*step]);};
    int center=(at(5,5)+at(5,6)+at(6,5)+at(6,6))/4;
    int limit=center-45;
    if(center<130 || at(0,0)>limit || at(11,0)>limit ||
       at(0,11)>limit || at(11,11)>limit) return false;
    int dark=0;
    for(int i : {4,7}) {
        dark+=(at(i,0)<limit)+(at(i,11)<limit)+(at(0,i)<limit)+(at(11,i)<limit);
    }
    if(dark<6) return false;
    // Require a filled interior and a darker perimeter, with tolerance for
    // quantized center coordinates and partial shadows.
    int filled=0, background=0;
    for(int y=0;y<12;++y)
        for(int x=0;x<12;++x) {
            int r2=(x-6)*(x-6)+(y-6)*(y-6);
            if(r2<=9) filled+=at(x,y)>center-35;
            if(r2>=25) background+=at(x,y)<limit;
        }
    return filled>=26 && background>=68;
}

Detection detect(const uint8_t* image, bool filter, int* evaluated) {
    if(evaluated) *evaluated=0;
    Detection best{0,0,0,4.f};
    if(!image) return best;
    for(int step=1;step<=3;step++)
        for(int y=0;y+12*step<=90;y+=3*step)
            for(int x=0;x+12*step<=160;x+=3*step) {
                if(filter && !candidate(image+y*160+x,step)) continue;
                if(evaluated) ++*evaluated;
                float score=classify(image+y*160+x,step);
                if(score>best.logit) best={x+6*step,y+6*step,8*step,score};
            }
    return best;
}
}
