#pragma once
// Command rules of the bridge itself, independent of sockets and ROS so they
// can be tested with a fake clock. robotd stays authoritative: it clamps,
// expires velocity after its deadman (500 ms by default) and refuses intents on
// its own. This layer keeps bad, blind or conflicting requests from reaching it.
//
// Motion state machine (all of it lives in Gate; every transition is unit tested):
//
//   condition   robotd's state as last seen: NoState (no valid robot.state yet),
//               Stale (none for state_timeout), SafetyUnknown (frame without
//               fallen/limp/picked_up), PickedUp, Fallen, Limp. Any of them
//               blocks motion, head, mouth, skills and cmd_enable true, and sends
//               one zero move if the robot was moving.
//   Disabled    latched by cmd_enable false; only cmd_enable true leaves it.
//   HoldOff     the condition cleared less than holdoff ago. A flap (a condition
//               that comes back) restarts the hold-off from zero.
//   Rearm       hold-off over (or enable true), waiting for a deliberate restart:
//               a zero cmd_vel, or a cmd_vel after at least kWatchdogNs of
//               silence. A node that keeps publishing the same non-zero velocity
//               never satisfies either, so it cannot restart the robot by itself.
//   None        armed: cmd_vel is clamped, rate limited and forwarded.
//
// While anything blocks motion, a zero cmd_vel is absorbed (not forwarded, not
// counted as rejected): zero is always safe, and it is how a cooperating node
// re-arms the moment the bridge reaches Rearm.
#include <cmath>
#include <cstdint>
#include <string_view>

