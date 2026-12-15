// Deterministic, sensor-free parity fixture. Only writes test images to stdout.
#include "rectify.hpp"
#include <cstdio>
int main() {
    for(unsigned w:{640,1280}) {
        capture::Calibration c{w,{.75*w,.74*w,w*.5,w*.28125,-.29,.09,.001,-.002,-.03}};
        std::vector<uint8_t> data(w==640?640*360*2:1280*720*3/2);
        for(unsigned i=0;i<data.size();++i) data[i]=(i*29u+(i>>5))%256;
        capture::Rectifier warp(c);
        if(w==640) warp.yuy2(data.data());
        else warp.nv12(data.data(),data.data()+1280*720);
        if(std::fwrite(data.data(),1,data.size(),stdout)!=data.size()) return 1;
    }
}
