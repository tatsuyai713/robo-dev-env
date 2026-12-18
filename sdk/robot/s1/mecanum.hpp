#pragma once

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <locale>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>

namespace s1 {
// Wheel order is FL, FR, RL, RR. Positive rotation propels each wheel forward.
using WheelRates = std::array<double, 4>;
using BodyRates = std::array<double, 3>;

// Body velocity commands use a circular translation envelope, independent of yaw.
// Peak wheel demand at 45 degrees plus maximum yaw is 48.71 rad/s.
inline constexpr double drive_speed_mps = 1.5;
inline constexpr double drive_yaw_rad_s = 1.5707963267948966;
inline constexpr double drive_wheel_rad_s = 49.;
inline BodyRates body_command(double x,double y,double w) {
    if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(w))
        throw std::invalid_argument("non-finite velocity");
    double scale=std::max(1.,std::hypot(x,y)/drive_speed_mps);
    return {x/scale,y/scale,std::clamp(w,-drive_yaw_rad_s,drive_yaw_rad_s)};
}

struct WheelSample {
    // Each optional is independently valid. Only a driver may supply raw ticks.
    std::array<std::optional<std::int64_t>, 4> encoder_ticks{};
    std::optional<std::int64_t> mono_ns;
};

// Read-only providers need no motor API. A timestamp identifies the acquisition
// of the entire sample in the local monotonic domain (nanoseconds).
struct EncoderReader {
    virtual ~EncoderReader() = default;
    virtual WheelSample read() = 0;
};

struct WheelIO : EncoderReader {
    ~WheelIO() override = default;
    virtual bool write(const WheelRates& rad_s) = 0;
    virtual void stop() noexcept = 0;
};

class Mecanum {
    double radius_, k_, limit_;

    template <std::size_t N>
    static void check(const std::array<double, N>& v) {
        for (double x : v)
            if (!std::isfinite(x)) throw std::invalid_argument("non-finite velocity");
    }

public:
    // Defaults from robomaster_description/urdf/{base,wheel}.urdf.xacro.
    // The rate cap is a calculator setting, not a measured hardware limit.
    explicit Mecanum(double radius_m = 0.05, double half_length_m = 0.1,
                     double half_width_m = 0.1, double max_rad_s = 20.0)
        : radius_(radius_m), k_(half_length_m + half_width_m), limit_(max_rad_s) {
        for (double v : {radius_, half_length_m, half_width_m, k_, limit_})
            if (!std::isfinite(v) || v <= 0) throw std::invalid_argument("invalid wheel geometry or limit");
    }

    WheelRates inverse(double vx, double vy, double wz) const {
        const auto yaw = k_ * wz;
        WheelRates w{(vx - vy - yaw) / radius_, (vx + vy + yaw) / radius_,
                     (vx + vy - yaw) / radius_, (vx - vy + yaw) / radius_};
        check(w);
        double peak = 0;
        for (double x : w) peak = std::max(peak, std::abs(x));
        if (peak > limit_)
            for (auto& x : w) x = x / peak * limit_;
        return w;
    }

    BodyRates forward(const WheelRates& w) const {
        check(w);
        const auto [fl, fr, rl, rr] = w;
        const double r = radius_ / 4;
        BodyRates body{r * (fl + fr + rl + rr), r * (-fl + fr + rl - rr),
                       r * (-fl + fr - rl + rr) / k_};
        check(body);
        return body;
    }

    WheelRates direct(const WheelRates& w) const {
        check(w);
        for (double x : w)
            if (std::abs(x) > limit_) throw std::invalid_argument("wheel rate exceeds limit");
        return w;
    }
};

// Preview only. There is no motor write path. Expiry is checked on every read.
class WheelPreview {
public:
    using Clock = std::chrono::steady_clock;
    static constexpr auto timeout = std::chrono::milliseconds(250);
    // Optional reader is borrowed and must outlive this preview.
    explicit WheelPreview(Mecanum model = Mecanum{}, EncoderReader* reader = nullptr)
        : model_(model), reader_(reader) {}

    void stop() noexcept {
        rates_ = {};
        mode_ = "stop";
        deadline_.reset();
        stale_ = false;
        error_ = nullptr;
    }

    std::string command(const std::string& line, Clock::time_point now = Clock::now()) {
        stop();
        if (line == "STOP") return json(now);
        std::istringstream in(line);
        in.imbue(std::locale::classic());
        std::string op;
        in >> op;
        WheelRates v{};
        const bool drive = op == "DRIVE";
        bool valid = drive || op == "WHEELS";
        for (std::size_t i = 0; valid && i < (drive ? 3u : 4u); ++i)
            valid = bool(in >> v[i]) && (in.eof() || in.peek() == ' ');
        std::string extra;
        if (!valid || (in >> extra)) {
            error_ = "invalid command";
        } else {
            try {
                rates_ = drive ? model_.inverse(v[0], v[1], v[2]) : model_.direct(v);
                mode_ = drive ? "drive" : "wheels";
                deadline_ = now + timeout;
            } catch (const std::invalid_argument&) {
                error_ = "invalid velocity or limit";
            }
        }
        return json(now);
    }

    std::string json(Clock::time_point now = Clock::now()) {
        if (deadline_ && now >= *deadline_) {
            stop();
            stale_ = true;
        }
        auto raw = reader_ ? reader_->read() : WheelSample{};
        if (!raw.mono_ns || *raw.mono_ns < 0) raw = {};
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out << std::setprecision(15)
            << "{\"backend\":\"calculator\",\"applied\":false,\"mode\":\"" << mode_
            << "\",\"rad_s\":[" << rates_[0] << ',' << rates_[1] << ',' << rates_[2] << ',' << rates_[3]
            << "],\"encoder_ticks\":[";
        for (std::size_t i = 0; i < raw.encoder_ticks.size(); ++i) {
            if (i) out << ',';
            if (raw.encoder_ticks[i]) out << *raw.encoder_ticks[i];
            else out << "null";
        }
        out << "],\"encoder_mono_ns\":";
        if (raw.mono_ns) out << *raw.mono_ns;
        else out << "null";
        out << ",\"deadline_ms\":" << timeout.count() << ",\"stale\":" << (stale_ ? "true" : "false") << ",\"error\":";
        if (error_) out << '"' << error_ << '"';
        else out << "null";
        return out.str() + "}";
    }

private:
    Mecanum model_;
    EncoderReader* reader_;
    WheelRates rates_{};
    std::optional<Clock::time_point> deadline_;
    const char* mode_ = "stop";
    const char* error_ = nullptr;
    bool stale_ = false;
};
} // namespace s1
