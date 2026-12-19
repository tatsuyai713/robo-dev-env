// The publishers of sdk/robot/s1/onboard, compiled for the SIM with rclcpp.
//
// Topics, types, queue depths, rates, conversions, command limits and replies come
// from the robot's own sources. Only what touches the S1 hardware is replaced here:
// the bus socket name, /proc and /sys, the input devices, the microphone and init.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <thread>
#include <vector>
#include <fcntl.h>
#include <poll.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <geometry_msgs/msg/twist.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp/serialization.hpp>
#include <sensor_msgs/msg/battery_state.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>
#include <std_msgs/msg/int16_multi_array.hpp>
#include <std_msgs/msg/string.hpp>
#include <std_msgs/msg/u_int32.hpp>
#include <tf2_msgs/msg/tf_message.hpp>

namespace sim {
std::string setting(const char* name) {
    const char* value=std::getenv(name);
    if(!value || !*value) throw std::runtime_error(std::string(name)+" is not set");
    return value;
}
}

// 1. The DUSS bus. robomaster_driver answers on the same abstract sockets with a
// suffix, so that several SIMs can share one network namespace.
namespace sim {
// One process owns one bus client. The worker thread is the only receiver.
inline thread_local bool notified=false;
inline int bus=-1;
inline sockaddr_un address(const sockaddr* source,socklen_t& length) {
    sockaddr_un result{};
    std::memcpy(&result,source,length);
    static const std::string suffix=setting("S1_SIM_BUS");
    const auto used=length-offsetof(sockaddr_un,sun_path);
    if(used+suffix.size()>sizeof result.sun_path) throw std::runtime_error("S1_SIM_BUS is too long");
    std::memcpy(result.sun_path+used,suffix.data(),suffix.size());
    length+=suffix.size();
    return result;
}
inline int bind_bus(int fd,const sockaddr* source,socklen_t length) {
    const auto target=address(source,length);
    bus=fd;
    return ::bind(fd,reinterpret_cast<const sockaddr*>(&target),length);
}
inline ssize_t send_bus(int fd,const void* data,size_t size,int flags,const sockaddr* source,socklen_t length) {
    const auto target=address(source,length);
    return ::sendto(fd,data,size,flags,reinterpret_cast<const sockaddr*>(&target),length);
}
inline ssize_t receive_bus(int fd,void* data,size_t size,int flags) {
    const auto n=::recv(fd,data,size,flags);
    const auto* frame=static_cast<const unsigned char*>(data);
    notified=n==164 && frame[9]==0x48 && frame[10]==8;
    return n;
}
// The previous notification has been published once the worker waits for the next
// one. Telling the driver lets a lockstep simulation publish /clock afterwards.
inline int poll_bus(pollfd* handles,nfds_t count,int timeout) {
    if(std::exchange(notified,false)) {
        sockaddr_un target{};
        target.sun_family=AF_UNIX;
        std::strcpy(target.sun_path+1,"/duss/mb/0x900");
        const auto size=socklen_t(offsetof(sockaddr_un,sun_path)+1+std::strlen(target.sun_path+1));
        send_bus(bus,"published",9,MSG_DONTWAIT,reinterpret_cast<sockaddr*>(&target),size);
    }
    return ::poll(handles,count,timeout);
}
}
#define bind(...) ::sim::bind_bus(__VA_ARGS__)
#define sendto(...) ::sim::send_bus(__VA_ARGS__)
#define recv(...) ::sim::receive_bus(__VA_ARGS__)
#define poll(...) ::sim::poll_bus(__VA_ARGS__)
#include "subscription.hpp"
#undef bind
#undef sendto
#undef recv
#undef poll

