#include <vector>
#include <chrono>
#include <cmath>
#include "scale.hpp"
#include <cstdio>
int main() try {
    using namespace s1::gal;
    setbuf(stdout,nullptr);
    std::printf("UID=%d\n",getuid());
    CameraScale scaler;
    auto& d=scaler.context();
    std::printf("Vivante GC%x rev=%x 2D=1 3D=%d\n",d.model,d.revision,d.call("gcoHAL_IsFeatureAvailable",d.hal,1));
    Surface src(d),dst(d);
    src.allocate(1280,720,212);
    dst.allocate(640,360,212);
    std::printf("strides %d %d\n",src.stride,dst.stride);
    if(src.stride!=5120 || dst.stride!=2560) return 3;
    auto in=static_cast<uint32_t*>(src.planes[0]);
    auto out=static_cast<uint32_t*>(dst.planes[0]);
    for(unsigned i=0;i<5;i++){
        auto color=0xff102030u+i*0x102030u;
        for(int y=0;y<720;y++)
            for(int x=0;x<1280;x++) in[y*1280+x]=x<640?color:0xffaa7733;
        src.scale(dst);
        std::printf("left=%08x right=%08x\n",out[640*180+100],out[640*180+500]);
        if(out[640*180+100]!=color || out[640*180+500]!=0xffaa7733) return 4;
    }
    std::vector<uint8_t> input(1280*720*3/2);
    auto start=std::chrono::steady_clock::now();
    for(int i=0;i<30;i++){
        for(int y=0;y<720;y++) {
            memset(input.data()+1280*y,40+i,640);
            memset(input.data()+1280*y+640,200-i,640);
        }
        auto uv=input.data()+1280*720;
        for(int j=0;j<1280*360;j+=2) { uv[j]=110; uv[j+1]=146; }
        memcpy(scaler.luma(),input.data(),1280*720);
        memcpy(scaler.chroma(),uv,1280*360);
        const auto* output=scaler.submit();
        int left=output[1280*180+200],right=output[1280*180+1000];
        int u=output[1280*180+201],v=output[1280*180+203];
        if(!i || i==29) std::printf("Y=%d,%d U=%d V=%d\n",left,right,u,v);
        if(abs(left-40-i)>3 || abs(right-200+i)>3 || abs(u-110)>3 || abs(v-146)>3) return 5;
    }
    std::printf("30 frames in %ld ms\n",long(std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now()-start).count()));
    return 0;
} catch(const std::exception& e) {
    std::printf("GAL: %s\n",e.what());
    return 1;
}
