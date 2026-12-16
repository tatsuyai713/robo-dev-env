#pragma once
#include "camera_frame.hpp"
#include <sensor_msgs/msg/image.hpp>
#include "compressed_video.hpp"
#include <poll.h>
#include <cstring>
#include <iostream>

namespace onboard {
struct LiveSource {
    int sync=-1;
    s1::camera::Mapping storage;
    ~LiveSource(){ if(sync>=0) close(sync); }
    bool attach(int socket) {
        char bytes[256]{};
        iovec data{bytes,sizeof bytes};
        int handles[2];
        alignas(cmsghdr) char control[CMSG_SPACE(sizeof handles)]{};
        msghdr msg{};
        msg.msg_iov=&data; msg.msg_iovlen=1;
        msg.msg_control=control; msg.msg_controllen=sizeof control;
        auto n=recvmsg(socket,&msg,0);
        auto c=CMSG_FIRSTHDR(&msg);
        if(n!=1 || !c || c->cmsg_level!=SOL_SOCKET || c->cmsg_type!=SCM_RIGHTS ||
           c->cmsg_len!=CMSG_LEN(sizeof handles)) {
            std::cerr<<"Camera HAL: "<<std::string(bytes,n>0?n:0)<<std::endl;
            return false;
        }
        memcpy(handles,CMSG_DATA(c),sizeof handles);
        sync=handles[0];
        return storage.map(handles[1],PROT_READ);
    }
};

inline void preview(rclcpp::Node& node,const std::string& ns,bool (*running)(int)) {
    using namespace s1::camera;
    const char* env=std::getenv("S1_PREVIEW_FD");
    if(!env || std::atoi(env)<3) throw std::runtime_error("missing camera control socket");
    const int fd=std::atoi(env);
    auto pub=node.create_publisher<foxglove_msgs::msg::CompressedVideo>("camera/image_color",10);
    auto raw=node.create_publisher<sensor_msgs::msg::Image>("camera/image_raw",1);
    foxglove_msgs::msg::CompressedVideo msg{};
    msg.frame_id=ns.substr(1)+"/camera_optical_link";
    msg.format="h264";
    sensor_msgs::msg::Image image{};
    image.width=width; image.height=height; image.step=width; image.encoding="nv12";
    std::unique_ptr<LiveSource> source;
    auto refresh=std::chrono::steady_clock::now();
    char demand=0;
    while(running(0)) {
        auto tick=std::chrono::steady_clock::now();
        if(tick>=refresh) {
            bool video=pub->get_subscription_count()>0;
            bool pixels=raw->get_subscription_count()>0;
            demand=pixels?(video?'B':'R'):(video?'V':0);
            if(demand) send(fd,"V",1,MSG_DONTWAIT|MSG_NOSIGNAL);
            else source.reset();
            refresh=tick+std::chrono::milliseconds(500);
        }
        pollfd p[]={{fd,POLLIN,0},{source?source->sync:-1,POLLIN,0}};
        if(poll(p,2,100)<=0) continue;
        if(p[0].revents&POLLIN) {
            source=std::make_unique<LiveSource>();
            if(!source->attach(fd) || !demand || send(source->sync,&demand,1,MSG_NOSIGNAL)!=1)
                source.reset();
            continue;
        }
        if(!source || !p[1].revents) continue;
        char ready;
        if(recv(source->sync,&ready,1,0)!=1 || ready!='F') { source.reset(); continue; }
        const auto& frame=*source->storage.frame;
        msg.timestamp.sec=frame.stamp/1000000000;
        msg.timestamp.nanosec=frame.stamp%1000000000;
        if(frame.size>capacity) { source.reset(); continue; }
        if(frame.size) msg.data.assign(frame.packet,frame.packet+frame.size);
        bool encoded=frame.size!=0, pixels=frame.raw;
        if(pixels) {
            image.header.stamp=msg.timestamp;
            image.header.frame_id=msg.frame_id;
            image.data.assign(frame.pixels,frame.pixels+nv12);
        }
        // Return ownership before publishing so H1 can process the next frame.
        if(send(source->sync,&demand,1,MSG_NOSIGNAL)!=1) source.reset();
        if(encoded) pub->publish(msg);
        if(pixels) raw->publish(image);
    }
}
}
