#pragma once
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <vector>

namespace s1 {

// Camera orientation metadata for timestamped video. Preserve all original
// coordinates; the two degree fields follow the Python feedback decoder.
// DJI's public SDK orders raw as yaw and pitch against the ground, then yaw and
// pitch against the chassis. pitch_deg is therefore the ground pitch, while the
// joint angles in onboard/sensors.hpp use raw[2] and raw[3].
struct CameraAttitude {
    std::array<std::int16_t, 4> raw{};
    std::uint8_t flags{};
    double pitch_deg{}, yaw_deg{};
    std::int64_t mono_ns{}; // receive time, zero if decoding an untimed recording
};

// Accept only the SDK's ordered VBUS payload or the short recorded 4808
// camera notification. UART chassis packets have a different layout.
inline std::optional<CameraAttitude> camera_attitude(const std::uint8_t* payload,
                                                     std::size_t size,
                                                     std::int64_t mono_ns = 0) {
    if (!payload) return std::nullopt;
    const std::uint8_t* p = nullptr;
    if (size == 151) p = payload + 114;
    else if (size == 11 && payload[0] == 0 && payload[1] == 10) p = payload + 2;
    else return std::nullopt;
    CameraAttitude result;
    for (auto& field : result.raw) {
        const int n = p[0] + 256 * p[1];
        field = static_cast<std::int16_t>(n >= 32768 ? n - 65536 : n);
        p += 2;
    }
    result.flags = *p;
    result.pitch_deg = result.raw[1] / 10.0;
    result.yaw_deg = result.raw[2] / 10.0;
    result.mono_ns = mono_ns;
    return result;
}

} // namespace s1

namespace s1 {
// Gimbal speed command. Layout follows the public RoboMaster SDK
// ProtoGimbalCtrlSpeed (cmdset 0x04, cmd 0x0c, push without acknowledgement):
// int16 yaw, roll, pitch in 0.1 deg/s, control byte 0xdc, one reserved byte.
// Positive yaw turns right seen from above and positive pitch raises the
// barrel. Units, signs and the S1 limits are not yet confirmed on hardware.
inline constexpr double gimbal_max_dps = 180.0;

inline std::vector<std::uint8_t> gimbal_speed_payload(double yaw_dps, double pitch_dps) {
    for (double v : {yaw_dps, pitch_dps})
        if (!std::isfinite(v) || std::abs(v) > gimbal_max_dps)
            throw std::invalid_argument("gimbal speed must be finite and within 180 deg/s");
    std::vector<std::uint8_t> data(8, 0);
    auto put = [&data](std::size_t at, double dps) {
        const auto raw = static_cast<std::uint16_t>(static_cast<std::int16_t>(std::lround(dps * 10)));
        data[at] = static_cast<std::uint8_t>(raw);
        data[at + 1] = static_cast<std::uint8_t>(raw >> 8);
    };
    put(0, yaw_dps);
    put(4, pitch_dps);  // bytes 2..3 are roll, always zero
    data[6] = 0xdc;
    return data;
}

// Robot motion mode (public SDK ProtoSetRobotMode, cmdset 0x3f, cmd 0x46).
// 0 free, 1 chassis follows gimbal, 2 gimbal follows chassis. Only free is
// used by this SDK, so turning the gimbal never makes the chassis follow.
enum class RobotMode : std::uint8_t { Free = 0, GimbalLead = 1, ChassisLead = 2 };
} // namespace s1
