#pragma once
// Command rules of the bridge itself, independent of sockets and ROS so they
// can be tested with a fake clock. robotd stays authoritative: it clamps,
// expires velocity after 500 ms and refuses intents on its own. This layer
// only keeps bad or conflicting requests from reaching it at all.
#include <cmath>
#include <cstdint>
#include <string_view>

namespace duck_bridge {

struct Limits {
    // Command ranges of the trained walking policy.
    double vx = 0.4, vy = 0.3, wz = 1.0;
};

enum class Verdict {
    Forward,     // send to robotd
    Coalesce,    // newer than the rate limit: keep as pending, send later
    Rejected,    // invalid or not allowed; counted and logged
};

enum class Reason {
    None, NonFinite, BadShape, Blocked, OtherSource, NotAllowed, Disconnected,
};

inline const char* reason_text(Reason r) {
    switch (r) {
        case Reason::None: return "";
        case Reason::NonFinite: return "non-finite value";
        case Reason::BadShape: return "wrong number of values";
        case Reason::Blocked: return "motion blocked by robot safety";
        case Reason::OtherSource: return "another cmd_vel source holds the robot";
        case Reason::NotAllowed: return "skill not in allow-list";
        case Reason::Disconnected: return "robotd not connected";
    }
    return "";
}

struct Twist { double vx = 0, vy = 0, wz = 0; };

struct Decision {
    Verdict verdict = Verdict::Rejected;
    Reason reason = Reason::None;
    Twist twist{};
    bool clamped = false;
};

// Velocity sources. A source is the topic a command arrived on; LWRCL does not
// expose the publisher GID, so two nodes publishing on the same topic are only
// detected by publisher count (see Bridge::check_publishers).
enum Source : int { kCmdVel = 0, kSdkCmdVel = 1, kSources = 2 };
inline const char* source_topic(int source) {
    return source == kSdkCmdVel ? "microduck/sdk/cmd_vel" : "microduck/cmd_vel";
}

class Gate {
public:
    static constexpr std::int64_t kWatchdogNs = 300'000'000;
    static constexpr std::int64_t kMinIntervalNs = 10'000'000;  // at most 100 Hz to robotd

    explicit Gate(Limits limits = {}) : limits_(limits) {}

    // robotd's own safety state, from every robot.state frame. Returns true
    // when motion just became blocked while a non-zero velocity was active:
    // the caller must send one zero move right away.
    bool on_safety(bool fallen, bool limp, bool picked_up) {
        const char* reason = picked_up ? "picked_up" : fallen ? "fallen" : limp ? "limp" : nullptr;
        const bool was = blocked_ != nullptr;
        blocked_ = reason;
        if (reason && !was && moving_) {
            moving_ = false;
            armed_ = false;
            holder_ = -1;
            has_pending_ = false;
            return true;
        }
        return false;
    }
    const char* blocked() const { return blocked_; }

    Decision on_cmd_vel(int source, double vx, double vy, double wz, std::int64_t now) {
        Decision d;
        if (!std::isfinite(vx) || !std::isfinite(vy) || !std::isfinite(wz)) {
            return reject(d, Reason::NonFinite);
        }
        if (holder_ >= 0 && holder_ != source && now - last_cmd_ < kWatchdogNs) {
            return reject(d, Reason::OtherSource);
        }
        if (blocked_) return reject(d, Reason::Blocked);
        d.twist = {clamp(vx, limits_.vx, d.clamped), clamp(vy, limits_.vy, d.clamped),
                   clamp(wz, limits_.wz, d.clamped)};
        holder_ = source;
        last_cmd_ = now;
        armed_ = true;
        if (sent_ && now - last_sent_ < kMinIntervalNs) {
            pending_ = d.twist;
            has_pending_ = true;
            d.verdict = Verdict::Coalesce;
            return d;
        }
        d.verdict = Verdict::Forward;
        return d;
    }

    // The caller wrote this move to robotd.
    void sent(const Twist& t, std::int64_t now) {
        sent_ = true;
        last_sent_ = now;
        has_pending_ = false;
        moving_ = t.vx != 0 || t.vy != 0 || t.wz != 0;
        ++relayed_;
    }
    // A non-velocity intent was written to robotd.
    void relayed_one() { ++relayed_; }

    // A coalesced command that is due now, if any.
    bool due(std::int64_t now, Twist& out) const {
        if (!has_pending_ || now - last_sent_ < kMinIntervalNs) return false;
        out = pending_;
        return true;
    }

    // Periodic check. True exactly once after kWatchdogNs without cmd_vel:
    // the caller sends one zero move and then stays silent.
    bool watchdog(std::int64_t now) {
        if (!armed_ || now - last_cmd_ < kWatchdogNs) return false;
        armed_ = false;
        holder_ = -1;
        has_pending_ = false;
        ++watchdog_stops_;
        return true;
    }

    Decision on_head(const double* values, std::size_t count) {
        Decision d;
        if (count != 4) return reject(d, Reason::BadShape);
        for (std::size_t i = 0; i < count; ++i)
            if (!std::isfinite(values[i])) return reject(d, Reason::NonFinite);
        if (blocked_) return reject(d, Reason::Blocked);
        d.verdict = Verdict::Forward;
        return d;
    }

    Decision on_mouth(double open, double& clamped) {
        Decision d;
        if (!std::isfinite(open)) return reject(d, Reason::NonFinite);
        if (blocked_) return reject(d, Reason::Blocked);
        clamped = open < 0 ? 0 : open > 1 ? 1 : open;
        d.clamped = clamped != open;
        d.verdict = Verdict::Forward;
        return d;
    }

    Decision on_skill(bool allowed) {
        Decision d;
        if (!allowed) return reject(d, Reason::NotAllowed);
        if (blocked_) return reject(d, Reason::Blocked);
        d.verdict = Verdict::Forward;
        return d;
    }

    // Enable is always forwarded: robotd decides whether it is possible.
    // Disabling is preceded by a zero move (returned true).
    bool on_enable(bool on) {
        if (!on) {
            armed_ = false;
            holder_ = -1;
            has_pending_ = false;
            return true;
        }
        return false;
    }

    void count_rejected() { ++rejected_; }
    void disconnected() {
        // Nothing reaches a disconnected robotd. Its deadman stops the robot.
        armed_ = false;
        holder_ = -1;
        has_pending_ = false;
        moving_ = false;
        sent_ = false;
    }

    int holder() const { return holder_; }
    std::int64_t last_cmd() const { return last_cmd_; }
    std::uint64_t relayed() const { return relayed_; }
    std::uint64_t rejected() const { return rejected_; }
    std::uint64_t watchdog_stops() const { return watchdog_stops_; }
    bool moving() const { return moving_; }

private:
    static double clamp(double v, double limit, bool& clamped) {
        if (v > limit) { clamped = true; return limit; }
        if (v < -limit) { clamped = true; return -limit; }
        return v == 0 ? 0.0 : v;  // no negative zero on the wire
    }
    Decision& reject(Decision& d, Reason reason) {
        d.verdict = Verdict::Rejected;
        d.reason = reason;
        ++rejected_;
        return d;
    }

    Limits limits_;
    const char* blocked_ = nullptr;
    int holder_ = -1;
    std::int64_t last_cmd_ = 0, last_sent_ = 0;
    bool armed_ = false, sent_ = false, moving_ = false, has_pending_ = false;
    Twist pending_{};
    std::uint64_t relayed_ = 0, rejected_ = 0, watchdog_stops_ = 0;
};

}  // namespace duck_bridge
