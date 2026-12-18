#pragma once
#include <cstdint>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>
namespace s1::camera {
constexpr unsigned width=1280,height=720,fps=30;
constexpr unsigned plane=width*height, nv12=plane*3/2;
constexpr unsigned capacity=2*1024*1024;
constexpr unsigned gray_size=640*360;
enum Demand : unsigned char { Video=1, Raw=2, Gray=4, Color=8 };
struct Frame {
    uint64_t stamp;
    uint32_t size;
    bool raw,gray,color;
    uint8_t packet[capacity];
    alignas(64) uint8_t pixels[nv12];
    alignas(64) uint8_t scaled[gray_size];
    alignas(64) uint8_t yuy2[gray_size*2];
};
struct Mapping {
    Frame* frame=nullptr;
    bool map(int fd,int protection) {
        void* p=mmap(nullptr,sizeof(Frame),protection,MAP_SHARED,fd,0);
        close(fd);
        if(p==MAP_FAILED) return false;
        frame=static_cast<Frame*>(p);
        return true;
    }
    ~Mapping(){ if(frame) munmap(frame,sizeof(Frame)); }
};
}