namespace duck_bridge {

struct Limits {
    // Command ranges of the trained walking policy.
    double vx = 0.4, vy = 0.3, wz = 1.0;
};

// Head joint ranges of the Microduck MJCF (robot_walk.xml): neck_pitch, head_pitch,
// head_yaw, head_roll in radians. robotd itself only clamps to the actuator's travel
// (±pi), so the bridge holds requests inside the joints' own ranges.
struct HeadRange { double lo, hi; };
constexpr HeadRange kHeadRanges[4] = {
    {-1.5707963267948966, 1.0471975511965976},
    {-1.5707963267949108, 1.5707963267948823},
    {-2.967059728390409, 2.9670597283903115},
    {-0.4363323129985753, 0.4363323129985895},
};

struct Config {
    Limits limits;
    // Motion needs a robot.state younger than this. 200 ms is ten frames at the
    // 50 Hz subscription: robotd's loop jitter never comes near it, and a stall
    // is caught (plus at most one 50 ms control tick) before robotd's 500 ms deadman.
    std::int64_t state_timeout_ns = 200'000'000;
    // Time a blocking condition must stay clear before motion may be re-armed.
    // robotd resumes its own policy 80 ms after a pick-up ends (300 ms minimum
    // pause) and stands a fallen robot up over about 1 s after its limp-fall; 2 s
    // lets that finish at zero velocity and outlasts robotd's measured false
    // resumes mid-carry (design §2.4.2), so a flapping detector never releases motion.
    std::int64_t holdoff_ns = 2'000'000'000;
};

enum class Verdict {
    Forward,     // send to robotd
    Coalesce,    // newer than the rate limit: keep as pending, send later
    Absorbed,    // a zero cmd_vel while motion is blocked: nothing to send, not an error
    Rejected,    // invalid or not allowed; counted and logged
};

enum class Reason {
    None, NonFinite, BadShape, Blocked, OtherSource, NotAllowed, Disconnected, NeedsRearm,
};

inline const char* reason_text(Reason r) {
    switch (r) {
        case Reason::None: return "";
        case Reason::NonFinite: return "non-finite value";
        case Reason::BadShape: return "wrong number of values";
        case Reason::Blocked: return "motion blocked (see status.motion_blocked)";
        case Reason::OtherSource: return "another cmd_vel source holds the robot";
        case Reason::NotAllowed: return "skill not in allow-list";
        case Reason::Disconnected: return "robotd not connected";
        case Reason::NeedsRearm: return "after a stop, send a zero cmd_vel (or pause 300 ms) before moving again";
    }
    return "";
}

// Why motion is not forwarded right now; None means armed.
enum class Block { None, NoState, Stale, SafetyUnknown, PickedUp, Fallen, Limp, Disabled, HoldOff, Rearm };

inline const char* block_text(Block b) {
    switch (b) {
        case Block::None: return nullptr;
        case Block::NoState: return "no_state";
        case Block::Stale: return "stale_state";
        case Block::SafetyUnknown: return "safety_unknown";
        case Block::PickedUp: return "picked_up";
        case Block::Fallen: return "fallen";
        case Block::Limp: return "limp";
        case Block::Disabled: return "disabled";
        case Block::HoldOff: return "hold_off";
        case Block::Rearm: return "rearm";
    }
    return nullptr;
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
    static constexpr std::int64_t kRetryNs = 20'000'000;        // a zero move that did not go out

    explicit Gate(Config config = {}) : config_(config) {}
    explicit Gate(Limits limits) { config_.limits = limits; }

    const Config& config() const { return config_; }

    // Every valid robot.state frame. has_safety is false when the frame lacked
    // fallen, limp or picked_up: the bridge then knows nothing about them.
    void on_state(bool has_safety, bool fallen, bool limp, bool picked_up, std::int64_t now) {
        have_state_ = true;
        last_state_ = now;
        safety_known_ = has_safety;
        fallen_ = fallen;
        limp_ = limp;
        picked_up_ = picked_up;
        refresh(now);
    }

    // The current reason motion is not forwarded, None when armed.
    Block block(std::int64_t now) {
        refresh(now);
        return current(now);
    }
    // The robot-side condition only (no latch, hold-off or re-arm).
    Block condition(std::int64_t now) const {
        if (!have_state_) return Block::NoState;
        if (now - last_state_ > config_.state_timeout_ns) return Block::Stale;
        if (!safety_known_) return Block::SafetyUnknown;
        if (picked_up_) return Block::PickedUp;
        if (fallen_) return Block::Fallen;
        if (limp_) return Block::Limp;
        return Block::None;
    }

    Decision on_cmd_vel(int source, double vx, double vy, double wz, std::int64_t now) {
        Decision d;
        if (!std::isfinite(vx) || !std::isfinite(vy) || !std::isfinite(wz)) {
            return reject(d, Reason::NonFinite);
        }
        const bool zero = vx == 0 && vy == 0 && wz == 0;
        const std::int64_t silence = last_any_cmd_ ? now - last_any_cmd_ : INT64_MAX;
        last_any_cmd_ = now;
        if (holder_ >= 0 && holder_ != source && now - last_cmd_ < kWatchdogNs) {
            return reject(d, Reason::OtherSource);
        }
        refresh(now);
        const Block b = current(now);
        if (b == Block::Rearm && (zero || silence >= kWatchdogNs)) {
            motion_armed_ = true;  // a deliberate restart: a zero, or a new stream after a pause
        } else if (b != Block::None) {
            if (zero) { d.verdict = Verdict::Absorbed; return d; }
            return reject(d, b == Block::Rearm ? Reason::NeedsRearm : Reason::Blocked);
        }
        d.twist = {clamp(vx, config_.limits.vx, d.clamped), clamp(vy, config_.limits.vy, d.clamped),
                   clamp(wz, config_.limits.wz, d.clamped)};
        holder_ = source;
        last_cmd_ = now;
        watch_ = true;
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
        if (!moving_) zero_owed_ = false;
        ++relayed_;
    }
    // A move could not be written. A zero that was owed stays owed and is retried.
    void send_failed(const Twist& t) {
        if (t.vx == 0 && t.vy == 0 && t.wz == 0) zero_owed_ = true;
        ++rejected_;
    }
    // A non-velocity intent was written to robotd.
    void relayed_one() { ++relayed_; }

    // A coalesced command that is due now, if any.
    bool due(std::int64_t now, Twist& out) {
        // A queued move may outlive its state or its publisher.
        if (!has_pending_) return false;
        refresh(now);
        if (now - last_cmd_ >= kWatchdogNs) return false;
        if (!has_pending_ || now - last_sent_ < kMinIntervalNs) return false;
        out = pending_;
        return true;
    }

    // Periodic check from the control thread. True when one zero move must be sent
    // now: kWatchdogNs without cmd_vel (once), motion just became blocked (a stale
    // state stream is only noticed here), or an earlier zero failed to go out
    // (retried every kRetryNs until it does).
    bool tick(std::int64_t now) {
        refresh(now);
        if (stop_now_) {
            stop_now_ = false;
            zero_owed_ = true;
        }
        if (watch_ && now - last_cmd_ >= kWatchdogNs) {
            watch_ = false;
            holder_ = -1;
            has_pending_ = false;
            ++watchdog_stops_;
            zero_owed_ = true;
        }
        if (zero_owed_ && now - last_zero_try_ >= kRetryNs) {
            last_zero_try_ = now;
            return true;
        }
        return false;
    }

    // Head targets are limited to the joints' ranges (clamped is set when one was).
    Decision on_head(double* values, std::size_t count, std::int64_t now) {
        Decision d;
        if (count != 4) return reject(d, Reason::BadShape);
        for (std::size_t i = 0; i < count; ++i)
            if (!std::isfinite(values[i])) return reject(d, Reason::NonFinite);
        refresh(now);
        if (condition(now) != Block::None) return reject(d, Reason::Blocked);
        for (std::size_t i = 0; i < count; ++i) {
            const double v = values[i] < kHeadRanges[i].lo ? kHeadRanges[i].lo
                           : values[i] > kHeadRanges[i].hi ? kHeadRanges[i].hi : values[i];
            d.clamped = d.clamped || v != values[i];
            values[i] = v == 0 ? 0.0 : v;
        }
        d.verdict = Verdict::Forward;
        return d;
    }

    Decision on_mouth(double open, double& clamped, std::int64_t now) {
        Decision d;
        if (!std::isfinite(open)) return reject(d, Reason::NonFinite);
        refresh(now);
        if (condition(now) != Block::None) return reject(d, Reason::Blocked);
        clamped = open < 0 ? 0 : open > 1 ? 1 : open;
        d.clamped = clamped != open;
        d.verdict = Verdict::Forward;
        return d;
    }

    // Skills move the whole robot: held while a condition holds and during the hold-off.
    Decision on_skill(bool allowed, std::int64_t now) {
        Decision d;
        if (!allowed) return reject(d, Reason::NotAllowed);
        refresh(now);
        const Block b = current(now);
        if (condition(now) != Block::None || b == Block::HoldOff) return reject(d, Reason::Blocked);
        d.verdict = Verdict::Forward;
        return d;
    }

    // cmd_enable. false always goes to robotd, preceded by a zero move (zero_first),
    // and latches Disabled. true is relayed only while robotd reports a fresh state
    // with no blocking condition; it ends Disabled and leaves motion waiting for a
    // re-arm (Rearm), so a node still streaming a velocity does not walk off at once.
    Decision on_enable(bool on, std::int64_t now, bool& zero_first) {
        Decision d;
        zero_first = false;
        refresh(now);
        if (!on) {
            zero_first = true;
            disabled_ = true;
            motion_armed_ = false;
            watch_ = false;
            holder_ = -1;
            has_pending_ = false;
            d.verdict = Verdict::Forward;
            return d;
        }
        if (condition(now) != Block::None) return reject(d, Reason::Blocked);
        if (disabled_) {  // a repeated enable on an enabled robot changes nothing
            disabled_ = false;
            motion_armed_ = false;
        }
        d.verdict = Verdict::Forward;
        return d;
    }

    void count_rejected() { ++rejected_; }
    void state_disconnected(std::int64_t now) {
        have_state_ = false;
        refresh(now);  // drop queued commands and stop through the surviving control link
    }
    void disconnected() {
        have_state_ = false;
        was_blocked_ = true;
        // Nothing reaches a disconnected robotd. Its deadman stops the robot.
        watch_ = false;
        holder_ = -1;
        has_pending_ = false;
        moving_ = false;
        sent_ = false;
        zero_owed_ = false;
        stop_now_ = false;
        motion_armed_ = false;  // a reconnect starts from Rearm, after the hold-off
    }

    int holder() const { return holder_; }
    std::int64_t last_cmd() const { return last_cmd_; }
    std::uint64_t relayed() const { return relayed_; }
    std::uint64_t rejected() const { return rejected_; }
    std::uint64_t watchdog_stops() const { return watchdog_stops_; }
    std::uint64_t safety_stops() const { return safety_stops_; }
    bool moving() const { return moving_; }
    bool busy() const { return holder_ >= 0 || has_pending_ || zero_owed_ || moving_; }

private:
    // Tracks condition edges. Entering a condition disarms motion (and owes a zero
    // when moving); leaving one starts the hold-off.
    void refresh(std::int64_t now) {
        const Block c = condition(now);
        const bool blocked = c != Block::None;
        if (blocked && !was_blocked_) {
            motion_armed_ = false;
            watch_ = false;
            holder_ = -1;
            has_pending_ = false;
            ++safety_stops_;
            if (moving_) stop_now_ = true;
        } else if (!blocked && was_blocked_) {
            clear_since_ = now;
        }
        was_blocked_ = blocked;
    }
    Block current(std::int64_t now) const {
        const Block c = condition(now);
        if (c != Block::None) return c;
        if (disabled_) return Block::Disabled;
        if (motion_armed_) return Block::None;
        if (now - clear_since_ < config_.holdoff_ns) return Block::HoldOff;
        return Block::Rearm;
    }
    double clamp(double v, double limit, bool& clamped) {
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

    Config config_;
    // robotd state
    bool have_state_ = false, safety_known_ = false, fallen_ = false, limp_ = false, picked_up_ = false;
    std::int64_t last_state_ = 0;
    // motion state machine
    bool was_blocked_ = true;        // NoState at start
    bool disabled_ = false;
    bool motion_armed_ = false;
    std::int64_t clear_since_ = 0;
    // velocity stream
    int holder_ = -1;
    std::int64_t last_cmd_ = 0, last_sent_ = 0, last_any_cmd_ = 0, last_zero_try_ = INT64_MIN / 2;
    bool watch_ = false, sent_ = false, moving_ = false, has_pending_ = false;
    bool stop_now_ = false, zero_owed_ = false;
    Twist pending_{};
    std::uint64_t relayed_ = 0, rejected_ = 0, watchdog_stops_ = 0, safety_stops_ = 0;
};

}  // namespace duck_bridge