// 2. battery.hpp and compressed_video.hpp serialize messages that the LWRCL release lacks.
// Publish the same bytes as the robot does, with the ROS type of the same name.
namespace lwrcl {
template<class T> class Serialization;
namespace zenoh_compat {
template<class T> std::string get_dds_type_name();
template<class T> std::string get_type_hash();
}
}
#include "onboard/battery.hpp"
#include "onboard/compressed_video.hpp"
namespace sim {
template<class T> class SerializedPublisher {
    std::shared_ptr<rclcpp::GenericPublisher> generic;
public:
    explicit SerializedPublisher(std::shared_ptr<rclcpp::GenericPublisher> p):generic(std::move(p)) {}
    size_t get_subscription_count() const { return generic->get_subscription_count(); }
    void publish(const T& value) {
        const auto bytes=lwrcl::Serialization<T>::serialize_to_vector(value);
        rclcpp::SerializedMessage message(bytes.size());
        auto& target=message.get_rcl_serialized_message();
        std::memcpy(target.buffer,bytes.data(),bytes.size());
        target.buffer_length=bytes.size();
        generic->publish(message);
    }
};
}
#define SIM_SERIALIZED_PUBLISHER(T,ros_type) \
namespace rclcpp { \
template<> class Publisher<T,std::allocator<void>>:public sim::SerializedPublisher<T> { \
public: \
    using sim::SerializedPublisher<T>::SerializedPublisher; \
}; \
template<> inline std::shared_ptr<Publisher<T>> \
Node::create_publisher<T,std::allocator<void>,Publisher<T>>( \
    const std::string& topic,const QoS& qos,const PublisherOptionsWithAllocator<std::allocator<void>>&) { \
    return std::make_shared<Publisher<T>>(create_generic_publisher(topic,ros_type,qos)); \
} \
}
SIM_SERIALIZED_PUBLISHER(onboard::Power,"sensor_msgs/msg/BatteryState")
SIM_SERIALIZED_PUBLISHER(foxglove_msgs::msg::CompressedVideo,"foxglove_msgs/msg/CompressedVideo")
#undef SIM_SERIALIZED_PUBLISHER

// 3. Host files under a private root, in the layout that the robot's kernel provides.
#include "raw.hpp"
#include "system.hpp"
#include "input_state.hpp"
#define __ANDROID__ 1
#include "services.hpp"
#undef __ANDROID__
namespace sim {
namespace fs=std::filesystem;
inline void write(const fs::path& path,const std::string& text) {
    fs::create_directories(path.parent_path());
    std::ofstream(path)<<text;
}
inline std::string interface() {
    // The default route stands for the robot's Wi-Fi.
    std::ifstream routes("/proc/net/route");
    std::string line,name,destination;
    while(std::getline(routes,line)) {
        std::istringstream row(line);
        if(row>>name>>destination && destination=="00000000") return name+":";
    }
    return "lo:";
}
inline const std::string& host_root() {
    static const std::string root=setting("S1_SIM_ROOT")+"/os";
    static const bool linked=[] {
        fs::create_directories(root+"/proc/net");
        fs::create_directories(root+"/sys/devices/system");
        for(const char* file:{"/proc/stat","/proc/uptime","/proc/loadavg","/sys/devices/system/cpu"}) {
            std::error_code ignored;
            fs::create_symlink(file,root+file,ignored);
        }
        // No SIM source: fixed values in the robot's format.
        write(root+"/proc/driver/comip-thermal","record of max temperature is 45, record of min temperature is 45, last is 45\n");
        write(root+"/proc/tty/driver/comip-serial","serinfo:1.0 driver revision:\n3: uart:comip tx:0 rx:0\n");
        write(root+"/proc/net/wireless","wlan0: 0000 70. -40. -256 0 0 0 0 0 0\n");
        return true;
    }();
    (void)linked;
    // The robot's 3.10 kernel has no MemAvailable.
    std::ifstream memory("/proc/meminfo"),network("/proc/net/dev");
    std::string line,text;
    while(std::getline(memory,line)) if(line.rfind("MemAvailable:",0)) text+=line+'\n';
    write(root+"/proc/meminfo",text);
    text.clear();
    const auto name=interface();
    while(std::getline(network,line)) {
        line.erase(0,line.find_first_not_of(" \t"));
        if(!line.rfind(name,0)) text="wlan0:"+line.substr(name.size())+'\n';
    }
    write(root+"/proc/net/dev",text);
    return root;
}
inline std::string raw_json() { return s1::raw_detail::sample(host_root()); }
inline std::string system_json() {
    static s1::system_detail::Reader reader;
    return reader.sample(host_root()+"/proc");
}
inline std::string input_state_json() {
    // Two released keys and an unplugged headset.
    using s1::input_detail::result;
    return "{\"comip-gpio-keys\":"+result("/dev/input/event0",R"({"264":false,"265":false})")+
           ",\"comip_snd_soc Headset\":"+result("/dev/input/event1",R"({"2":false,"4":false})")+"}";
}
}

