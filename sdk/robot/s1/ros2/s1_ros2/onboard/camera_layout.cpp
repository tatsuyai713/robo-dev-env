// Prints the layout of s1::camera::Frame (camera_frame.hpp) as JSON. sim_camera.py plays the robot's
// camera HAL and writes the frames that s1_camera reads, so it takes every offset from here.
#include "camera_frame.hpp"
#include <cstddef>
#include <cstdio>
int main() {
    using namespace s1::camera;
    std::printf("{\"size\":%zu,\"stamp\":%zu,\"packet_size\":%zu,\"raw\":%zu,\"gray\":%zu,\"color\":%zu,"
                "\"packet\":%zu,\"pixels\":%zu,\"scaled\":%zu,\"yuy2\":%zu,"
                "\"width\":%u,\"height\":%u,\"fps\":%u,\"capacity\":%u,\"nv12\":%u,\"gray_size\":%u,\"yuy2_size\":%zu,"
                "\"Video\":%d,\"Raw\":%d,\"Gray\":%d,\"Color\":%d}\n",
                sizeof(Frame),offsetof(Frame,stamp),offsetof(Frame,size),offsetof(Frame,raw),offsetof(Frame,gray),
                offsetof(Frame,color),offsetof(Frame,packet),offsetof(Frame,pixels),offsetof(Frame,scaled),
                offsetof(Frame,yuy2),width,height,fps,capacity,nv12,gray_size,sizeof(Frame::yuy2),
                Video,Raw,Gray,Color);
    static_assert(sizeof(Frame::stamp)==8 && sizeof(Frame::size)==4 && sizeof(bool)==1);
}
