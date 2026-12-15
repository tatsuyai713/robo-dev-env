#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <chrono>
#include <cstdint>
#include <stdexcept>
#include <string>

namespace microduck::io {
using Joints = std::array<double, 15>;
using Vec = std::array<double, 3>;
using Quat = std::array<double, 4>;
using Block = std::array<uint8_t, 12>;
inline constexpr std::array<uint8_t, 15> ids{20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14};
inline constexpr std::array<const char *, 15> names{
    "left_hip_yaw",  "left_hip_roll",  "left_hip_pitch",  "left_knee",  "left_ankle",
    "neck_pitch",    "head_pitch",     "head_yaw",        "head_roll",  "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle"};
inline constexpr Joints home{0, -.0873, -.4579, -.0049, .453,  .3491, .3491, 0,
                             0, 0,      0,      .0873,  .4579, .0049, -.453};
inline constexpr double pi = 3.141592653589793;
inline int64_t now() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}
inline void require(bool ok, const std::string &why) {
    if (!ok)
        throw std::runtime_error(why);
}
struct Sample {
    Joints q{}, dq{}, ma{}, temperature{}, voltage{};
    Vec gyro{}, gravity{0, 0, -1};
    Quat quat{1, 0, 0, 0};
    bool ready = false;
};
inline uint16_t le16(const uint8_t *b) { return b[0] | uint16_t(b[1]) << 8; }
inline int32_t le32(const uint8_t *b) { return int32_t(le16(b) | uint32_t(le16(b + 2)) << 16); }
inline void servo(Sample &s, size_t i, const Block &b) {
    s.ma.at(i) = std::abs(int(int16_t(le16(&b[2]))));
    s.dq[i] = le32(&b[4]) * .229 * 2 * pi / 60;
    s.q[i] = le32(&b[8]) * 2 * pi / 4096 - pi;
}
inline double half(uint16_t b) {
    int exponent = (b >> 10) & 31, fraction = b & 1023;
    require(exponent != 31, "non-finite IMU");
    return (b & 32768 ? -1 : 1) *
           std::ldexp(exponent ? 1024 + fraction : fraction, exponent ? exponent - 25 : -24);
}
// SFLP board v2. See pinned duck-control/src/imu.rs. Scalar-first quaternion.
class Imu {
    bool beta;
    int valid = 0, stale = 0;
    Block previous{};
    Vec gyro1{}, gyro2{}, g1{0, 0, -1}, g2{0, 0, -1};
    static Vec median(Vec v, Vec &a, Vec &b) {
        Vec out{};
        for (int i = 0; i < 3; i++)
            out[i] = std::clamp(v[i], std::min(a[i], b[i]), std::max(a[i], b[i]));
        a = b;
        b = v;
        return out;
    }

  public:
    explicit Imu(bool flat) : beta(flat) {}
    void decode(Sample &s, const Block &b) {
        stale = previous == b ? stale + 1 : 0;
        previous = b;
        require(stale < 25, "IMU frozen");
        Vec r{};
        for (int i = 0; i < 3; i++)
            r[i] = int16_t(le16(&b[2 * i])) * .0175 * pi / 180;
        s.gyro = median(beta ? r : Vec{r[2], r[1], -r[0]}, gyro1, gyro2);
        if (std::all_of(b.begin() + 6, b.end(), [](auto x) { return !x; })) {
            valid = 0;
            s.ready = false;
            return;
        }
        double x = half(le16(&b[6])), y = half(le16(&b[8])), z = half(le16(&b[10]));
        double sum = x * x + y * y + z * z;
        require(sum <= 1.02, "invalid IMU quaternion");
        double w = std::sqrt(std::max(0., 1 - sum));
        s.quat = beta ? Quat{w, x, y, z} : Quat{w + y, x + z, y - w, z - x};
        double norm = 0;
        for (auto v : s.quat)
            norm += v * v;
        for (auto &v : s.quat)
            v /= std::sqrt(norm);
        auto [a, i, j, k] = s.quat;
        s.gravity = median({2 * (a * j - i * k), -2 * (a * i + j * k), 2 * (i * i + j * j) - 1}, g1, g2);
        if (valid < 25)
            ++valid;
        s.ready = valid == 25;
    }
};
struct JointIO {
    virtual ~JointIO() = default;
    virtual Sample read() = 0;
    virtual void write(const Joints &) = 0;
    virtual void stop() = 0;
};
class Mock final : public JointIO {
    Sample s;
    Joints target = home;

  public:
    Mock() {
        s.q = home;
        s.ready = true;
        s.voltage.fill(7.4);
        s.temperature.fill(27);
    }
    Sample read() override {
        for (int i = 0; i < 15; i++) {
            s.dq[i] = std::clamp((target[i] - s.q[i]) * 25., -2., 2.);
            s.q[i] += .02 * s.dq[i];
        }
        return s;
    }
    void write(const Joints &goal) override { target = goal; }
    void stop() override { target = s.q; }
};
// Mechanical envelope from the pinned MJCF in degrees. The hardware bench
// mode additionally limits displacement from the initial measured pose.
inline void validate(const Joints &q) {
    constexpr Joints lo{-25, -22, -90, -90, -90, -90, -90, -170, -25, -5, -30, -22, -90, -90, -90};
    constexpr Joints hi{30, 22, 90, 90, 90, 60, 90, 170, 25, 30, 25, 22, 90, 90, 90};
    for (int i = 0; i < 15; i++)
        require(std::isfinite(q[i]) && q[i] >= lo[i] * pi / 180 - .001 && q[i] <= hi[i] * pi / 180 + .001,
                std::string("joint limit: ") + names[i]);
}
inline void check_sensors(const Sample &s) {
    validate(s.q);
    require(s.ready && s.gravity[2] < -.75, "IMU not ready or tilted");
    for (int i = 0; i < 15; i++) {
        require(s.temperature[i] >= 0 && s.temperature[i] < 55 && s.voltage[i] >= 6.6 &&
                    s.voltage[i] <= 8.5 && s.ma[i] < 900,
                "temperature, voltage or current fault");
    }
}
} // namespace microduck::io
