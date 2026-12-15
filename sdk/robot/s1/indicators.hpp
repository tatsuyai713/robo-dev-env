#pragma once
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace s1 {
namespace indicator_detail {
inline void append_le(std::vector<std::uint8_t>& out, std::uint32_t value, unsigned bytes) {
    while (bytes--) {
        out.push_back(static_cast<std::uint8_t>(value));
        value >>= 8;
    }
}
} // namespace indicator_detail

inline std::vector<std::uint8_t> led_payload(std::string zone, int r, int g, int b,
                                             std::string effect, int mask, int flash_hz = 2) {
    unsigned target;
    if (zone == "rear") target = 1;
    else if (zone == "front") target = 2;
    else if (zone == "left") target = 4;
    else if (zone == "right") target = 8;
    else if (zone == "chassis") target = 15;
    else if (zone == "upper_left") target = 16;
    else if (zone == "upper_right") target = 32;
    else if (zone == "upper") target = 48;
    else if (zone == "all") target = 63;
    else throw std::invalid_argument("unknown LED zone");

    for (int value : {r, g, b, mask})
        if (value < 0 || value > 255)
            throw std::invalid_argument("LED channels and mask must be in 0..255");
    if ((target & 15u) && mask != 255)
        throw std::invalid_argument("individual LED mask only supported on upper zones");

    if (flash_hz < 1 || flash_hz > 10)
        throw std::invalid_argument("LED flash frequency must be in 1..10 Hz");

    unsigned mode;
    if (effect == "off") mode = 0;
    else if (effect == "on") mode = 1;
    else if (effect == "breathe") mode = 2;
    else if (effect == "flash") mode = 3;
    else if (effect == "marquee") {
        // Stock LedCtrl uses a rotating four-light mask and fixed timings.
        if (mask != 255) throw std::invalid_argument("marquee uses a fixed LED mask");
        mode = 4;
        mask = 0x0f;
    } else throw std::invalid_argument("unknown LED effect");

    std::vector<std::uint8_t> data;
    data.reserve(15);
    indicator_detail::append_le(data, target, 4);
    indicator_detail::append_le(data, static_cast<unsigned>(mask), 2);
    data.push_back(static_cast<std::uint8_t>(0x70u + mode));
    for (int channel : {r, g, b}) data.push_back(static_cast<std::uint8_t>(channel));
    data.push_back(0);
    const unsigned half_period = mode == 3 ? 500u / static_cast<unsigned>(flash_hz) : 1000u;
    indicator_detail::append_le(data, mode == 4 ? 30u : half_period, 2);
    indicator_detail::append_le(data, mode == 4 ? 40u : half_period, 2);
    return data;
}

inline std::vector<std::uint8_t> tone_payload(std::string name) {
    unsigned id;
    if (name == "effect") id = 0x102;
    else if (name == "success") id = 0x104;
    else if (name == "c") id = 0x107;
    else if (name == "e") id = 0x10b;
    else if (name == "g") id = 0x10e;
    else throw std::invalid_argument("unknown tone");

    std::vector<std::uint8_t> data;
    data.reserve(8);
    indicator_detail::append_le(data, id, 4);
    data.push_back(name == "success" || name == "effect" ? 1 : 2);
    indicator_detail::append_le(data, 5000, 2);
    data.push_back(1);
    return data;
}
} // namespace s1
