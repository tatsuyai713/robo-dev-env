#pragma once
// Type support for duck_bridge::Battery as the ROS 2 Jazzy sensor_msgs/msg/BatteryState: the part
// rosidl would generate. LWRCL's generated BatteryState predates the `temperature` field, so its
// type hash differs and rmw_zenoh_cpp subscribers (ros2 bag, foxglove_bridge) would never match it.
// Here the Jazzy CDR layout and type name/hash are given to LWRCL (the library that provides rclcpp
// for this build), so battery.hpp publishes it with a normal rclcpp publisher.
// Internal SDK file (allowlisted in sdk/tests/test_rclcpp_purity.py): only it may name LWRCL.
#include <rclcpp/rclcpp.hpp>

#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

namespace duck_bridge {

// sensor_msgs/msg/BatteryState (Jazzy) with an empty frame id, cell arrays, location and serial number.
struct Battery {
    using SharedPtr = std::shared_ptr<Battery>;
    using ConstSharedPtr = std::shared_ptr<const Battery>;
    std::int32_t sec = 0;
    std::uint32_t nanosec = 0;
    float voltage = NAN, temperature = NAN, current = NAN, charge = NAN, capacity = NAN,
          design_capacity = NAN, percentage = NAN;
    std::uint8_t status = 0, health = 0, technology = 0;  // all UNKNOWN
    bool present = false;
};

// CDR (XCDR1, little endian) of the Jazzy layout.
inline std::vector<std::uint8_t> serialize_battery(const Battery& b) {
    std::vector<std::uint8_t> out{0, 1, 0, 0};
    auto align = [&](std::size_t n) { while ((out.size() - 4) % n) out.push_back(0); };
    auto u32 = [&](std::uint32_t v) {
        align(4);
        const auto at = out.size();
        out.resize(at + 4);
        std::memcpy(out.data() + at, &v, 4);
    };
    auto f32 = [&](float v) { std::uint32_t bits; std::memcpy(&bits, &v, 4); u32(bits); };
    auto text = [&](const char* s) {
        const auto n = static_cast<std::uint32_t>(std::strlen(s));
        u32(n + 1);
        out.insert(out.end(), s, s + n + 1);
    };
    u32(static_cast<std::uint32_t>(b.sec));
    u32(b.nanosec);
    text("");
    for (float v : {b.voltage, b.temperature, b.current, b.charge, b.capacity, b.design_capacity, b.percentage}) f32(v);
    out.push_back(b.status);
    out.push_back(b.health);
    out.push_back(b.technology);
    out.push_back(b.present ? 1 : 0);
    u32(0);  // cell_voltage[]
    u32(0);  // cell_temperature[]
    text("");  // location
    text("");  // serial_number
    return out;
}

}  // namespace duck_bridge

namespace lwrcl {
namespace zenoh_compat {
template <> inline std::string get_dds_type_name<duck_bridge::Battery>() {
    return "sensor_msgs::msg::dds_::BatteryState_";
}
template <> inline std::string get_type_hash<duck_bridge::Battery>() {
    return "RIHS01_4bee5dfce981c98faa6828b868307a0a73f992ed0789f374ee96c8f840e69741";
}
}  // namespace zenoh_compat
template <> class Serialization<duck_bridge::Battery> {
public:
    static std::vector<std::uint8_t> serialize_to_vector(const duck_bridge::Battery& b) {
        return duck_bridge::serialize_battery(b);
    }
};
}  // namespace lwrcl
