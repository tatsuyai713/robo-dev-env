#pragma once
#include <thread>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <sstream>
#include <stdexcept>
#include <vector>

namespace capture {
// fx, fy, cx, cy, k1, k2, p1, p2, k3 in the delivered frame's coordinates.
struct Calibration {
    unsigned width=0;
    double p[9]{};
    bool valid() const {
        if(width!=640 && width!=1280) return false;
        for(double x:p) if(!std::isfinite(x)) return false;
        for(int i=4;i<9;i++) if(std::abs(p[i])>100) return false;
        return p[0]>1 && p[1]>1 && p[0]<1e5 && p[1]<1e5 &&
               p[2]>0 && p[2]<width && p[3]>0 && p[3]<width*9/16;
    }
    bool parse(const std::string& text) {
        std::istringstream in(text);
        if(!(in>>width)) return false;
        for(double& x:p) if(!(in>>x)) return false;
        std::string extra;
        return !(in>>extra) && valid();
    }
};

// One inverse mapping per sample, no tile or polynomial approximation.
// A padded source provides video black outside the image. Pack the index
// and 2 x 5 fractional bits, matching OpenCV INTER_LINEAR's 32 phases.
class Remap {
    int w,h,channels,stride;
    std::vector<uint32_t> map;
    std::vector<uint8_t> padded;
public:
    Remap(const Calibration& c,int sx,int sy,int components):
        w(c.width/sx),h(c.width*9/16/sy),channels(components),stride((w+2)*channels),
        map(w*h),padded(stride*(h+2),components==1?16:128) {
        const auto& a=c.p;
        for(int j=0;j<h;++j) for(int i=0;i<w;++i) {
            // Chroma samples are centered on each 2x2 (NV12) or 2x1 (YUY2) cell.
            double x=((i+.5)*sx-.5-a[2])/a[0], y=((j+.5)*sy-.5-a[3])/a[1];
            double r=x*x+y*y, k=1+r*(a[4]+r*(a[5]+r*a[8]));
            double u=(a[0]*(x*k+2*a[6]*x*y+a[7]*(r+2*x*x))+a[2]+.5)/sx-.5;
            double v=(a[1]*(y*k+a[6]*(r+2*y*y)+2*a[7]*x*y)+a[3]+.5)/sy-.5;
            if(!(u>-1 && u<w && v>-1 && v<h)) continue;
            int X=int(std::floor(u*32+.5))+32,Y=int(std::floor(v*32+.5))+32;
            if(X>=(w+1)*32 || Y>=(h+1)*32) continue;
            unsigned index=(Y>>5)*stride+(X>>5)*channels;
            map[j*w+i]=(index<<10)|((Y&31)<<5)|(X&31);
        }
    }
    template<int step,int n> void apply(uint8_t* pixels) { apply<step,n>(pixels,pixels); }
    template<int step,int n> void apply(const uint8_t* source,uint8_t* pixels) {
        for(int row=0;row<h;row++) {
            auto src=source+row*w*step;
            auto dst=padded.data()+(row+1)*stride+n;
            if constexpr(step==n) std::memcpy(dst,src,w*n);
            else for(int i=0;i<w;i++) for(int c=0;c<n;c++) dst[i*n+c]=src[i*step+c*2];
        }
        for(size_t i=0;i<map.size();++i) {
            uint32_t m=map[i];
            const auto* p=padded.data()+(m>>10);
            int x=m&31,y=(m>>5)&31;
            for(int c=0;c<n;c++) {
                int top=p[c]*(32-x)+p[c+n]*x;
                int bottom=p[c+stride]*(32-x)+p[c+stride+n]*x;
                pixels[i*step+c*(step==n?1:2)]=uint8_t((top*(32-y)+bottom*y+512)>>10);
            }
        }
    }
};

struct Rectifier {
    Remap y,uv;
    explicit Rectifier(const Calibration& c):y(c,1,1,1),uv(c,2,c.width==640?1:2,2) {}
    void nv12(uint8_t* luma,uint8_t* chroma) { nv12(luma,chroma,luma,chroma); }
    // Keep the source image, for consumers of the uncorrected pixels.
    void nv12(const uint8_t* luma,const uint8_t* chroma,uint8_t* to_luma,uint8_t* to_chroma) {
        std::thread color([&]{ uv.apply<2,2>(chroma,to_chroma); });
        y.apply<1,1>(luma,to_luma);
        color.join();
    }
    void yuy2(uint8_t* packed) {
        std::thread color([&]{ uv.apply<4,2>(packed+1); });
        y.apply<2,1>(packed);
        color.join();
    }
};
}
