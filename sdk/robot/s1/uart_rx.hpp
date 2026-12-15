#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <optional>

namespace s1 {

// Raw units and ESC order match robot.s1.feedback.sensor_frame. Non-finite
// floats are absent. chassis_valid indicates a nonblank chassis, not freshness.
struct UartMotion {
    std::uint8_t mode, msg_id;
    // On the L1860 these counters track ms and us from the same origin.
    // Keep both raw 32-bit counters so callers can handle rollover independently.
    std::optional<std::uint32_t> chassis_time_raw, chassis_time_us_raw;
    std::array<std::optional<float>, 3> position_raw, yaw_pitch_roll_raw;
    std::array<std::optional<float>, 6> velocity_raw;
    std::uint32_t chassis_status_raw;
    std::array<std::int16_t, 4> speed_raw, angle_raw;
    std::array<std::uint32_t, 4> time_raw;
    std::array<std::uint8_t, 4> status_raw;
    std::array<std::optional<float>, 3> accel_raw, gyro_raw;
    std::uint16_t voltage_raw;
    std::int16_t temp_raw;
    std::int32_t current_raw;
    std::uint8_t percent, battery_status;
    bool chassis_valid;
};

namespace uart_detail {
inline std::uint16_t u16(const std::uint8_t* p) {
    return p[0] | (p[1] << 8);
}
inline std::uint32_t u32(const std::uint8_t* p) {
    return u16(p) | (std::uint32_t(u16(p + 2)) << 16);
}
// Avoid unaligned loads, strict aliasing violations and unsigned-to-signed casts.
template <class T, class UInt> inline T bits(UInt input) {
    static_assert(sizeof(T) == sizeof(UInt));
    T result;
    std::memcpy(&result, &input, sizeof(result));
    return result;
}
inline std::optional<float> number(const std::uint8_t* p) {
    static_assert(std::numeric_limits<float>::is_iec559);
    const float f = bits<float>(u32(p));
    if (!std::isfinite(f)) return std::nullopt;
    return f;
}
// Subscription ordering may swap the 36-byte ESC and 10-byte battery
// blocks. Require a plausible battery and four nearby modulo-2^32 clocks.
inline bool plausible(const std::uint8_t* esc, const std::uint8_t* battery) {
    const auto voltage = u16(battery);
    const auto temp = bits<std::int16_t>(u16(battery + 2));
    if (voltage < 7000 || voltage > 16000 || temp < -500 || temp > 1200 || battery[8] > 100)
        return false;
    for (unsigned i = 1; i < 4; ++i) {
        for (unsigned j = 0; j < i; ++j) {
            const auto delta = bits<std::int32_t>(u32(esc + 16 + i * 4) - u32(esc + 16 + j * 4));
            if (delta < -100 || delta > 100) return false;
        }
    }
    return true;
}
} // namespace uart_detail

// Payload storage belongs to UartRx and is only valid inside the callback.
struct UartFrame {
    std::uint8_t sender, receiver;
    std::uint16_t wire_seq;
    std::uint8_t flags, group, op;
    const std::uint8_t* payload;
    std::size_t payload_size;

