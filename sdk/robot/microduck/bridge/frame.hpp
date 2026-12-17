#pragma once
// robotd NDJSON frames without a DOM. One pass over each line, no heap
// allocation: keys are compared in place, numbers use std::from_chars and the
// few strings the bridge needs are copied into fixed buffers. Unknown fields
// (skeleton, frames, impact_guard, ...) are skipped, so newer robotd versions
// keep working. Everything here is independent of ROS for unit tests.
#include <array>
#include <charconv>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string_view>

namespace duck_bridge {

constexpr std::size_t kJoints = 15;
// duck-ipc-proto JOINT_NAMES, the index order of every per-joint vector.
inline constexpr const char* kJointNames[kJoints] = {
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle"};

template <std::size_t N>
struct Text {
    char data[N]{};
    std::size_t size = 0;
    void clear() { size = 0; data[0] = 0; }
    std::string_view view() const { return {data, size}; }
    bool operator==(std::string_view other) const { return view() == other; }
    void assign(std::string_view value) {
        size = value.size() < N - 1 ? value.size() : N - 1;
        std::memcpy(data, value.data(), size);
        data[size] = 0;
    }
    void append(std::string_view value) {
        const std::size_t room = N - 1 - size;
        const std::size_t n = value.size() < room ? value.size() : room;
        std::memcpy(data + size, value.data(), n);
        size += n;
        data[size] = 0;
    }
};

// The fields of duck-ipc-proto RobotState the bridge maps to ROS messages.
struct State {
    double t = 0;
    std::uint64_t t_ns = 0;
    std::array<double, kJoints> joints{}, targets{}, velocities{}, currents_ma{};
    bool has_joints = false, has_targets = false, has_velocities = false, has_currents = false;
    bool has_odom = false, has_imu = false, has_move = false, has_safety = false;
    std::array<double, 3> odom_position{};
    double odom_yaw = 0;
    std::array<double, 3> gyro{};
    std::array<double, 4> quat{};  // w x y z
    std::array<double, 3> requested{}, applied{};
    Text<64> source;
    Text<160> limited_by;  // comma separated
    std::array<double, 4> head{};
    Text<32> policy;
    bool fallen = false, limp = false, picked_up = false;
    bool has_picked_up = false;  // absent from a robotd without the pick-up detector
    int gain = -1;  // absent or null
    std::array<double, 3> gravity{};
    double loop_hz = 0;
    std::uint64_t missed = 0;
};

enum class Kind { State, Reply, Notification, Invalid };

struct Frame {
    Kind kind = Kind::Invalid;
    std::string_view params;   // raw robot.state params object, as robotd wrote it
    std::string_view result;   // raw reply result or error value
    std::int64_t id = -1;
    bool error = false;
    const char* why = "";      // reason when kind == Invalid
};

namespace detail {

class Scanner {
public:
    Scanner(const char* begin, const char* end) : p_(begin), end_(end) {}
    bool ok() const { return ok_; }
    const char* where() const { return p_; }
    const char* why() const { return why_; }
    void fail(const char* why) {
        if (ok_) why_ = why;
        ok_ = false;
        p_ = end_;
    }

    void ws() {
        while (p_ < end_ && (*p_ == ' ' || *p_ == '\t' || *p_ == '\n' || *p_ == '\r')) ++p_;
    }
    bool peek(char c) {
        ws();
        return p_ < end_ && *p_ == c;
    }
    bool eat(char c) {
        if (!peek(c)) return false;
        ++p_;
        return true;
    }
    void expect(char c) {
        if (!eat(c)) fail("malformed JSON");
    }

    // Iterates the members of an object: for (key; next_key(key);) {...}
    bool begin_object() {
        if (!eat('{')) { fail("expected object"); return false; }
        first_ = true;
        return true;
    }
    bool next_key(std::string_view& key, bool& first) {
        if (!ok_) return false;
        if (eat('}')) return false;
        if (!first) expect(',');
        first = false;
        if (!raw_string(key)) return false;
        expect(':');
        return ok_;
    }
    bool begin_array() {
        if (!eat('[')) { fail("expected array"); return false; }
        return true;
    }
    bool next_item(bool& first) {
        if (!ok_) return false;
        if (eat(']')) return false;
        if (!first) expect(',');
        first = false;
        return ok_;
    }

    // A string without its quotes. Escapes stay encoded; keys never use them.
    bool raw_string(std::string_view& out) {
        ws();
        if (p_ >= end_ || *p_ != '"') { fail("expected string"); return false; }
        const char* start = ++p_;
        while (p_ < end_ && *p_ != '"') {
            if (*p_ == '\\') ++p_;
            else if (static_cast<unsigned char>(*p_) < 0x20) { fail("control character in string"); return false; }
            ++p_;
        }
        if (p_ >= end_) { fail("unterminated string"); return false; }
        out = std::string_view(start, static_cast<std::size_t>(p_ - start));
        ++p_;
        return true;
    }

    template <std::size_t N>
    void text(Text<N>& out) {
        std::string_view raw;
        if (!raw_string(raw)) return;
        out.clear();
        decode_into(raw, out);
    }
    template <std::size_t N>
    static void decode_into(std::string_view raw, Text<N>& out) {
        for (std::size_t i = 0; i < raw.size(); ++i) {
            char c = raw[i];
            if (c == '\\' && i + 1 < raw.size()) {
                const char e = raw[++i];
                switch (e) {
                    case 'n': c = '\n'; break;
                    case 't': c = '\t'; break;
                    case 'r': c = '\r'; break;
                    case 'b': c = '\b'; break;
                    case 'f': c = '\f'; break;
                    case 'u': c = '?'; i += 4; break;  // never in robotd's identifiers
                    default: c = e;
                }
            }
            out.append(std::string_view(&c, 1));
        }
    }

    double number() {
        ws();
        const char* start = p_;
        while (p_ < end_ && (std::strchr("+-0123456789.eE", *p_) != nullptr) && *p_) ++p_;
        double value = 0;
        if (start == p_) { fail("expected number"); return 0; }
        auto [ptr, ec] = std::from_chars(start, p_, value);
        if (ec != std::errc() || ptr != p_) { fail("invalid number"); return 0; }
        return value;
    }
    std::uint64_t unsigned_number() {
        ws();
        const char* start = p_;
        while (p_ < end_ && *p_ >= '0' && *p_ <= '9') ++p_;
        std::uint64_t value = 0;
        auto [ptr, ec] = std::from_chars(start, p_, value);
        if (start == p_ || ec != std::errc() || ptr != p_) fail("expected unsigned integer");
        if (peek('.') || peek('e') || peek('E')) { // a float where an integer belongs
            fail("expected unsigned integer");
        }
        return value;
    }
    bool boolean() {
        ws();
        if (end_ - p_ >= 4 && std::memcmp(p_, "true", 4) == 0) { p_ += 4; return true; }
        if (end_ - p_ >= 5 && std::memcmp(p_, "false", 5) == 0) { p_ += 5; return false; }
        fail("expected boolean");
        return false;
    }
    bool null() {
        ws();
        if (end_ - p_ >= 4 && std::memcmp(p_, "null", 4) == 0) { p_ += 4; return true; }
        return false;
    }

    // Fills exactly N finite numbers. Returns the element count, or -1.
    template <std::size_t N>
    int vector(std::array<double, N>& out, bool allow_empty) {
        if (!begin_array()) return -1;
        std::size_t n = 0;
        bool first = true;
        while (next_item(first)) {
            if (n >= N) { fail("too many vector elements"); return -1; }
            ws();
            if (p_ < end_ && (*p_ == 't' || *p_ == 'f' || *p_ == '"' || *p_ == 'n' || *p_ == '[' || *p_ == '{')) {
                fail("non-numeric vector element");
                return -1;
            }
            const double v = number();
            if (!std::isfinite(v)) { fail("non-finite vector element"); return -1; }
            out[n++] = v;
        }
        if (!ok_) return -1;
        if (n == 0 && allow_empty) return 0;
        if (n != N) { fail("wrong vector length"); return -1; }
        return static_cast<int>(n);
    }

    // Skips any JSON value. Returns its raw extent.
    std::string_view skip() {
        ws();
        const char* start = p_;
        if (p_ >= end_) { fail("expected value"); return {}; }
        int depth = 0;
        do {
            ws();
            if (p_ >= end_) { fail("truncated value"); return {}; }
            const char c = *p_;
            if (c == '{' || c == '[') { ++depth; ++p_; }
            else if (c == '}' || c == ']') { --depth; ++p_; }
            else if (c == ',' || c == ':') { ++p_; }
            else if (c == '"') { std::string_view ignored; if (!raw_string(ignored)) return {}; }
            else if (c == 't' || c == 'f') { boolean(); }
            else if (c == 'n') { if (!null()) fail("invalid literal"); }
            else { number(); }
            if (!ok_) return {};
            if (depth < 0) { fail("unbalanced brackets"); return {}; }
        } while (depth > 0);
        return std::string_view(start, static_cast<std::size_t>(p_ - start));
    }

private:
    const char* p_;
    const char* end_;
    bool ok_ = true;
    bool first_ = true;
    const char* why_ = "";
};

inline void parse_move(Scanner& s, State& out) {
    if (!s.begin_object()) return;
    std::string_view key;
    bool first = true, requested = false, applied = false;
    out.source.clear();
    out.limited_by.clear();
    while (s.next_key(key, first)) {
        if (key == "requested") requested = s.vector(out.requested, false) == 3;
        else if (key == "applied") applied = s.vector(out.applied, false) == 3;
        else if (key == "source") { if (!s.null()) s.text(out.source); }
        else if (key == "limited_by") {
            if (!s.begin_array()) return;
            bool item_first = true;
            while (s.next_item(item_first)) {
                std::string_view raw;
                if (!s.raw_string(raw)) return;
                if (out.limited_by.size) out.limited_by.append(",");
                Scanner::decode_into(raw, out.limited_by);
            }
        } else s.skip();
    }
    if (s.ok() && !(requested && applied)) s.fail("move needs requested and applied");
    out.has_move = s.ok();
}

inline void parse_safety(Scanner& s, State& out) {
    if (!s.begin_object()) return;
    std::string_view key;
    bool first = true, fallen = false, limp = false;
    out.gain = -1;
    out.picked_up = false;
    out.has_picked_up = false;
    while (s.next_key(key, first)) {
        if (key == "fallen") { out.fallen = s.boolean(); fallen = true; }
        else if (key == "limp") { out.limp = s.boolean(); limp = true; }
        else if (key == "picked_up") { out.picked_up = s.boolean(); out.has_picked_up = true; }
        else if (key == "gravity") s.vector(out.gravity, false);
        else if (key == "gain") {
            if (!s.null()) {
                const auto g = s.unsigned_number();
                out.gain = g > 65535 ? 65535 : static_cast<int>(g);
            }
        } else s.skip();
    }
    if (s.ok() && !(fallen && limp)) s.fail("safety needs fallen and limp");
    out.has_safety = s.ok();
}

inline void parse_odom(Scanner& s, State& out) {
    if (!s.begin_object()) return;
    std::string_view key;
    bool first = true, position = false, yaw = false;
    while (s.next_key(key, first)) {
        if (key == "position") position = s.vector(out.odom_position, false) == 3;
        else if (key == "yaw") {
            out.odom_yaw = s.number();
            yaw = std::isfinite(out.odom_yaw);
            if (!yaw) s.fail("non-finite odometry yaw");
        } else s.skip();
    }
    if (s.ok() && !(position && yaw)) s.fail("invalid robotd odometry");
    out.has_odom = s.ok();
}

inline void parse_imu(Scanner& s, State& out) {
    if (s.null()) return;
    if (!s.begin_object()) return;
    std::string_view key;
    bool first = true, gyro = false, quat = false;
    while (s.next_key(key, first)) {
        if (key == "gyro") gyro = s.vector(out.gyro, false) == 3;
        else if (key == "quat") quat = s.vector(out.quat, false) == 4;
        else s.skip();
    }
    if (s.ok() && !(gyro && quat)) s.fail("invalid robotd IMU");
    out.has_imu = s.ok();
}

inline void parse_loop(Scanner& s, State& out) {
    if (!s.begin_object()) return;
    std::string_view key;
    bool first = true;
    while (s.next_key(key, first)) {
        if (key == "hz") out.loop_hz = s.number();
        else if (key == "missed") out.missed = s.unsigned_number();
        else s.skip();
    }
}

inline void parse_state(Scanner& s, State& out) {
    out.has_joints = out.has_targets = out.has_velocities = out.has_currents = false;
    out.has_odom = out.has_imu = out.has_move = out.has_safety = out.has_picked_up = false;
    out.t_ns = 0;
    out.t = 0;
    out.policy.clear();
    if (!s.begin_object()) return;
    std::string_view key;
    bool first = true;
    while (s.next_key(key, first)) {
        switch (key.empty() ? 0 : key[0]) {
            case 'c':
                if (key == "currents_ma") { out.has_currents = s.vector(out.currents_ma, true) > 0; continue; }
                break;
            case 'h':
                if (key == "head") { s.vector(out.head, false); continue; }
                break;
            case 'i':
                if (key == "imu") { parse_imu(s, out); continue; }
                break;
            case 'j':
                if (key == "joints") { out.has_joints = s.vector(out.joints, false) > 0; continue; }
                break;
            case 'l':
                if (key == "loop") { parse_loop(s, out); continue; }
                break;
            case 'm':
                if (key == "move") { parse_move(s, out); continue; }
                break;
            case 'o':
                if (key == "odom") { parse_odom(s, out); continue; }
                break;
            case 'p':
                if (key == "policy") { s.text(out.policy); continue; }
                break;
            case 's':
                if (key == "safety") { parse_safety(s, out); continue; }
                break;
            case 't':
                if (key == "t_ns") { out.t_ns = s.unsigned_number(); continue; }
                if (key == "t") { out.t = s.number(); continue; }
                if (key == "targets") { out.has_targets = s.vector(out.targets, false) > 0; continue; }
                break;
            case 'v':
                if (key == "velocities") { out.has_velocities = s.vector(out.velocities, true) > 0; continue; }
                break;
        }
        s.skip();
    }
    if (s.ok() && !(out.has_joints && out.has_targets)) s.fail("state needs joints and targets");
}

}  // namespace detail

// Classifies one NDJSON line (without its newline) and, for robot.state,
// fills `state`. `state` is only meaningful when the result is Kind::State.
inline Frame parse_line(std::string_view line, State& state) {
    Frame frame;
    detail::Scanner s(line.data(), line.data() + line.size());
    if (!s.begin_object()) { frame.why = s.why(); return frame; }
    std::string_view key, method;
    bool first = true, has_method = false, has_id = false, state_ok = false;
    const char* params_start = nullptr;
    while (s.next_key(key, first)) {
        if (key == "method") { has_method = s.raw_string(method); }
        else if (key == "params") {
            s.ws();
            params_start = s.where();
            // Parse optimistically: robotd writes "method" before "params", and a
            // non-state notification only costs this one pass.
            if (s.peek('{') && (!has_method || method == "robot.state")) {
                detail::Scanner inner(params_start, line.data() + line.size());
                detail::parse_state(inner, state);
                if (inner.ok()) {
                    state_ok = true;
                    frame.params = std::string_view(params_start, static_cast<std::size_t>(inner.where() - params_start));
                    s = detail::Scanner(inner.where(), line.data() + line.size());
                    continue;
                }
                frame.why = inner.why();
            }
            frame.params = s.skip();
        } else if (key == "id") {
            if (s.null()) continue;
            frame.id = static_cast<std::int64_t>(s.unsigned_number());
            has_id = true;
        } else if (key == "result") { frame.result = s.skip(); }
        else if (key == "error") { frame.result = s.skip(); frame.error = true; }
        else s.skip();
    }
    s.ws();
    if (!s.ok() || s.where() != line.data() + line.size()) {
        frame.kind = Kind::Invalid;
        if (!*frame.why) frame.why = s.ok() ? "trailing data" : s.why();
        return frame;
    }
    if (has_method && method == "robot.state") {
        frame.kind = state_ok ? Kind::State : Kind::Invalid;
        if (!state_ok && !*frame.why) frame.why = "robot.state without a valid state object";
    } else if (has_method) {
        frame.kind = Kind::Notification;
    } else if (has_id) {
        frame.kind = Kind::Reply;
    } else {
        frame.why = "neither method nor id";
    }
    return frame;
}

// Splits a byte stream into NDJSON lines in a reusable buffer.
class LineBuffer {
public:
    explicit LineBuffer(std::size_t limit = 1 << 20) : limit_(limit) {}
    ~LineBuffer() { delete[] data_; }
    LineBuffer(const LineBuffer&) = delete;
    LineBuffer& operator=(const LineBuffer&) = delete;

    // Space for the next read. Compacts consumed bytes first.
    char* space(std::size_t& room) {
        if (start_ > 0 && (start_ == end_ || capacity_ - end_ < 4096)) {
            std::memmove(data_, data_ + start_, end_ - start_);
            end_ -= start_;
            start_ = 0;
        }
        if (capacity_ - end_ < 4096) grow();
        room = capacity_ - end_;
        return data_ + end_;
    }
    void commit(std::size_t n) { end_ += n; }
    // Next complete line; false when none. Sets `overflow` and drops data
    // when a single line exceeds the limit.
    bool next(std::string_view& line, bool& overflow) {
        overflow = false;
        const char* begin = data_ + start_;
        const void* nl = std::memchr(begin, '\n', end_ - start_);
        if (!nl) {
            if (end_ - start_ > limit_) { start_ = end_ = 0; overflow = true; }
            return false;
        }
        const char* stop = static_cast<const char*>(nl);
        std::size_t n = static_cast<std::size_t>(stop - begin);
        if (n && begin[n - 1] == '\r') --n;
        line = std::string_view(begin, n);
        start_ += static_cast<std::size_t>(stop - begin) + 1;
        return true;
    }
    void clear() { start_ = end_ = 0; }
    std::size_t pending() const { return end_ - start_; }

private:
    void grow() {
        const std::size_t size = capacity_ ? capacity_ * 2 : 65536;
        char* next = new char[size];
        if (data_) std::memcpy(next, data_ + start_, end_ - start_);
        end_ -= start_;
        start_ = 0;
        delete[] data_;
        data_ = next;
        capacity_ = size;
    }
    std::size_t limit_;
    char* data_ = nullptr;
    std::size_t capacity_ = 0, start_ = 0, end_ = 0;
};

}  // namespace duck_bridge
