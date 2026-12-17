#pragma once
#include <std_msgs/msg/header.hpp>
#include <vector>
#include <cstdint>

// The bundled IDL predates Jazzy's temperature and cell_temperature fields.
// Keep this adapter private to the publisher, without changing the vendor ABI.
namespace onboard {
struct Power {
    std_msgs::msg::Header header;
    float voltage, temperature, current, charge, capacity, design_capacity, percentage;
    bool present;
};
}
namespace lwrcl {
namespace zenoh_compat {
template<> inline std::string get_dds_type_name<onboard::Power>() {
    return "sensor_msgs::msg::dds_::BatteryState_";
}
template<> inline std::string get_type_hash<onboard::Power>() {
    return "RIHS01_4bee5dfce981c98faa6828b868307a0a73f992ed0789f374ee96c8f840e69741";
}
}
template<> class Serialization<onboard::Power> {
public:
    static std::vector<uint8_t> serialize_to_vector(const onboard::Power& m) {
        std::vector<uint8_t> out;
        out.reserve(72+m.header.frame_id.size());
        out.insert(out.end(),{0,1,0,0});
        auto word=[&](auto v) {
            static_assert(sizeof(v)==4);
            while(out.size()%4) out.push_back(0);
            auto p=reinterpret_cast<const uint8_t*>(&v);
            out.insert(out.end(),p,p+4);
        };
        word(m.header.stamp.sec); word(m.header.stamp.nanosec);
        word(uint32_t(m.header.frame_id.size()+1));
        out.insert(out.end(),m.header.frame_id.begin(),m.header.frame_id.end());
        out.push_back(0);
        for(float v:{m.voltage,m.temperature,m.current,m.charge,m.capacity,m.design_capacity,m.percentage}) word(v);
        out.insert(out.end(),{0,0,2,uint8_t(m.present)});
        word(0u); word(0u);
        for(int i=0;i<2;++i) {word(1u);out.push_back(0);}
        return out;
    }
};
}
