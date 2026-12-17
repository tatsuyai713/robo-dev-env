#pragma once
#include <rclcpp/rclcpp.hpp>
#include <builtin_interfaces/msg/time.hpp>

// The prebuilt Android message set does not include foxglove_msgs.
// Keep this CDR1 publisher in sync with ros2/foxglove_msgs/msg/CompressedVideo.msg.
namespace foxglove_msgs::msg {
struct CompressedVideo {
    using SharedPtr=std::shared_ptr<CompressedVideo>;
    builtin_interfaces::msg::Time timestamp;
    std::string frame_id;
    // Borrowed only for the synchronous serialize_to_vector call. Zenoh
    // owns the resulting CDR bytes, never the camera shared-memory slot.
    const uint8_t* data=nullptr;
    uint32_t size=0;
    std::string format="h264";
};
}

namespace lwrcl {
namespace zenoh_compat {
template<> inline std::string get_dds_type_name<foxglove_msgs::msg::CompressedVideo>() {
    return "foxglove_msgs::msg::dds_::CompressedVideo_";
}
template<> inline std::string get_type_hash<foxglove_msgs::msg::CompressedVideo>() {
    return "RIHS01_32039eafc3770e589c86c4dabff9c392ce9955ebffd43f5f60763011d43d8d1d";
}
}
template<> class Serialization<foxglove_msgs::msg::CompressedVideo> {
public:
    static std::vector<uint8_t> serialize_to_vector(const foxglove_msgs::msg::CompressedVideo& msg) {
        std::vector<uint8_t> out;
        out.reserve(msg.size+msg.frame_id.size()+40);
        out.insert(out.end(),{0,1,0,0}); // CDR_LE
        auto word=[&](uint32_t value) {
            while(out.size()%4) out.push_back(0);
            for(int shift=0;shift<32;shift+=8) out.push_back(uint8_t(value>>shift));
        };
        auto text=[&](const std::string& str) {
            word(str.size()+1);
            out.insert(out.end(),str.begin(),str.end());
            out.push_back(0);
        };
        word(msg.timestamp.sec);
        word(msg.timestamp.nanosec);
        text(msg.frame_id);
        word(msg.size);
        if(msg.size) out.insert(out.end(),msg.data,msg.data+msg.size);
        text(msg.format);
        return out;
    }
};
}
