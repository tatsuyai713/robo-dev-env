#pragma once
#include "follow.hpp"
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>

namespace duo {
inline int64_t now_ns() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}
template<class Stamp> int64_t time_ns(const Stamp& t) {
    return t.nanosec<1000000000 ? int64_t(t.sec)*1000000000+t.nanosec : 0;
}
struct Sample {
    int64_t stamp_ns{};
    ball::Features data{};
};

// The vision app sends its 20 features to the planner on the ordinary topic
// local/pair_features: sensor_msgs/Image, 32FC1 1x20, the model ID in frame_id.
// Zenoh apps on the same robot exchange it through shared memory, and the
// planner accepts only such samples. Native apps reach each other through their
// relays (vision: native_to_zenoh, plan: zenoh_to_native), which check the schema.
class Channel {
    using Image=sensor_msgs::msg::Image;
    const std::string model_=std::to_string(PAIR_MODEL);
#ifdef BALL_VISION_ONLY
    rclcpp::Publisher<Image>::SharedPtr pub_;
    Image out_;
#else
    rclcpp::Subscription<Image>::SharedPtr sub_;
    std::mutex mutex_;
    std::shared_ptr<const Image> latest_;
#endif
    unsigned count=0;
    int64_t last=0;
    static constexpr const char* transport() {
#ifdef PAIR_NATIVE
        return "Native-relay";
#else
        return "Zenoh-SHM";
#endif
    }
public:
    explicit Channel(rclcpp::Node& node) {
        const auto topic=std::string(node.get_namespace())+"/local/pair_features";
#ifdef BALL_VISION_ONLY
        pub_=node.create_publisher<Image>(topic,rclcpp::QoS(1));
        out_.header.frame_id=model_;
        out_.height=1; out_.width=20; out_.step=80; out_.encoding="32FC1";
        out_.data.resize(80);
#else
        sub_=node.create_subscription<Image>(topic,rclcpp::QoS(1),
            [this](std::shared_ptr<const Image> msg,const rclcpp::MessageInfo& info) {
#ifndef PAIR_NATIVE
                if(info.delivery_path!=lwrcl::DeliveryPath::SharedMemory) return;
#else
                (void)info;
#endif
                if(msg->header.frame_id!=model_ || msg->encoding!="32FC1" || msg->height!=1 ||
                   msg->width!=20 || msg->step!=80 || msg->is_bigendian || msg->data.size()!=80) return;
                std::lock_guard<std::mutex> lock(mutex_);
                latest_=std::move(msg);
            });
#endif
    }
#ifndef BALL_VISION_ONLY
    // Latest fresh features, or an empty sample (stamp_ns 0).
    Sample read() {
        std::shared_ptr<const Image> m;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            m=latest_;
        }
        if(!m) return {};
        Sample f;
        f.stamp_ns=time_ns(m->header.stamp);
        if(!f.stamp_ns || f.stamp_ns<last) return {};
        auto age=now_ns()-f.stamp_ns;
        if(age<0 || age>100000000) return {};
        std::memcpy(f.data.data(),m->data.data(),80);
        for(float x:f.data) if(!std::isfinite(x)) return {};
        if(f.stamp_ns>last) {
            last=f.stamp_ns;
            if(count++%60==0) std::fprintf(stderr,"pair transport=%s rx=%u age_us=%lld\n",
                                          transport(),count,(long long)age/1000);
        }
        return f;
    }
#else
    void send(int64_t stamp,const uint8_t* pixels) {
        if(stamp<=last || stamp>now_ns() || now_ns()-stamp>100000000) return;
        last=stamp;
        const auto features=ball::encode(pixels);
        out_.header.stamp.sec=stamp/1000000000;
        out_.header.stamp.nanosec=stamp%1000000000;
        std::memcpy(out_.data.data(),features.data(),80);
        pub_->publish(out_);
        if(count++%60==0) std::fprintf(stderr,"pair transport=%s tx=%u\n",transport(),count);
    }
#endif
};
}
