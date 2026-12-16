#pragma once
// sensor_msgs/BatteryState as ROS 2 Jazzy defines it. LWRCL's generated
// BatteryState predates the `temperature` field, so its type hash differs and
// rmw_zenoh_cpp subscribers (ros2 bag, foxglove_bridge) would never match it.
// This publisher writes the Jazzy CDR layout itself and announces the Jazzy
// type hash, with the endpoint helpers of zero_copy.hpp (Zenoh backend).
#include <zero_copy.hpp>

#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace duck_bridge {

struct Battery {
    std::int32_t sec = 0;
    std::uint32_t nanosec = 0;
    float voltage = NAN, temperature = NAN, current = NAN, charge = NAN, capacity = NAN,
          design_capacity = NAN, percentage = NAN;
    std::uint8_t status = 0, health = 0, technology = 0;  // all UNKNOWN
    bool present = false;
};

// CDR (XCDR1, little endian) of a Jazzy sensor_msgs/msg/BatteryState with empty
// frame id, cell arrays, location and serial number.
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

class BatteryPublisher {
public:
    static constexpr const char* kType = "sensor_msgs::msg::dds_::BatteryState_";
    static constexpr const char* kHash = "RIHS01_4bee5dfce981c98faa6828b868307a0a73f992ed0789f374ee96c8f840e69741";

    BatteryPublisher(rclcpp::Node& node, const std::string& topic)
        : end_(node, topic), gid_(lwrcl::zenoh_compat::make_entity_gid(end_.peer->zid(), end_.id)) {
        end_.type = kType;
        end_.hash = kHash;
        zenoh::Session::PublisherOptions opts;
        opts.congestion_control = Z_CONGESTION_CONTROL_DROP;
#if defined(Z_FEATURE_UNSTABLE_API)
        opts.reliability = Z_RELIABILITY_RELIABLE;
#endif
        pub_.emplace(end_.peer->session().declare_publisher(
            zenoh::KeyExpr(robot::zero_copy::detail::compat::make_topic_keyexpr(
                end_.peer->domain_id(), end_.topic, end_.type, end_.hash)),
            std::move(opts)));
        end_.announce(node, rclcpp::QoS(5), "MP");
    }

    void publish(const Battery& b) {
        auto data = serialize_battery(b);
        zenoh::Publisher::PutOptions opts;
        opts.attachment = robot::zero_copy::detail::compat::AttachmentData(
            seq_++, robot::zero_copy::detail::compat::now_ns(), gid_).serialize_to_zbytes();
        pub_->put(zenoh::Bytes(std::move(data)), std::move(opts));
    }

private:
    robot::zero_copy::detail::Endpoint end_;
    std::array<std::uint8_t, lwrcl::zenoh_compat::RMW_GID_SIZE> gid_;
    std::optional<zenoh::Publisher> pub_;
    std::int64_t seq_ = 0;
};

}  // namespace duck_bridge
