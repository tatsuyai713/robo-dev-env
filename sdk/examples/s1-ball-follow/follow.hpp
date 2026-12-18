#pragma once
#include "actor.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace ball {
template<class FixedString> bool yuy2(const FixedString& text) {
    constexpr char format[]="yuv422_yuy2";
    return text.size==sizeof(format)-1 && std::equal(format,format+sizeof(format)-1,text.data.begin());
}

struct Detection {
    float x{}, y{}, diameter{};
    float logits[12]{};
    bool valid() const {
        for(float z: logits) if(!std::isfinite(z)) return false;
        return logits[8]>0;
    }
};

template<int N,int M>
inline void dense(const float (&in)[N],float (&out)[M],const float (&w)[N*M],
                  const float (&bias)[M],bool relu=true) {
    for(int i=0;i<M;++i) {
        float v=bias[i];
        for(int j=0;j<N;++j) v+=w[i*N+j]*in[j];
        out[i]=relu?std::max(0.f,v):v;
    }
}

#ifdef BALL_CONTEXT_CNN
// Four neighbouring outputs share each weight load. Inputs have D pixels of padding.
template<int D,int C,int O,int H,int W,int P>
inline void conv3(const float (&src)[H+2*D][W+2*D][C],
                  float (&dst)[H+2*P][W+2*P][O],
                  const float (&weights)[9*C*O],const float (&bias)[O]) {
#ifdef __ARM_NEON
    static_assert(W%4==0 && O%4==0);
    for(int y=0;y<H;++y) for(int x=0;x<W;x+=4) {
        float32x4_t acc[4][O/4];
        for(int r=0;r<4;++r) for(int o=0;o<O/4;++o)
            acc[r][o]=vld1q_f32(bias+4*o);
        const float* w=weights;
        for(int j=0;j<3;++j) for(int k=0;k<3;++k) {
            auto row=&src[y+j*D][x+k*D];
            for(int i=0;i<C;++i,w+=O) {
                for(int o=0;o<O/4;++o) {
                    auto kernel=vld1q_f32(w+4*o);
                    for(int r=0;r<4;++r)
                        acc[r][o]=vmlaq_n_f32(acc[r][o],kernel,row[r][i]);
                }
            }
        }
        for(int r=0;r<4;++r) for(int o=0;o<O/4;++o)
            vst1q_f32(dst[y+P][x+P+r]+4*o,vmaxq_f32(acc[r][o],vdupq_n_f32(0)));
    }
#else
    for(int y=0;y<H;++y) for(int x=0;x<W;++x) {
        auto &out=dst[y+P][x+P];
        std::memcpy(out,bias,sizeof out);
        const float* w=weights;
        for(int j=0;j<3;++j) for(int k=0;k<3;++k) {
            const auto &pixel=src[y+j*D][x+k*D];
            for(int i=0;i<C;++i,w+=O)
                for(int o=0;o<O;++o) out[o]+=pixel[i]*w[o];
        }
        for(float& value:out) value=std::max(0.f,value);
    }
#endif
}
#endif

