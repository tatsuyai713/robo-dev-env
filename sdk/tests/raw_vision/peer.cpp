#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <thread>
#include <iostream>
#include <atomic>
#include <cstring>
#ifdef PEER_NATIVE_SIDE
#include "s1/vision/model.hpp"
#include <fixedsized_msgs/msg/fixed_image360p_yuy2.hpp>
#endif

int main(int argc, char** argv) {
    rclcpp::init(argc,argv);
    using Image = sensor_msgs::msg::Image;
    using namespace std::chrono;
    std::atomic<int> count{0};
#ifdef PEER_NATIVE_SIDE
    auto node=std::make_shared<rclcpp::Node>("detector","/sim");
    std::atomic<int> colors{0};
    using Fixed=fixedsized_msgs::msg::FixedImage360pYuy2;
    static_assert(lwrcl::native::mapped_idl<Fixed>);
    auto color=node->create_subscription<Fixed>("camera/image_yuy2",1,[&](Fixed::ConstSharedPtr m,const rclcpp::MessageInfo& info){
        if(info.delivery_path!=lwrcl::DeliveryPath::SharedMemory) std::abort();
        if(m->width!=640 || m->height!=360 || m->step!=1280 || m->encoding.size!=11 || std::memcmp(m->encoding.data.data(),"yuv422_yuy2",11) || m->data.size()!=460800) std::abort();
        for(size_t i=0;i<460800;++i) if(m->data[i]!=uint8_t(i)) std::abort();
        ++colors;
    });
    std::atomic<int> small_count{0};
    auto small=node->create_subscription<Image>("camera/image_small",1,[&](Image::SharedPtr m){
        if(m->width!=160 || m->height!=90 || m->step!=160 ||
           m->encoding!="mono8" || m->data.size()!=14400) std::abort();
        if(m->data[45*160+40]!=230 || m->data[0]!=64) std::abort();
        ++small_count;
    });
    std::atomic<int> compact{0};
    auto patches=node->create_subscription<Image>("camera/patches",1,[&](Image::SharedPtr m){
        if(m->width!=320 || m->height!=30 || m->step!=320 ||
           m->encoding!="mono8" || m->data.size()!=9600) std::abort();
        auto r=s1::vision::infer_patches(m->data.data());
        if(r.score<0.8f || r.x<0.23f || r.x>0.27f || r.y<0.48f || r.y>0.52f) std::abort();
        ++compact;
    });
    auto sub=node->create_subscription<Image>("camera/image_gray",1,[&](Image::SharedPtr m){
        if(m->width!=640 || m->height!=360 || m->step!=640 ||
           m->encoding!="mono8" || m->data.size()!=230400) std::abort();
        auto r=s1::vision::infer_gray(m->data.data());
        if(r.score<0.8f || r.x<0.23f || r.x>0.27f || r.y<0.48f || r.y>0.52f) std::abort();
        ++count;
    });
#else
    auto node=std::make_shared<rclcpp::Node>("camera","/sim");
    // Plain rclcpp publishers, as s1/onboard/preview.hpp has them: LWRCL/Zenoh carries the frames
    // in shared memory, and the relay accepts only frames that arrived that way.
    auto pub=node->create_publisher<Image>("camera/gal_gray",rclcpp::QoS(1));
    auto rgb=node->create_publisher<Image>("camera/gal_yuy2",rclcpp::QoS(1));
    Image yuy{}; yuy.width=640; yuy.height=360; yuy.step=1280; yuy.encoding="yuv422_yuy2";
    yuy.data.resize(460800);
    for(size_t k=0;k<460800;++k) yuy.data[k]=uint8_t(k);
    Image m{};
    m.width=m.step=640; m.height=360; m.encoding="mono8";
    m.data.assign(230400,64);
    for(int y=144;y<216;++y) std::memset(m.data.data()+640*y+112,230,96);
#endif
#ifdef PEER_NATIVE_SIDE
    // Depth-1 subscriptions: poll well inside the camera's 33 ms period for as long as it sends
    // (150 frames plus its connection time). Polling at the same 33 ms, this loop's own work made it
    // drift behind the camera and lose a frame each time two arrived between polls, a count that
    // depended on the machine's speed at the time.
    for(auto end=steady_clock::now()+milliseconds(150*33+700); steady_clock::now()<end;) {
        rclcpp::spin_some(node);
        std::this_thread::sleep_for(milliseconds(5));
    }
#else
    for(int i=0;i<150;++i) {
        auto stamp=duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count();
        m.header.stamp.sec=stamp/1000000000;
        m.header.stamp.nanosec=stamp%1000000000;
        pub->publish(m);
        yuy.header=m.header;
        rgb->publish(yuy);
        ++count;
        rclcpp::spin_some(node);
        std::this_thread::sleep_for(milliseconds(33));
    }
#endif
    std::cout<<node->get_name()<<" frames="<<count<<std::endl;
    rclcpp::shutdown();
#ifdef PEER_NATIVE_SIDE
    std::cout<<"patches frames="<<compact<<std::endl;
    std::cout<<"small frames="<<small_count<<std::endl;
    std::cout<<"color frames="<<colors<<std::endl;
    if(colors<120) return 1;
    if(compact<120 || small_count<120) return 1;
#endif
    return count>=120 ? 0 : 1;
}
