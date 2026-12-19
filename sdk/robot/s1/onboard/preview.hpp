#pragma once
#include "camera_frame.hpp"
#include <sensor_msgs/msg/image.hpp>
#include "compressed_video.hpp"
#include <poll.h>
#include <chrono>
#include <cstring>
#include <iostream>
// camera/image_yuy2 on this process's Zenoh rclcpp. The robot's s1-zenoh build defines S1_NATIVE_CAMERA,
// which implies it. The SIM (ros2/s1_ros2, real rclcpp) defines S1_ZENOH_CAMERA alone: no Native groups.
#if defined(S1_NATIVE_CAMERA) && !defined(S1_ZENOH_CAMERA)
#define S1_ZENOH_CAMERA 1
#endif
#ifdef S1_ZENOH_CAMERA
#include <fixedsized_msgs/msg/fixed_image360p_yuy2.hpp>
#endif
#ifdef S1_NATIVE_CAMERA
#include <dirent.h>
#include <fcntl.h>
#include <unistd.h>
#include <algorithm>
#include <map>
#include <set>
#include <sys/stat.h>
#endif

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

#ifdef S1_ZENOH_CAMERA
// Native apps of an IPC group (io.yaml runtime.ipc_group) meet in /tmp/s1-native-GROUP-DOMAIN.
// Lend them the colour frame there directly: one copy out of camera memory, no relay, no Zenoh.
// Each group is an rclcpp context of its own: its domain id DOMAIN and the enclave
// /tmp/s1-native-GROUP name that Native IPC graph (see the LWRCL rclcpp documentation).
class NativeCamera {
    using Image=fixedsized_msgs::msg::FixedImage360pYuy2;
#ifdef S1_NATIVE_CAMERA
    // An open descriptor of the directory joined. It keeps that inode allocated after an
    // rmdir, so a group recreated under the same name always has another (st_dev, st_ino),
    // also on a filesystem that reuses inode numbers. (st_ctime cannot tell: it changes
    // whenever an endpoint socket is created in or removed from the directory.)
    struct Pin {
        int fd=-1;
        Pin()=default;
        explicit Pin(int f):fd(f) {}
        Pin(Pin&& o) noexcept:fd(o.fd) { o.fd=-1; }
        Pin& operator=(Pin&& o) noexcept { if(this!=&o) { if(fd>=0) close(fd); fd=o.fd; o.fd=-1; } return *this; }
        ~Pin() { if(fd>=0) close(fd); }
    };
    struct Group {
        Pin pin;
        dev_t device=0;
        ino_t inode=0;  // the directory joined: a group recreated under the same name is a new one
        std::shared_ptr<rclcpp::Context> context;
        std::shared_ptr<rclcpp::Node> node;
        rclcpp::Publisher<Image>::SharedPtr writer;
        size_t subscribers=0;  // counted by scan() every 500 ms, not per frame
        // After a failed publish the writer rests, 1 s doubling up to 8 s, then tries again.
        std::chrono::steady_clock::time_point retry{};
        std::chrono::seconds backoff{0};
        std::chrono::steady_clock::time_point report{};
        void log(const std::string& name,const char* what,const char* error) {
            const auto now=std::chrono::steady_clock::now();
            if(now<report) return;
            std::cerr<<"s1_camera: Native group "<<name<<": "<<what<<": "<<error<<std::endl;
            report=now+std::chrono::seconds(5);
        }
    };
    std::map<std::string,Group> groups_;
    std::string topic_;
#endif
    // The same frame for this process's Zenoh rclcpp: an app declares camera_yuy2 in io.yaml and
    // subscribes to camera/image_yuy2 with the same type on every backend. Lent from Zenoh SHM.
    rclcpp::Publisher<Image>::SharedPtr zenoh_;
    std::chrono::steady_clock::time_point zenoh_report_{};
public:
    NativeCamera(rclcpp::Node& node,[[maybe_unused]] const std::string& ns):
#ifdef S1_NATIVE_CAMERA
        topic_(ns+"/camera/image_yuy2"),
#endif
        zenoh_(node.create_publisher<Image>("camera/image_yuy2",rclcpp::QoS(1))) {}
    // Join the groups that appeared since the last call and count the subscribers of the
    // joined ones. LWRCL rejects a directory that is not private to this user, and such a
    // directory is not tried again. A group whose directory is gone is dropped; one removed
    // and created again (another inode, see Pin) is rejoined.
    void scan() {
#ifdef S1_NATIVE_CAMERA
        DIR* tmp=opendir("/tmp");
        if(!tmp) return;
        std::set<std::string> present;
        while(auto entry=readdir(tmp)) {
            const std::string name=entry->d_name;
            struct stat info{};
            if(name.rfind("s1-native-",0) || lstat(("/tmp/"+name).c_str(),&info) || !S_ISDIR(info.st_mode)) continue;
            present.insert(name);
            auto found=groups_.find(name);
            if(found!=groups_.end()) {
                if(found->second.device==info.st_dev && found->second.inode==info.st_ino) {
                    count(name,found->second);
                    continue;
                }
                std::cerr<<"s1_camera: Native group "<<name<<" was recreated; rejoining"<<std::endl;
                // Leave the old context first: its endpoints have the same names in the new directory.
                groups_.erase(found);
            }
            Group group;
            group.pin=Pin(open(("/tmp/"+name).c_str(),O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC));
            struct stat pinned{};
            if(group.pin.fd<0 || fstat(group.pin.fd,&pinned)) continue;  // gone again: next scan
            // Should the name be replaced between open and the context below, the next scan
            // sees another inode than the pinned one and rejoins.
            group.device=pinned.st_dev;
            group.inode=pinned.st_ino;
            try {
                // "s1-native-GROUP-DOMAIN": the enclave /tmp/s1-native-GROUP on domain DOMAIN.
                const auto dash=name.rfind('-');
                if(dash==std::string::npos || dash+1==name.size() ||
                   name.find_first_not_of("0123456789",dash+1)!=std::string::npos)
                    throw std::invalid_argument("not a group directory");
                rclcpp::InitOptions options;
                options.set_domain_id(std::stoul(name.substr(dash+1)));
                const std::string enclave="/tmp/"+name.substr(0,dash);
                const char* args[]={"s1_camera","--ros-args","--enclave",enclave.c_str()};
                group.context=std::make_shared<rclcpp::Context>();
                group.context->init(4,args,options);
                group.node=std::make_shared<rclcpp::Node>("s1_camera_ipc",rclcpp::NodeOptions().context(group.context));
                group.writer=group.node->create_publisher<Image>(topic_,rclcpp::QoS(1));
                if(!group.writer->can_loan_messages()) group.writer.reset();
            } catch(const std::exception& error) {
                std::cerr<<"s1_camera: Native group "<<name<<": "<<error.what()<<std::endl;
                group.writer.reset();
                group.node.reset();
            }
            count(name,group);
            groups_.emplace(name,std::move(group));
        }
        closedir(tmp);
        for(auto it=groups_.begin();it!=groups_.end();)
            it=present.count(it->first)?std::next(it):groups_.erase(it);
#endif
    }
#ifdef S1_NATIVE_CAMERA
    // The subscriber count reads the group directory (opendir, a connect probe per peer) and
    // throws when it is gone: once per scan here, never per frame and never out of preview().
    static void count(const std::string& name,Group& group) {
        group.subscribers=0;
        if(!group.writer) return;
        try {
            group.subscribers=group.writer->get_subscription_count();
        } catch(const std::exception& error) {
            group.log(name,"subscriber count",error.what());
        }
    }
#endif
    bool wanted() const {
        try {
            if(zenoh_->get_subscription_count()>0) return true;
        } catch(const std::exception&) {}
#ifdef S1_NATIVE_CAMERA
        for(const auto& group:groups_)
            if(group.second.writer && group.second.subscribers>0) return true;
#endif
        return false;
    }
    static bool fill(Image& image,const s1::camera::Frame& frame,const std::string& frame_id) {
        constexpr char encoding[]="yuv422_yuy2";
        if(frame_id.size()>image.header.frame_id.data.size()) return false;
        image.header.stamp.sec=frame.stamp/1000000000;
        image.header.stamp.nanosec=frame.stamp%1000000000;
        image.header.frame_id.size=frame_id.size();
        std::copy(frame_id.begin(),frame_id.end(),image.header.frame_id.data.begin());
        image.width=640; image.height=360; image.step=1280;
        image.is_bigendian=false;
        image.encoding.size=sizeof encoding-1;
        std::copy(encoding,encoding+sizeof encoding-1,image.encoding.data.begin());
        static_assert(sizeof frame.yuy2==sizeof image.data);
        memcpy(image.data.data(),frame.yuy2,sizeof frame.yuy2);
        return true;
    }
    void publish(const s1::camera::Frame& frame,const std::string& frame_id) {
        // As the Native groups below, the one Zenoh publisher is kept: this frame is dropped
        // (a full SHM pool, say) and the next one tries again. Reported once a second.
        try {
            if(zenoh_->get_subscription_count()>0) {
                auto loan=zenoh_->borrow_loaned_message();
                if(fill(loan.get(),frame,frame_id)) zenoh_->publish(std::move(loan));
            }
        } catch(const std::exception& error) {
            const auto now=std::chrono::steady_clock::now();
            if(now>=zenoh_report_) {
                std::cerr<<"s1_camera: Zenoh publish: "<<error.what()<<std::endl;
                zenoh_report_=now+std::chrono::seconds(1);
            }
        }
#ifdef S1_NATIVE_CAMERA
        const auto now=std::chrono::steady_clock::now();
        for(auto& entry:groups_) {
            auto& group=entry.second;
            if(!group.writer || group.subscribers==0 || now<group.retry) continue;
            try {
                auto loan=group.writer->borrow_loaned_message();
                if(!fill(loan.get(),frame,frame_id)) continue;
                group.writer->publish(std::move(loan));
                group.backoff=std::chrono::seconds(0);
            } catch(const std::exception& error) {
                // Not for good: the writer rests and tries again (a transient failure must not
                // end the camera for this group); a group recreated is rejoined by scan().
                group.backoff=std::min(std::max(group.backoff*2,std::chrono::seconds(1)),std::chrono::seconds(8));
                group.retry=now+group.backoff;
                group.log(entry.first,"publish",error.what());
            }
        }
#endif
    }
};
#else
struct NativeCamera {
    NativeCamera(rclcpp::Node&,const std::string&) {}
    void scan() {}
    bool wanted() const { return false; }
    void publish(const s1::camera::Frame&,const std::string&) {}
};
#endif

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
    NativeCamera native(node,ns);
    auto refresh=std::chrono::steady_clock::now();
    char demand=0;
    while(running(0)) {
        auto tick=std::chrono::steady_clock::now();
        if(tick>=refresh) {
            bool video=pub->get_subscription_count()>0;
            bool pixels=raw->get_subscription_count()>0;
            native.scan();
            demand=(video?Video:0)|(pixels?Raw:0)|(gpu->get_subscription_count()>0?Gray:0)|
                   (color->get_subscription_count()>0 || native.wanted()?Color:0);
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
        if(frame.color) native.publish(frame,msg.frame_id);
        if(frame.color && color->get_subscription_count()>0) {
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