// Same operators as ImageActor.forward. The caller owns the YUY2 buffer for this call.
// Weights for Conv2d are exported in kernel-row, kernel-col, input, output order.
using Features=std::array<float,20>;
#ifndef BALL_PLAN_ONLY
inline Features encode(const uint8_t* frame) {
    constexpr int W=80,H=45,C=12;
    struct Scratch {
        float pooled[H][W][3];
        float layer[H+2][W+2][C];
#ifdef BALL_CONTEXT_CNN
        float features[H+4][W+4][C];
        float local[H+6][W+6][8], wide[H+6][W+6][8];
#endif
    };
    static thread_local Scratch s{};
    for(int y=0;y<H;++y) for(int x=0;x<W;++x) {
        int l=0,u=0,v=0;
        for(int j=0;j<8;++j) {
            const auto p=frame+(8*y+j)*1280+x*16;
            for(int k=0;k<16;k+=4) {
                l+=p[k]+p[k+2]; u+=p[k+1]; v+=p[k+3];
            }
        }
        auto &px=s.pooled[y][x];
        px[0]=(l/64.f-126)/110;
        px[1]=(u/32.f-128)/112;
        px[2]=(v/32.f-128)/112;
        for(int c=0;c<C;++c) {
            float z=actor::cnn_0_bias[c];
            for(int j=0;j<3;++j) z+=px[j]*actor::cnn_0_weight[j*C+c];
            s.layer[y+1][x+1][c]=std::max(z,0.f);
        }
    }
    double sums[19]{},mass=0;
#ifdef BALL_CONTEXT_CNN
    conv3<1,C,C,H,W,2>(s.layer,s.features,actor::cnn_2_weight,actor::cnn_2_bias);
    conv3<2,C,8,H,W,3>(s.features,s.local,actor::context_0_weight,actor::context_0_bias);
    conv3<3,8,8,H,W,3>(s.local,s.wide,actor::context_2_weight,actor::context_2_bias);
#endif
    for(int y=0;y<H;++y) for(int x=0;x<W;++x) {
#ifdef BALL_CONTEXT_CNN
        const auto &h=s.features[y+2][x+2];
        float logit=actor::cnn_4_bias[0]+actor::context_4_bias[0];
        for(int i=0;i<8;++i) logit+=s.wide[y+3][x+3][i]*actor::context_4_weight[i];
#else
        float h[C];
        std::memcpy(h,actor::cnn_2_bias,sizeof h);
        const float* weights=actor::cnn_2_weight;
        for(int j=0;j<3;++j) for(int k=0;k<3;++k) {
            const auto &input=s.layer[y+j][x+k];
            for(int i=0;i<C;++i,weights+=C)
                for(int c=0;c<C;++c) h[c]+=input[i]*weights[c];
        }
        for(float &v:h) v=std::max(0.f,v);
        float logit=actor::cnn_4_bias[0];
#endif
        for(int i=0;i<C;++i) logit+=h[i]*actor::cnn_4_weight[i];
        float response=1.f/(1.f+std::exp(-logit));
        double weight=response*response;
        mass+=weight;
        for(int i=0;i<C;++i) sums[i]+=weight*h[i];
        for(int i=0;i<3;++i) sums[C+i]+=weight*s.pooled[y][x][i];
        sums[15]+=weight*(8*x+3.5-320)/128;
        sums[16]+=weight*(8*y+3.5-180)/96;
        double gx=(8*x+3.5-320)/128,gy=(8*y+3.5-180)/96;
        sums[17]+=weight*gx*gx;
        sums[18]+=weight*gy*gy;
    }
    Features input{};
    for(int i=0;i<17;++i) input[i]=sums[i]/(mass+.001);
    input[17]=std::log1p(mass)/4;
    input[18]=sums[17]/(mass+.001);
    input[19]=sums[18]/(mass+.001);
    return input;
}
#endif

#ifndef BALL_VISION_ONLY
inline Detection decode(const Features& features,float pan) {
    Detection d;
    float input[21],first[64],second[48];
    std::copy(features.begin(),features.end(),input);
    input[20]=pan;
    constexpr float axes[]={-1,1,1,1,1,1,-1,-1,1,-1,1,1};
    for(int side=0;side<2;++side) {
        float logits[12];
        dense(input,first,actor::head_0_weight,actor::head_0_bias);
        dense(first,second,actor::head_2_weight,actor::head_2_bias);
        dense(second,logits,actor::head_4_weight,actor::head_4_bias,false);
        for(int i=0;i<12;++i) d.logits[i]+=.5f*logits[i]*(side?axes[i]:1.f);
        input[15]=-input[15];
        input[20]=-input[20];
    }
    // Diagnostics only. No feedback from position or diameter into commands.
    d.x=320+128*d.logits[9];
    d.y=180+96*d.logits[10];
    d.diameter=64+32*d.logits[11];
    return d;
}
#endif
#if !defined(BALL_PLAN_ONLY) && !defined(BALL_VISION_ONLY)
inline Detection infer(const uint8_t* frame,float pan) {
    return decode(encode(frame),pan);
}
inline Detection observe(const uint8_t* pixels,float pan=0) {
    if(!std::isfinite(pan)) return {};
    auto d=infer(pixels,pan);
    return d.valid()?d:Detection{};
}
#endif
}
constexpr float tracking_omega=1.5707963267948966f;
constexpr float tracking_speed=1.5f;
struct Proposal { float yaw,pitch,vx,r,g,b,vy,wz; };
inline Proposal follow(const ball::Detection& d) {
    if(!d.valid()) return {};
    float z[8];
    for(int i=0;i<8;++i) z[i]=std::tanh(d.logits[i]);
    const float scale=tracking_speed/std::max(1.f,std::hypot(z[2],z[6]));
    return {tracking_omega*z[0],tracking_omega*z[1],scale*z[2],
            (z[3]+1)*.5f,(z[4]+1)*.5f,(z[5]+1)*.5f,scale*z[6],tracking_omega*z[7]};
}