    std::optional<UartMotion> motion() const {
        if (!payload || group != 0x48 || op != 8 || (flags & 0x87))
            return std::nullopt;
        // The local 151-byte VBUS report differs from the 163-byte chassis
        // report on UART3. Restrict the latter to the observed route and
        // mode. The subscription ID is assigned anew at startup.
        const bool chassis = payload_size == 163 && sender == 3 && receiver == 9
                          && payload[0] == 0;
        if (!chassis && !(payload_size == 151 && sender == 9 && receiver == 0xc9))
            return std::nullopt;
        using namespace uart_detail;
        UartMotion out{};
        out.mode = payload[0];
        out.msg_id = payload[1];
        if (chassis) {
            out.chassis_time_raw = u32(payload + 2);
            out.chassis_time_us_raw = u32(payload + 6);
        }
        const auto* esc = payload + 2;
        const auto* battery = payload + 141;
        if (chassis) {
            const bool esc_first = plausible(payload + 48, payload + 84);
            const bool battery_first = plausible(payload + 58, payload + 48);
            if (esc_first == battery_first) return std::nullopt;
            esc = payload + (esc_first ? 48 : 58);
            battery = payload + (esc_first ? 84 : 48);
        }
        const auto* velocity = payload + (chassis ? 24 : 50);
        const auto* position = payload + (chassis ? 94 : 38);
        const auto* imu = payload + (chassis ? 106 : 74);
        const auto* status = payload + (chassis ? 130 : 110);
        const auto* attitude = payload + (chassis ? 134 : 98);
        for (unsigned i = 0; i < 4; ++i) {
            out.speed_raw[i] = bits<std::int16_t>(u16(esc + i * 2));
            out.angle_raw[i] = bits<std::int16_t>(u16(esc + 8 + i * 2));
            out.time_raw[i] = u32(esc + 16 + i * 4);
            out.status_raw[i] = esc[32 + i];
        }
        for (unsigned i = 0; i < 6; ++i)
            out.velocity_raw[i] = number(velocity + 4 * i);
        for (unsigned i = 0; i < 3; ++i) {
            out.position_raw[i] = number(position + 4 * i);
            out.accel_raw[i] = number(imu + 4 * i);
            out.gyro_raw[i] = number(imu + 12 + 4 * i);
            out.yaw_pitch_roll_raw[i] = number(attitude + 4 * i);
        }
        out.chassis_status_raw = u32(status);
        out.voltage_raw = u16(battery);
        out.temp_raw = bits<std::int16_t>(u16(battery + 2));
        out.current_raw = bits<std::int32_t>(u32(battery + 4));
        out.percent = battery[8];
        out.battery_status = battery[9];
        auto nonzero = [](std::uint8_t v) { return v != 0; };
        out.chassis_valid = chassis ? std::any_of(payload + 24, payload + 146, nonzero)
            : std::any_of(payload + 2, payload + 114, nonzero)
              || std::any_of(payload + 141, payload + 151, nonzero);
        return out;
    }
};

// Passive DUML v1 parser. No allocations, device access or command transmission.
// Feed in wire order. Avoid reentry from the callback. Reset on source changes.
class UartRx {
    std::array<std::uint8_t, 1023> data_{};
    std::size_t used_ = 0;
    std::uint64_t valid_ = 0, corrupt_ = 0;

    static unsigned crc(const std::uint8_t* p, std::size_t n, unsigned v, unsigned poly) {
        while (n--) {
            v ^= *p++;
            for (int i = 0; i < 8; ++i) v = (v >> 1) ^ ((v & 1) ? poly : 0);
        }
        return v;
    }

public:
    std::uint64_t valid() const { return valid_; }
    // Count complete frames with a good header and failed body CRC.
    std::uint64_t corrupt() const { return corrupt_; }
    std::size_t pending() const { return used_; }
    void reset() { used_ = valid_ = corrupt_ = 0; }

    template <class Callback> void feed(const std::uint8_t* data, std::size_t n, Callback&& emit) {
        while (n) {
            const auto count = std::min(n, data_.size() - used_);
            std::memcpy(data_.data() + used_, data, count);
            data += count;
            n -= count;
            used_ += count;
            std::size_t pos = 0;
            while (pos < used_) {
                const auto* p = data_.data() + pos;
                if (*p != 0x55) { ++pos; continue; }
                if (used_ - pos < 4) break;
                const auto field = uart_detail::u16(p + 1);
                const std::size_t size = field & 1023;
                if ((field >> 10) != 1 || size < 13 || crc(p, 4, 0x77, 0x8c)) {
                    ++pos;
                    continue;
                }
                if (used_ - pos < size) break;
                if (crc(p, size, 0x3692, 0x8408)) {
                    ++corrupt_;
                    ++pos;
                    continue;
                }
                ++valid_;
                emit(UartFrame{p[4], p[5], uart_detail::u16(p + 6), p[8], p[9], p[10],
                               p + 11, size - 13});
                pos += size;
            }
            used_ -= pos;
            if (pos && used_) std::memmove(data_.data(), data_.data() + pos, used_);
        }
    }
};
} // namespace s1
