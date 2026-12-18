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
    // Plain rclcpp publishers. On the same host LWRCL/Zenoh writes each frame
    // into shared memory; ROS 2 tools receive ordinary sensor_msgs/Image.
    using Image=sensor_msgs::msg::Image;
    auto raw=node.create_publisher<Image>("camera/image_raw",rclcpp::QoS(1));
    auto gpu=node.create_publisher<Image>("camera/gal_gray",rclcpp::QoS(1));
    auto color=node.create_publisher<Image>("camera/gal_yuy2",rclcpp::QoS(1));
    Image yuy2{};
    yuy2.width=640; yuy2.height=360; yuy2.step=1280; yuy2.encoding="yuv422_yuy2";
    yuy2.data.resize(640*360*2);
    Image gray{};
    gray.width=gray.step=640; gray.height=360; gray.encoding="mono8";
    gray.data.resize(gray_size);
    foxglove_msgs::msg::CompressedVideo msg{};
    msg.frame_id=ns.substr(1)+"/camera_optical_link";
    msg.format="h264";
    Image image{};
    image.width=width; image.height=height; image.step=width; image.encoding="nv12";
    image.data.resize(nv12);
    std::unique_ptr<LiveSource> source;
    auto refresh=std::chrono::steady_clock::now();
    char demand=0;
    while(running(0)) {
        auto tick=std::chrono::steady_clock::now();
        if(tick>=refresh) {
            bool video=pub->get_subscription_count()>0;
            bool pixels=raw->get_subscription_count()>0;
            demand=(video?Video:0)|(pixels?Raw:0)|(gpu->get_subscription_count()>0?Gray:0)|
                   (color->get_subscription_count()>0?Color:0);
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

        static_assert(sizeof frame.yuy2==640*360*2);
        bool pixels=false;
        if(frame.color) {
            yuy2.header.stamp=msg.timestamp;
            yuy2.header.frame_id=msg.frame_id;
            memcpy(yuy2.data.data(),frame.yuy2,sizeof frame.yuy2);
            color->publish(yuy2);
        }
        if(frame.gray) {
            gray.header.stamp=msg.timestamp;
            gray.header.frame_id=msg.frame_id;
            memcpy(gray.data.data(),frame.scaled,gray_size);
            gpu->publish(gray);
        }
        if(frame.raw) {
            image.header.stamp=msg.timestamp;
            image.header.frame_id=msg.frame_id;
            // Copy out of camera memory before handing the buffer back.
            memcpy(image.data.data(),frame.pixels,nv12);
            pixels=true;
        }
        if(frame.size) {
            msg.data=frame.packet;
            msg.size=frame.size;
            pub->publish(msg);
            msg.data=nullptr;
        }
        if(send(source->sync,&demand,1,MSG_NOSIGNAL)!=1) source.reset();
        if(pixels) raw->publish(image);
    }
}
}
