// VISION 単体と VISION + PLAN 共通。生成した重みを APP に組み込む。
// CPU の種類や ROS 名前空間で処理を分けない。入力は 640×360 YUY2。
#include "weights.hpp"
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace {
constexpr int W = 80, H = 45, N = W*H;

// 大きな作業領域はスタックに置かない。各ノードの単一スレッドで順に画像を処理する。
float image[3*N], hidden[12*N], features[12*N], first[8*N], second[8*N], attention[N];

template<int K, int D, int In, int Out>
void conv(const float* src, const float* weight, const float* bias, float* dst) {
    for (int o=0; o<Out; ++o) {
        float* row = dst + o*N;
        std::fill_n(row, N, bias[o]);
        // PyTorch の [出力,入力,行,列] 順。画像外のゼロとの積を省く。
        for (int i=0; i<In; ++i) for (int y=0; y<K; ++y) for (int x=0; x<K; ++x) {
            int dy=(y-K/2)*D, dx=(x-K/2)*D;
            float w = *weight++;
            for (int j=std::max(0,-dy); j<std::min(H,H-dy); ++j)
                for (int k=std::max(0,-dx); k<std::min(W,W-dx); ++k)
                    row[j*W+k] += w*src[i*N+(j+dy)*W+k+dx];
        }
        if (Out != 1) for (int p=0; p<N; ++p) row[p] = std::max(0.f,row[p]);
    }
}

template<int In, int Out>
void linear(const float* x, const float* weight, const float* bias, float* out, bool silu=false) {
    for (int i=0; i<Out; ++i) {
        float a = bias[i];
        for (int j=0; j<In; ++j) a += x[j] * *weight++;
        out[i] = silu ? a/(1+std::exp(-a)) : a;
    }
}

float score(float* f) {
    float h[32], value;
    linear<20,32>(f, presence_0_weight, presence_0_bias, h);
    for (float& x : h) x = std::max(x, 0.f);
    linear<32,1>(h, presence_2_weight, presence_2_bias, &value);
    return value;
}

void detect(const uint8_t* frame, float tilt, float* out) {
    for (int p=0; p<N; ++p) {
        int y=0, u=0, v=0;
        for (int j=0; j<8; ++j) for (int k=0; k<16; k+=4) {
            const auto* pair = frame + (p/W*8+j)*1280 + p%W*16 + k;
            y+=pair[0]+pair[2]; u+=pair[1]; v+=pair[3];
        }
        image[p]=(y/32.f-252)/220; image[N+p]=(u/32.f-128)/112; image[2*N+p]=(v/32.f-128)/112;
    }
    conv<1,1,3,12>(image, cnn_0_weight, cnn_0_bias, hidden);
    conv<3,1,12,12>(hidden, cnn_2_weight, cnn_2_bias, features);
    conv<3,2,12,8>(features, context_0_weight, context_0_bias, first);
    conv<3,3,8,8>(first, context_2_weight, context_2_bias, second);
    conv<1,1,12,1>(features, cnn_4_weight, cnn_4_bias, attention);
    conv<1,1,8,1>(second, context_4_weight, context_4_bias, first);
    for (int i=0;i<N;++i) {
        float s=1/(1+std::exp(-attention[i]-first[i]));
        attention[i]=s*s;
    }
#ifdef FUSED_POLICY
    // fused.py の detect と同じ、5×5 の平均が最大の地点に注目する。
    int peak=0;
    float best=-1;
    for (int p=0;p<N;++p) {
        float energy=0;
        for (int y=std::max(0,p/W-2);y<=std::min(H-1,p/W+2);++y)
            for (int x=std::max(0,p%W-2);x<=std::min(W-1,p%W+2);++x)
                energy+=attention[y*W+x];
        if (energy>best) { peak=p; best=energy; }
    }
    float diameter = floor_diameter(8*(peak%W)+3.5f,8*(peak/W)+3.5f,tilt,0.f);
    float radius=std::clamp(diameter,20.f,112.f)*.66f+11;
    for (int p=0;p<N;++p) {
        int dx=8*(p%W-peak%W), dy=8*(p/W-peak/W);
        if (dx*dx+dy*dy>=radius*radius) attention[p]=0;
    }
#else
    (void)tilt;
#endif
    // 重心と分散を計算する際の丸め誤差を抑えるため、和だけ倍精度で求める。
    double sum=0, sums[20]{};
    for (int p=0;p<N;++p) {
        double w=attention[p];
        sum+=w;
        for(int i=0;i<12;++i) sums[i]+=w*features[i*N+p];
        for(int i=0;i<3;++i) sums[12+i]+=w*image[i*N+p];
        double x=gx[p%W], y=gy[p/W];
        sums[15]+=w*x; sums[16]+=w*y; sums[18]+=w*x*x; sums[19]+=w*y*y;
    }
    float f[20];
    for(int i=0;i<20;++i) f[i]=sums[i]/(sum+.001);
    f[17]=std::log1p(sum)/4;
    out[1]=320+128*f[15]; out[2]=180+96*f[16];
    out[3]=std::max({16*std::sqrt(float(sum)/3.14159265f),
                     512*std::sqrt(std::max(0.f,f[18]-f[15]*f[15])),
                     384*std::sqrt(std::max(0.f,f[19]-f[16]*f[16]))});
    float l=1.164f*(110*f[12]+110), u=112*f[13], v=112*f[14];
    out[4]=std::clamp(l+1.596f*v,0.f,255.f)/255;
    out[5]=std::clamp(l-.392f*u-.813f*v,0.f,255.f)/255;
    out[6]=std::clamp(l+2.017f*u,0.f,255.f)/255;
    float normal=score(f);
    f[15]=-f[15];
    out[0]=(normal+score(f))*.5f;
}
} // namespace

#ifndef FUSED_POLICY
void recognize(const uint8_t* image, float* out) {
    detect(image,0,out);
}
#else
void action(const uint8_t* image, float pan, float tilt, float* out) {
    float d[7];
    detect(image,tilt,d);
    float diameter=floor_diameter(d[1],d[2],tilt,0.f);
    float ratio=d[3]/std::max(diameter,1.f);
    std::fill_n(out,7,0.f);
    if (!(d[0]>0 && on_floor(d[1],d[2],d[3],tilt) && ratio>.47f && ratio<1.60f)) return;
    float size=.83f*diameter+.17f*d[3];
    float x[]={1,(d[1]-320)/320,(d[2]-180)/180,std::log(std::max(size,1.f)/stop_px),d[4],d[5],d[6],pan,tilt};
    // 左右反転した入力でも計算し、旋回とジンバルの左右角速度の符号を戻して平均する。
    for (int sign : {1,-1}) {
        float a[96], b[48], raw[7];
        linear<9,96>(x,head_0_weight,head_0_bias,a,true);
        linear<96,48>(a,head_2_weight,head_2_bias,b,true);
        linear<48,7>(b,head_4_weight,head_4_bias,raw);
        for (int i=0;i<7;++i) out[i]+=.5f*raw[i]*((i==1||i==2)?sign:1);
        x[1]=-x[1]; x[7]=-x[7];
    }
    for (int i=0;i<4;++i) out[i]=std::tanh(out[i])*(i?omega:speed);
    for (int i=4;i<7;++i) out[i]=std::clamp(out[i],0.f,1.f);
}
#endif
