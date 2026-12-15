#pragma once
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace s1 {
// Blaster payloads, laid out as the public RoboMaster SDK ProtoBlasterFire
// (cmdset 0x3f, cmd 0x51) and ProtoBlasterSetLed (cmdset 0x3f, cmd 0x55),
// both addressed to the blaster module 0x17. Not yet confirmed on hardware.
enum class BlasterKind : std::uint8_t { Gel = 0, Infrared = 1 };
inline constexpr int blaster_max_count = 5;

inline BlasterKind blaster_kind(const std::string& name) {
    if (name == "gel") return BlasterKind::Gel;
    if (name == "ir") return BlasterKind::Infrared;
    throw std::invalid_argument("blaster kind must be gel or ir");
}

// One byte: high nibble kind, low nibble shots.
inline std::vector<std::uint8_t> blaster_fire_payload(BlasterKind kind, int count) {
    if (count < 1 || count > blaster_max_count)
        throw std::invalid_argument("blaster count must be in 1..5");
    return {static_cast<std::uint8_t>((static_cast<unsigned>(kind) << 4) | unsigned(count))};
}

// Barrel LED. Same mode/effect byte as the system LEDs (0x70 | effect),
// one brightness on all three channels, one cycle of 100 ms timings.
inline std::vector<std::uint8_t> blaster_led_payload(int brightness, bool on) {
    if (brightness < 0 || brightness > 255)
        throw std::invalid_argument("blaster LED brightness must be in 0..255");
    const auto level = static_cast<std::uint8_t>(on ? brightness : 0);
    return {static_cast<std::uint8_t>(0x70u | (on ? 1u : 0u)), level, level, level, 1, 100, 0, 100, 0};
}
} // namespace s1