// 4. A microphone that hears the simulated motors and tones.
#define Microphone TinyalsaMicrophone
#include "microphone.hpp"
#undef Microphone
namespace s1 {
// Written by robomaster_driver: wheel rates in rad/s, then a tone number and its frequency.
struct Sound {
    double wheels[4];
    double frequency;
    std::uint64_t tone;
};
class Microphone {
    static constexpr unsigned rate=48000;
    const Sound* sound=nullptr;
    double wheel[4]{},phase=0;
    std::uint32_t noise=1;
    std::uint64_t tone=0;
    unsigned remaining=0;
    std::chrono::steady_clock::time_point next=std::chrono::steady_clock::now();
public:
    using Block=TinyalsaMicrophone::Block;
    Microphone() {
        const int fd=open((sim::setting("S1_SIM_ROOT")+"/sound").c_str(),O_RDONLY|O_CLOEXEC);
        void* data=fd<0?MAP_FAILED:mmap(nullptr,sizeof(Sound),PROT_READ,MAP_SHARED,fd,0);
        if(fd>=0) close(fd);
        if(data==MAP_FAILED) throw std::runtime_error("SIM sound state is missing");
        sound=static_cast<const Sound*>(data);
        tone=__atomic_load_n(&sound->tone,__ATOMIC_ACQUIRE);
    }
    ~Microphone() { munmap(const_cast<Sound*>(sound),sizeof(Sound)); }
    Microphone(const Microphone&)=delete;
    Microphone& operator=(const Microphone&)=delete;
    template<class Buffer> void read(Buffer& block) {
        // Like a capture period: one block every 10 ms, without drift.
        constexpr auto period=std::chrono::milliseconds(10);
        const auto now=std::chrono::steady_clock::now();
        if(now>next+4*period) next=now;
        next+=period;
        std::this_thread::sleep_until(next);
        constexpr double tau=6.283185307179586;
        const auto current=__atomic_load_n(&sound->tone,__ATOMIC_ACQUIRE);
        if(current!=tone) { tone=current; remaining=rate/4; phase=0; }
        const double pitch=sound->frequency*tau/rate;
        double step[4],level[4];
        for(int i=0;i<4;++i) {
            const double speed=std::abs(sound->wheels[i]);
            step[i]=(60+90*speed)*tau/rate;
            level[i]=std::min(speed,4.)*180;
        }
        for(unsigned frame=0;frame<block.size()/2;++frame) {
            double side[2]{};
            for(int i=0;i<4;++i) {
                side[i%2]+=level[i]*std::sin(wheel[i]);
                wheel[i]=std::fmod(wheel[i]+step[i],tau);
            }
            double note=0;
            if(remaining) {
                note=6000*std::sin(phase)*std::min(1.,remaining/2400.);
                phase+=pitch;
                --remaining;
            }
            noise=noise*1664525u+1013904223u;
            const double hiss=double(noise>>27)-15.5; // below 16 of 32768
            for(int channel=0;channel<2;++channel)
                block[2*frame+channel]=std::int16_t(std::lround(side[channel]+side[1-channel]/4+note+hiss));
        }
    }
};
}

// The S1 reads /proc and /dev/input directly. From here on those names mean the SIM's.
namespace s1 {
inline std::string sim_raw_json() { return sim::raw_json(); }
inline std::string sim_system_json() { return sim::system_json(); }
inline std::string sim_input_state_json() { return sim::input_state_json(); }
}
#define raw_json sim_raw_json
#define system_json sim_system_json
#define input_state_json sim_input_state_json

// 5. The camera: s1_camera is the robot's preview.hpp (S1_ZENOH_CAMERA, no Native groups). robomaster_driver
// renders the frames and plays the camera HAL on S1_PREVIEW_FD, as the robot's broker does. See sim_camera.py.

// 6. ROS arguments. The robot has none. The driver passes its remapping rules.
namespace sim {
inline void init(int,char**) {
    std::vector<std::string> args{"s1_onboard"};
    if(const char* text=std::getenv("S1_SIM_ROS_ARGS")) {
        std::istringstream input(text);
        for(std::string arg;std::getline(input,arg);) args.push_back(arg);
    }
    std::vector<const char*> raw;
    for(const auto& arg:args) raw.push_back(arg.c_str());
    rclcpp::init(int(raw.size()),raw.data());
}
}

// CMake copies onboard/main.cpp and replaces rclcpp::init.
#include "s1_onboard_main.cpp"
