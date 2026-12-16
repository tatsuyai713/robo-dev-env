#pragma once
#include <rclcpp/rclcpp.hpp>
#include <cstdint>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

// LWRCL's prebuilt message sets have no robomaster_msgs. This is the same type as
// s1/ros2/robomaster_msgs/msg/GimbalCommand.msg: keep the fields and the hash in sync.
namespace robomaster_msgs::msg {
struct GimbalCommand {
    using SharedPtr=std::shared_ptr<GimbalCommand>;
    float yaw_speed=0;   // rad/s, positive turns left
    float pitch_speed=0; // rad/s, positive lowers the barrel
};
}

namespace lwrcl {
namespace zenoh_compat {
template<> inline std::string get_dds_type_name<robomaster_msgs::msg::GimbalCommand>() {
    return "robomaster_msgs::msg::dds_::GimbalCommand_";
}
template<> inline std::string get_type_hash<robomaster_msgs::msg::GimbalCommand>() {
    return "RIHS01_1b189b3cd6cada2dbd3e688fb69656d8f09420450af1a90ad5446ee1804cb9f5";
}
}
template<> class Serialization<robomaster_msgs::msg::GimbalCommand> {
    using Message=robomaster_msgs::msg::GimbalCommand;
public:
    static std::vector<std::uint8_t> serialize_to_vector(const Message& msg) {
        std::vector<std::uint8_t> out{0,1,0,0}; // CDR_LE, as on every supported CPU
        out.resize(12);
        std::memcpy(out.data()+4,&msg.yaw_speed,4);
        std::memcpy(out.data()+8,&msg.pitch_speed,4);
        return out;
    }
    static void deserialize_from_buffer(const std::uint8_t* data,std::size_t size,Message* msg) {
        if(!data || !msg || size<12 || data[0] || data[1]!=1) throw std::runtime_error("invalid GimbalCommand");
        std::memcpy(&msg->yaw_speed,data+4,4);
        std::memcpy(&msg->pitch_speed,data+8,4);
    }
};
}
