#pragma once
#include "indicators.hpp"
#include "mecanum.hpp"

#include <cstring>
#include <limits>
#include <type_traits>

namespace s1 {
namespace ros2_detail {
// XCDR1 plain CDR only. The three supported messages contain one contiguous
// fixed-size sequence of identical primitives, aligned from the payload start.
inline unsigned nibble(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    throw std::invalid_argument("invalid CDR hex");
}

template<class T, size_t N>
std::array<double, N> decode(const std::string& hex) {
    static_assert(std::numeric_limits<T>::is_iec559 && (sizeof(T)==4 || sizeof(T)==8));
    if (hex.size() != 8 + N * sizeof(T) * 2 ||
        (hex.compare(0,8,"00010000") && hex.compare(0,8,"00000000")))
        throw std::invalid_argument("invalid CDR size or encapsulation");
    const bool little = hex[3]=='1';
    std::array<double,N> out{};
    size_t offset = 8;
    for (auto& value : out) {
        using Bits = std::conditional_t<sizeof(T)==4,std::uint32_t,std::uint64_t>;
        Bits bits = 0;
        for (size_t i=0; i<sizeof(T); ++i,offset+=2) {
            const Bits byte = (nibble(hex[offset]) << 4) | nibble(hex[offset+1]);
            bits |= byte << (8 * (little ? i : sizeof(T)-1-i));
        }
        T v;
        std::memcpy(&v, &bits, sizeof(T));
        if (!std::isfinite(v)) throw std::invalid_argument("nonfinite ROS value");
        value = v;
    }
    return out;
}

inline std::string motion(const std::string& type, const std::string& hex) {
    std::ostringstream command;
    command.imbue(std::locale::classic());
    command << std::setprecision(std::numeric_limits<double>::max_digits10);
    if (type=="CMD_VEL") {
        const auto v = decode<double,6>(hex);
        const double x=v[0], y=v[1], w=v[5];
        if (!x && !y && !w) return "STOP";
        const double peak = std::abs(x)+std::abs(y)+.2*std::abs(w);
        const double scale = std::max({1.,std::abs(x)/.15,std::abs(y)/.15,
                                       std::abs(w)/.4,peak/(.05*4*(1-1e-8))});
        if (!std::isfinite(scale)) throw std::invalid_argument("ROS velocity overflow");
        command << "DRIVE " << x/scale << ' ' << y/scale << ' ' << w/scale;
    } else if (type=="CMD_WHEELS") {
        const auto v = decode<float,4>(hex);
        double peak = 0;
        for (double speed : v) peak = std::max(peak, std::abs(speed));
        if (!peak) return "STOP";
        command << "WHEELS";
        for (double speed : v) command << ' ' << speed/std::max(.05, peak/4.);
    } else {
        throw std::invalid_argument("unknown ROS motion type");
    }
    return command.str();
}
} // namespace ros2_detail

// Relay forwards the original ROS CDR, never a precomputed hardware command.
// OUTPUT motion is additionally gated by BasicBenchDrive's session and ESC checks.
template<class Bus, class Drive>
std::string ros2_command(const std::string& line, WheelPreview& preview, Drive& drive, Bus& bus) {
    std::istringstream in(line);
    std::string op, mode, type, hex, extra;
    try {
        if (!(in >> op >> mode >> type >> hex) || in >> extra || op!="ROS2" ||
            (mode!="PREVIEW" && mode!="OUTPUT"))
            throw std::invalid_argument("bad ROS request");
        const bool output = mode=="OUTPUT";
        if (type=="LED_COLOR") {
            auto color = ros2_detail::decode<float,4>(hex);
            auto channel = [](double c) { return int(std::nearbyint(std::clamp(c,0.,1.)*255)); };
            const int r=channel(color[0]), g=channel(color[1]), b=channel(color[2]);
            const auto bytes = led_payload("all",r,g,b,(r||g||b)?"on":"off",255);
            const int status = output ? bus.display(bytes) : 0;
            return std::string("{\"backend\":\"display\",\"applied\":") +
                (output && !status ? "true":"false") + ",\"status\":" + std::to_string(status) +
                ",\"error\":" + (status ? "\"display request failed\"" : "null") +
                ",\"rgb\":[" + std::to_string(r) + "," + std::to_string(g) + "," +
                std::to_string(b) + "],\"zone\":\"all\"}";
        }
        const auto command = ros2_detail::motion(type,hex);
        return output ? drive.apply(command) : preview.command(command);
    } catch (const std::invalid_argument&) {
        if (mode=="OUTPUT" && (type=="CMD_VEL" || type=="CMD_WHEELS")) drive.apply("STOP");
        return "{\"applied\":false,\"error\":\"invalid ROS command or CDR\"}";
    }
}
} // namespace s1
