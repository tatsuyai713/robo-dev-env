#pragma once
#include "channel.hpp"
struct Vision {
    duo::Channel channel;
#ifndef PAIR_NATIVE
    using Image=sensor_msgs::msg::Image;
    // QoS(1): only the newest frame waits while the encoder is busy.
    rclcpp::Subscription<Image>::SharedPtr camera;
#endif
    explicit Vision(rclcpp::Node& node):channel(node) {
#ifndef PAIR_NATIVE
        camera=node.create_subscription<Image>(std::string(node.get_namespace())+"/camera/gal_yuy2",rclcpp::QoS(1),
            [this](std::shared_ptr<const Image> m,const rclcpp::MessageInfo& info) {
                // Only frames the camera on this robot wrote into shared memory.
                if(info.delivery_path==lwrcl::DeliveryPath::SharedMemory && m->width==640 && m->height==360 &&
                   m->step==1280 && !m->is_bigendian && m->encoding=="yuv422_yuy2" && m->data.size()==460800)
                    channel.send(duo::time_ns(m->header.stamp),m->data.data());
            });
#endif
    }
#ifdef PAIR_NATIVE
    void image(const fixedsized_msgs::msg::FixedImage360pYuy2& m) {
        if(m.width==640 && m.height==360 && m.step==1280 && !m.is_bigendian && ball::yuy2(m.encoding))
            channel.send(duo::time_ns(m.header.stamp),m.data.data());
    }
#endif
};
