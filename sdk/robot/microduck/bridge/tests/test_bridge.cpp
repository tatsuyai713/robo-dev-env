// Unit tests of the robotd frame mapping and the bridge's command rules.
// Runs without robotd: it feeds robot.state lines recorded from robotd --sim
// (API 78) and compares /tf with the transforms of the former MuJoCo bridge.
#include "../frame.hpp"
#include "../messages.hpp"
#include "../safety.hpp"

#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

using namespace duck_bridge;
using Json = nlohmann::json;

static int failures = 0, checks = 0;
#define CHECK(cond)                                                                 \
    do {                                                                            \
        ++checks;                                                                   \
        if (!(cond)) {                                                              \
            ++failures;                                                             \
            std::fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #cond); \
        }                                                                           \
    } while (0)
#define CHECK_NEAR(a, b, tol) CHECK(std::fabs((a) - (b)) <= (tol))

static std::vector<std::string> read_lines(const std::string& path) {
    std::ifstream in(path);
    std::vector<std::string> lines;
    for (std::string line; std::getline(in, line);)
        if (!line.empty()) lines.push_back(line);
    return lines;
}

static std::string state_line(const std::string& params) {
    return R"({"jsonrpc":"2.0","method":"robot.state","params":)" + params + "}";
}

static std::string minimal_state(const std::string& extra = "") {
    std::string zeros = "[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]";
    return R"({"t":1.0,"t_ns":5,"move":{"requested":[0,0,0],"applied":[0,0,0]},"head":[0,0,0,0],)"
           R"("policy":"walk","safety":{"fallen":false,"limp":false},"loop":{"hz":50,"missed":0},)"
           R"("joints":)" + zeros + R"(,"targets":)" + zeros + extra + "}";
}

static void test_links() {
    for (std::size_t i = 0; i < kJoints; ++i) CHECK(std::string(kLinks[i].joint) == kJointNames[i]);
}

static void test_recorded(const std::string& data) {
    const auto lines = read_lines(data + "/robotd_v78_states.ndjson");
    CHECK(lines.size() > 40);
    State s;
    Messages m;
    int with_source = 0, with_limits = 0;
    for (const auto& line : lines) {
        const Frame f = parse_line(line, s);
        CHECK(f.kind == Kind::State);
        if (f.kind != Kind::State) { std::fprintf(stderr, "  why: %s\n", f.why); continue; }
        const Json dom = Json::parse(line)["params"];
        CHECK(Json::parse(f.params) == dom);  // raw params are passed on verbatim
        CHECK(s.t_ns == dom["t_ns"].get<std::uint64_t>());
        CHECK(s.t == dom["t"].get<double>());
        for (std::size_t i = 0; i < kJoints; ++i) {
            CHECK(s.joints[i] == dom["joints"][i].get<double>());
            CHECK(s.targets[i] == dom["targets"][i].get<double>());
            CHECK(s.velocities[i] == dom["velocities"][i].get<double>());
            CHECK(s.currents_ma[i] == dom["currents_ma"][i].get<double>());
        }
        CHECK(s.has_velocities && s.has_currents && s.has_odom && s.has_imu && s.has_move && s.has_safety);
        for (int i = 0; i < 3; ++i) {
            CHECK(s.odom_position[i] == dom["odom"]["position"][i].get<double>());
            CHECK(s.gyro[i] == dom["imu"]["gyro"][i].get<double>());
            CHECK(s.requested[i] == dom["move"]["requested"][i].get<double>());
            CHECK(s.applied[i] == dom["move"]["applied"][i].get<double>());
            CHECK(s.gravity[i] == dom["safety"]["gravity"][i].get<double>());
        }
        for (int i = 0; i < 4; ++i) {
            CHECK(s.quat[i] == dom["imu"]["quat"][i].get<double>());
            CHECK(s.head[i] == dom["head"][i].get<double>());
        }
        CHECK(s.odom_yaw == dom["odom"]["yaw"].get<double>());
        CHECK(s.policy == dom["policy"].get<std::string>());
        CHECK(s.fallen == dom["safety"]["fallen"].get<bool>());
        CHECK(s.limp == dom["safety"]["limp"].get<bool>());
        CHECK(s.picked_up == dom["safety"].value("picked_up", false));
        CHECK(s.gain == dom["safety"]["gain"].get<int>());
        CHECK(s.loop_hz == dom["loop"]["hz"].get<double>());
        CHECK(s.missed == dom["loop"]["missed"].get<std::uint64_t>());
        CHECK(s.source == dom["move"].value("source", std::string()));
        std::string limits;
        for (const auto& l : dom["move"].value("limited_by", Json::array())) limits += (limits.empty() ? "" : ",") + l.get<std::string>();
        CHECK(s.limited_by == limits);
        with_source += s.source.size > 0;
        with_limits += s.limited_by.size > 0;

        m.fill(s, Stamp{12, 34}, f.params);
        CHECK(m.raw.data == std::string(f.params));
        CHECK(m.joints.name.size() == kJoints && m.joints.position.size() == kJoints);
        CHECK(m.joints.name[3] == "left_knee" && m.joints.name[14] == "right_ankle");
        CHECK(m.joints.velocity.size() == kJoints && m.joints.effort.size() == kJoints);
        CHECK_NEAR(m.joints.effort[2], dom["currents_ma"][2].get<double>() / 1000.0, 1e-12);
        CHECK(m.joints.header.stamp.sec == 12 && m.joints.header.stamp.nanosec == 34);
        CHECK(m.targets.position[7] == s.targets[7]);
        CHECK(m.imu.header.frame_id == "trunk_base");
        CHECK(m.imu.linear_acceleration_covariance[0] == -1);
        CHECK(m.imu.angular_velocity.z == s.gyro[2]);
        const double n = std::sqrt(s.quat[0] * s.quat[0] + s.quat[1] * s.quat[1] + s.quat[2] * s.quat[2] + s.quat[3] * s.quat[3]);
        CHECK_NEAR(m.imu.orientation.w, s.quat[0] / n, 1e-12);
        CHECK_NEAR(m.imu.orientation.x, s.quat[1] / n, 1e-12);
        CHECK(m.odom.header.frame_id == "odom" && m.odom.child_frame_id == "trunk_base");
        CHECK(m.odom.pose.pose.position.x == s.odom_position[0]);
        CHECK_NEAR(m.odom.pose.pose.orientation.z, std::sin(s.odom_yaw / 2), 1e-12);
        CHECK(m.pose.header.frame_id == "world" && m.pose.pose.position.y == s.odom_position[1]);
        CHECK(m.applied.linear.x == s.applied[0] && m.applied.angular.z == s.applied[2]);
        CHECK(m.clock.clock.sec == 12);
        CHECK(m.tf.transforms.size() == kJoints + 1);
    }
    CHECK(with_source > 0);
    CHECK(with_limits > 0);
}

static void test_tf(const std::string& data) {
    const auto lines = read_lines(data + "/robotd_v78_states.ndjson");
    std::ifstream in(data + "/mujoco_tf.json");
    const Json expected = Json::parse(in);
    CHECK(expected.size() >= 5);
    State s;
    Messages m;
    for (const auto& item : expected) {
        const auto& line = lines.at(item["line"].get<std::size_t>());
        const Frame f = parse_line(line, s);
        CHECK(f.kind == Kind::State);
        m.fill(s, Stamp{}, f.params);
        CHECK(item["frames"].size() == m.tf.transforms.size());
        for (const auto& t : m.tf.transforms) {
            const auto& e = item["frames"][t.child_frame_id];
            CHECK(e["parent"].get<std::string>() == t.header.frame_id);
            CHECK_NEAR(t.transform.translation.x, e["xyz"][0].get<double>(), 1e-9);
            CHECK_NEAR(t.transform.translation.y, e["xyz"][1].get<double>(), 1e-9);
            CHECK_NEAR(t.transform.translation.z, e["xyz"][2].get<double>(), 1e-9);
            const auto& r = t.transform.rotation;
            const double dot = r.w * e["wxyz"][0].get<double>() + r.x * e["wxyz"][1].get<double>() +
                               r.y * e["wxyz"][2].get<double>() + r.z * e["wxyz"][3].get<double>();
            CHECK_NEAR(std::fabs(dot), 1.0, 1e-9);  // same rotation, q and -q alike
        }
    }
}

static void test_invalid() {
    State s;
    const char* bad[] = {
        R"(,"velocities":false)", R"(,"currents_ma":null)", R"(,"imu":{"quat":[1,0,0,0],"gyro":[1,2]})",
        R"(,"odom":{"position":[1,2,3],"yaw":Infinity})", R"(,"odom":{"position":[1,2],"yaw":0})",
        R"(,"velocities":[1,2,3])",
    };
    for (const char* extra : bad) {
        const Frame f = parse_line(state_line(minimal_state(extra)), s);
        CHECK(f.kind == Kind::Invalid);
    }
    auto replaced = [](std::string text, const std::string& from, const std::string& to) {
        text.replace(text.find(from), from.size(), to);
        return text;
    };
    const std::string base = minimal_state();
    CHECK(parse_line(state_line(replaced(base, R"("targets":[0,)", R"("targets":[NaN,)")), s).kind == Kind::Invalid);
    CHECK(parse_line(state_line(replaced(base, R"("joints":[0,0,)", R"("joints":[true,0,)")), s).kind == Kind::Invalid);
    CHECK(parse_line(state_line(replaced(base, R"("joints":[0,0,)", R"("joints":["a",0,)")), s).kind == Kind::Invalid);
    CHECK(parse_line(state_line(replaced(base, R"("joints":[0,0,)", R"("joints":[0,)")), s).kind == Kind::Invalid);
    CHECK(parse_line(state_line(replaced(base, R"(,"targets":[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0])", "")), s).kind == Kind::Invalid);
    CHECK(parse_line(state_line(base).substr(0, 80), s).kind == Kind::Invalid);
    CHECK(parse_line(state_line(base) + "x", s).kind == Kind::Invalid);
    CHECK(parse_line("[]", s).kind == Kind::Invalid);
    CHECK(parse_line("", s).kind == Kind::Invalid);

    // Optional fields: empty measurements, no IMU, null gain, unknown fields.
    // The line must outlive f: f.params is a view into it.
    const std::string optional = state_line(minimal_state(R"(,"velocities":[],"currents_ma":[],"future":{"x":[1,{"y":"}"}]})"));
    Frame f = parse_line(optional, s);
    CHECK(f.kind == Kind::State);
    CHECK(!s.has_velocities && !s.has_currents && !s.has_imu && !s.has_odom && s.gain == -1);
    Messages m;
    m.fill(s, Stamp{}, f.params);
    CHECK(m.joints.velocity.empty() && m.joints.effort.empty());
    CHECK(m.pose.pose.orientation.w == 1.0);
    CHECK(m.raw.data == std::string(f.params) && Json::parse(m.raw.data)["future"]["x"][1]["y"] == "}");
    const std::string zero_quat = state_line(minimal_state(R"(,"imu":{"gyro":[0,0,0],"quat":[0,0,0,0]})"));
    f = parse_line(zero_quat, s);
    CHECK(f.kind == Kind::State && s.has_imu);
    m.fill(s, Stamp{}, f.params);
    CHECK(Json::parse(m.raw.data)["imu"]["quat"][0] == 0);
    CHECK(m.imu.orientation_covariance[0] == -1);  // zero quaternion: orientation unknown
    // Escaped strings in identifiers are decoded.
    f = parse_line(state_line(replaced(minimal_state(), R"("applied":[0,0,0])",
                                       R"("applied":[0,0,0],"source":"pad\"1","limited_by":["deadman","tilt"])")), s);
    CHECK(f.kind == Kind::State && s.source == "pad\"1" && s.limited_by == "deadman,tilt");
}

static void test_other_frames() {
    State s;
    Frame f = parse_line(R"({"jsonrpc":"2.0","id":7,"result":{"accepted":true,"skills":["kick_left"]}})", s);
    CHECK(f.kind == Kind::Reply && f.id == 7 && !f.error);
    CHECK(Json::parse(f.result)["skills"][0] == "kick_left");
    f = parse_line(R"({"jsonrpc":"2.0","id":8,"error":{"code":-32601,"message":"no"}})", s);
    CHECK(f.kind == Kind::Reply && f.id == 8 && f.error);
    f = parse_line(R"({"jsonrpc":"2.0","method":"robot.other","params":{"joints":[1]}})", s);
    CHECK(f.kind == Kind::Notification);
    // Field order does not matter.
    f = parse_line(R"({"params":)" + minimal_state() + R"(,"method":"robot.state","jsonrpc":"2.0"})", s);
    CHECK(f.kind == Kind::State);
}

static void test_line_buffer() {
    LineBuffer buffer(64);
    auto feed = [&](const std::string& text) {
        std::size_t room;
        char* space = buffer.space(room);
        CHECK(room >= text.size());
        std::memcpy(space, text.data(), text.size());
        buffer.commit(text.size());
    };
    std::string_view line;
    bool overflow;
    feed("{\"a\":1}\n{\"b\"");
    CHECK(buffer.next(line, overflow) && line == "{\"a\":1}");
    CHECK(!buffer.next(line, overflow) && !overflow);
    feed(":2}\r\n");
    CHECK(buffer.next(line, overflow) && line == "{\"b\":2}");
    feed(std::string(100, 'x'));
    CHECK(!buffer.next(line, overflow) && overflow);
    feed("{}\n");
    CHECK(buffer.next(line, overflow) && line == "{}");
}

constexpr std::int64_t ms = 1000000;

// robotd state frames every 20 ms (50 Hz) over [from, to), with the given flags.
static void feed(Gate& g, std::int64_t from, std::int64_t to, bool fallen = false, bool limp = false,
                 bool picked_up = false, bool known = true) {
    for (std::int64_t t = from; t < to; t += 20 * ms) g.on_state(known, fallen, limp, picked_up, t);
}
static std::string blocked(Gate& g, std::int64_t now) {
    const char* b = block_text(g.block(now));
    return b ? b : "";
}
// Brings a fresh gate to "armed" at 3000 ms: state from 1000 ms, hold-off, then a zero.
static Gate armed_gate() {
    Gate g;
    feed(g, 1000 * ms, 3001 * ms);
    auto d = g.on_cmd_vel(kCmdVel, 0, 0, 0, 3000 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 3000 * ms);
    CHECK(blocked(g, 3000 * ms).empty());
    return g;
}

static void test_gate_values() {
    Gate g = armed_gate();
    // Clamping to the trained ranges and NaN rejection.
    feed(g, 3001 * ms, 6000 * ms);
    auto d = g.on_cmd_vel(kCmdVel, 1.0, -1.0, 3.0, 3100 * ms);
    CHECK(d.verdict == Verdict::Forward && d.clamped);
    CHECK(d.twist.vx == 0.4 && d.twist.vy == -0.3 && d.twist.wz == 1.0);
    g.sent(d.twist, 3100 * ms);
    const auto rejected = g.rejected();
    CHECK(g.on_cmd_vel(kCmdVel, NAN, 0, 0, 3120 * ms).verdict == Verdict::Rejected);
    CHECK(g.on_cmd_vel(kCmdVel, 0, INFINITY, 0, 3121 * ms).reason == Reason::NonFinite);
    CHECK(g.on_cmd_vel(kCmdVel, 0, 0, -INFINITY, 3122 * ms).reason == Reason::NonFinite);
    CHECK(g.rejected() == rejected + 3);
    // Rate limit: a command 5 ms after the last write is coalesced.
    d = g.on_cmd_vel(kCmdVel, 0.1, 0, 0, 3130 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 3130 * ms);
    d = g.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3135 * ms);
    CHECK(d.verdict == Verdict::Coalesce);
    Twist due;
    CHECK(!g.due(3136 * ms, due));
    CHECK(g.due(3141 * ms, due) && due.vx == 0.2);
    g.sent(due, 3141 * ms);
    CHECK(!g.due(3160 * ms, due));
    // Only one source within the watchdog window.
    d = g.on_cmd_vel(kSdkCmdVel, 0.1, 0, 0, 3200 * ms);
    CHECK(d.verdict == Verdict::Rejected && d.reason == Reason::OtherSource);
    CHECK(g.holder() == kCmdVel);
    // Watchdog: exactly one zero 300 ms after the last accepted cmd_vel, then silence.
    CHECK(!g.tick(3434 * ms));
    CHECK(g.tick(3435 * ms));
    g.sent({}, 3435 * ms);
    CHECK(!g.tick(3500 * ms));
    CHECK(!g.tick(5000 * ms));
    CHECK(g.watchdog_stops() == 1 && g.holder() == -1);
    // A watchdog stop is silence, which is itself a re-arm: a new stream may start.
    CHECK(blocked(g, 5000 * ms).empty());
    d = g.on_cmd_vel(kSdkCmdVel, 0.1, 0, 0, 5000 * ms);
    CHECK(d.verdict == Verdict::Forward);
    // No negative zero on the wire.
    d = g.on_cmd_vel(kSdkCmdVel, -0.0, 0, 0, 5050 * ms);
    CHECK(!std::signbit(d.twist.vx));
    // Head: shape, NaN, then the joint ranges of the MJCF, exactly.
    double head[4] = {1e300, -50, 3e10, 0};
    d = g.on_head(head, 4, 5100 * ms);
    CHECK(d.verdict == Verdict::Forward && d.clamped);
    CHECK(head[0] == kHeadRanges[0].hi && head[1] == kHeadRanges[1].lo && head[2] == kHeadRanges[2].hi && head[3] == 0);
    double inside[4] = {0.1, -0.2, 0.3, -0.4};
    d = g.on_head(inside, 4, 5100 * ms);
    CHECK(d.verdict == Verdict::Forward && !d.clamped && inside[3] == -0.4);
    double roll[4] = {0, 0, 0, -1};
    CHECK(g.on_head(roll, 4, 5100 * ms).clamped && roll[3] == kHeadRanges[3].lo);
    CHECK(g.on_head(head, 3, 5100 * ms).reason == Reason::BadShape);
    double nan_head[4] = {0, 0, NAN, 0};
    CHECK(g.on_head(nan_head, 4, 5100 * ms).reason == Reason::NonFinite);
    double mouth;
    CHECK(g.on_mouth(1.7, mouth, 5100 * ms).verdict == Verdict::Forward && mouth == 1.0);
    CHECK(g.on_mouth(-1, mouth, 5100 * ms).verdict == Verdict::Forward && mouth == 0.0);
    CHECK(g.on_mouth(NAN, mouth, 5100 * ms).reason == Reason::NonFinite);
    CHECK(g.on_skill(false, 5100 * ms).reason == Reason::NotAllowed);
    CHECK(g.on_skill(true, 5100 * ms).verdict == Verdict::Forward);
}

// Startup: nothing moves before a fresh state, then the hold-off, then a re-arm.
static void test_gate_startup() {
    Gate g;
    CHECK(blocked(g, 0) == "no_state");
    const auto before = g.rejected();
    auto d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 10 * ms);
    CHECK(d.verdict == Verdict::Rejected && d.reason == Reason::Blocked);
    d = g.on_cmd_vel(kCmdVel, 0, 0, 0, 20 * ms);
    CHECK(d.verdict == Verdict::Absorbed);  // zero is absorbed, never counted
    CHECK(g.rejected() == before + 1);
    CHECK(!g.tick(30 * ms));  // never moved: nothing to stop
    double head[4] = {0, 0, 0, 0}, mouth;
    CHECK(g.on_head(head, 4, 30 * ms).reason == Reason::Blocked);
    CHECK(g.on_mouth(0.5, mouth, 30 * ms).reason == Reason::Blocked);
    CHECK(g.on_skill(true, 30 * ms).reason == Reason::Blocked);
    bool zero_first = true;
    CHECK(g.on_enable(true, 30 * ms, zero_first).reason == Reason::Blocked && !zero_first);
    // First frame: hold-off for 2 s of continuous fresh state.
    feed(g, 1000 * ms, 2999 * ms);
    CHECK(blocked(g, 2980 * ms) == "hold_off");
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 2980 * ms).reason == Reason::Blocked);
    CHECK(g.on_skill(true, 2980 * ms).reason == Reason::Blocked);  // skills wait for the hold-off too
    CHECK(g.on_head(head, 4, 2980 * ms).verdict == Verdict::Forward);  // the head does not
    CHECK(g.on_enable(true, 2980 * ms, zero_first).verdict == Verdict::Forward);
    feed(g, 3000 * ms, 3100 * ms);
    CHECK(blocked(g, 3000 * ms) == "rearm");
    CHECK(g.on_skill(true, 3000 * ms).verdict == Verdict::Forward);
    // A stream that has been running (no 300 ms gap) must pass through zero.
    d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3010 * ms);
    CHECK(d.verdict == Verdict::Rejected && d.reason == Reason::NeedsRearm);
    d = g.on_cmd_vel(kCmdVel, 0, 0, 0, 3020 * ms);
    CHECK(d.verdict == Verdict::Forward && d.twist.vx == 0);
    g.sent(d.twist, 3020 * ms);
    CHECK(blocked(g, 3030 * ms).empty());
    d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3040 * ms);
    CHECK(d.verdict == Verdict::Forward && d.twist.vx == 0.3);

    // Re-arm by silence: a first command after >= 300 ms without any cmd_vel.
    Gate s;
    feed(s, 1000 * ms, 4000 * ms);
    CHECK(s.on_cmd_vel(kCmdVel, 0.2, 0, 0, 2500 * ms).reason == Reason::Blocked);    // during the hold-off
    CHECK(s.on_cmd_vel(kCmdVel, 0.2, 0, 0, 2800 * ms).reason == Reason::Blocked);
    CHECK(s.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3050 * ms).reason == Reason::NeedsRearm); // 250 ms gap: one stream
    CHECK(s.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3299 * ms).reason == Reason::NeedsRearm); // 249 ms gap
    CHECK(s.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3599 * ms).verdict == Verdict::Forward);  // 300 ms gap: a new stream
    Gate stale;
    feed(stale, 1000 * ms, 3400 * ms);
    CHECK(stale.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3700 * ms).reason == Reason::Blocked); // quiet, but state is stale
}

// State freshness: no frame for state_timeout -> one zero, motion held, hold-off after.
static void test_gate_stale() {
    {
        Gate queued = armed_gate();
        auto move = queued.on_cmd_vel(kCmdVel, 0.1, 0, 0, 3195 * ms);
        queued.sent(move.twist, 3195 * ms);
        CHECK(queued.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3200 * ms).verdict == Verdict::Coalesce);
        Twist due;
        CHECK(!queued.due(3206 * ms, due));
        CHECK(queued.tick(3206 * ms));
    }
    Gate g = armed_gate();
    feed(g, 3020 * ms, 3101 * ms);  // last frame at 3100 ms
    auto d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3100 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 3100 * ms);
    for (std::int64_t t = 3150; t <= 3300; t += 50) {
        CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, t * ms).verdict != Verdict::Rejected);
        Twist due;
        if (g.due(t * ms, due)) g.sent(due, t * ms);
        CHECK(!g.tick(t * ms));
    }
    CHECK(blocked(g, 3300 * ms).empty());  // exactly 200 ms: still fresh
    CHECK(g.tick(3301 * ms));              // 201 ms: stale, one zero
    CHECK(blocked(g, 3301 * ms) == "stale_state");
    // The zero could not be written (robotd's queue full): retried every 20 ms until it is.
    g.send_failed({});
    CHECK(!g.tick(3310 * ms));
    CHECK(g.tick(3322 * ms));
    g.sent({}, 3322 * ms);
    CHECK(!g.tick(3400 * ms) && !g.tick(4000 * ms));
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3350 * ms).reason == Reason::Blocked);
    CHECK(g.safety_stops() == 1);
    // State comes back: hold-off from the first fresh frame, then a re-arm.
    feed(g, 5000 * ms, 7100 * ms);
    CHECK(blocked(g, 6990 * ms) == "hold_off");
    CHECK(blocked(g, 7000 * ms) == "rearm");
}

// Each robot condition blocks everything that moves, with its own name.
static void test_gate_conditions() {
    struct Case { bool fallen, limp, picked_up, known; const char* name; };
    const Case cases[] = {{true, false, false, true, "fallen"}, {false, true, false, true, "limp"},
                          {false, false, true, true, "picked_up"}, {false, false, false, false, "safety_unknown"},
                          {true, true, true, true, "picked_up"}};
    for (const auto& c : cases) {
        Gate g = armed_gate();
        feed(g, 3001 * ms, 3100 * ms);
        auto d = g.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3050 * ms);
        CHECK(d.verdict == Verdict::Forward);
        g.sent(d.twist, 3050 * ms);
        g.on_state(c.known, c.fallen, c.limp, c.picked_up, 3100 * ms);
        CHECK(blocked(g, 3100 * ms) == c.name);
        CHECK(g.tick(3100 * ms));        // moving -> one zero now
        g.sent({}, 3100 * ms);
        CHECK(!g.tick(3120 * ms));       // ...and only one
        g.on_state(c.known, c.fallen, c.limp, c.picked_up, 3120 * ms);
        CHECK(g.on_cmd_vel(kCmdVel, 0.2, 0, 0, 3120 * ms).reason == Reason::Blocked);
        CHECK(g.on_cmd_vel(kCmdVel, 0, 0, 0, 3121 * ms).verdict == Verdict::Absorbed);
        double head[4] = {0, 0, 0, 0}, mouth;
        CHECK(g.on_head(head, 4, 3120 * ms).reason == Reason::Blocked);
        CHECK(g.on_mouth(0.5, mouth, 3120 * ms).reason == Reason::Blocked);
        CHECK(g.on_skill(true, 3120 * ms).reason == Reason::Blocked);
        bool zero_first = false;
        CHECK(g.on_enable(true, 3120 * ms, zero_first).reason == Reason::Blocked);  // not relayed while fallen etc.
        CHECK(g.on_enable(false, 3120 * ms, zero_first).verdict == Verdict::Forward && zero_first);  // disable always
        CHECK(blocked(g, 3120 * ms) == c.name);  // the condition is reported before the latch
    }
    // Not moving when blocked -> nothing to stop.
    Gate g = armed_gate();
    g.on_state(true, true, false, false, 3010 * ms);
    CHECK(!g.tick(3010 * ms));
}

// A flapping detector never releases motion; a blind stream never restarts the robot.
static void test_gate_flap_and_blind_stream() {
    Gate g = armed_gate();
    std::int64_t t = 3001 * ms;
    int forwarded = 0, zeros = 0;
    auto step = [&](bool held) {
        g.on_state(true, false, false, held, t);
        auto d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, t);  // the blind node: 0.3 m/s, 50 Hz, forever
        if (d.verdict == Verdict::Forward || d.verdict == Verdict::Coalesce) {
            ++forwarded;
            g.sent(d.twist, t);
        }
        if (g.tick(t)) { ++zeros; g.sent({}, t); }
        t += 20 * ms;
    };
    for (int i = 0; i < 50; ++i) step(false);        // walking for 1 s
    CHECK(forwarded == 50 && zeros == 0);
    forwarded = 0;
    for (int i = 0; i < 25; ++i) step(true);         // picked up
    CHECK(zeros == 1 && forwarded == 0);
    for (int k = 0; k < 6; ++k) {                    // 6 blips of 2 frames, 0.5 s apart
        step(false); step(false);
        for (int i = 0; i < 25; ++i) step(true);
    }
    CHECK(forwarded == 0 && zeros == 1);
    for (int i = 0; i < 99; ++i) step(false);        // put down: 1.98 s clear
    CHECK(blocked(g, t) == "hold_off");
    for (int i = 0; i < 500; ++i) step(false);       // 10 s more of the same blind stream
    CHECK(forwarded == 0);
    CHECK(blocked(g, t) == "rearm");
    // The cooperating node: sees status.motion_blocked, sends zero, then resumes.
    auto d = g.on_cmd_vel(kCmdVel, 0, 0, 0, t);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, t);
    t += 20 * ms;
    g.on_state(true, false, false, false, t);
    d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, t);
    CHECK(d.verdict == Verdict::Forward);
}

// cmd_enable false latches; only cmd_enable true (with a fresh, clear state) ends it,
// and motion then waits for a re-arm.
static void test_gate_enable() {
    Gate g = armed_gate();
    feed(g, 3001 * ms, 9000 * ms);
    auto d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3100 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 3100 * ms);
    bool zero_first = false;
    d = g.on_enable(false, 3150 * ms, zero_first);
    CHECK(d.verdict == Verdict::Forward && zero_first && g.holder() == -1);
    CHECK(blocked(g, 3150 * ms) == "disabled");
    // A publisher that keeps going is not relayed, however long it waits.
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3200 * ms).reason == Reason::Blocked);
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 6000 * ms).reason == Reason::Blocked);  // even after a pause
    CHECK(g.on_cmd_vel(kCmdVel, 0, 0, 0, 6010 * ms).verdict == Verdict::Absorbed);
    CHECK(blocked(g, 6010 * ms) == "disabled");
    // Enable while picked up: refused, still disabled.
    g.on_state(true, false, false, true, 6020 * ms);
    CHECK(g.on_enable(true, 6020 * ms, zero_first).reason == Reason::Blocked && !zero_first);
    feed(g, 6040 * ms, 9000 * ms);
    for (std::int64_t t = 7000; t < 8100; t += 30)  // the node never stopped publishing
        CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, t * ms).reason == Reason::Blocked);
    CHECK(blocked(g, 8050 * ms) == "disabled");  // hold-off is over, the latch is not
    // Enable on a clear robot: relayed, then a re-arm is needed.
    CHECK(g.on_enable(true, 8100 * ms, zero_first).verdict == Verdict::Forward && !zero_first);
    CHECK(blocked(g, 8100 * ms) == "rearm");
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 8110 * ms).reason == Reason::NeedsRearm);
    d = g.on_cmd_vel(kCmdVel, 0, 0, 0, 8120 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 8120 * ms);
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 8140 * ms).verdict == Verdict::Forward);
    // A repeated enable on an enabled, armed robot changes nothing.
    CHECK(g.on_enable(true, 8160 * ms, zero_first).verdict == Verdict::Forward);
    CHECK(blocked(g, 8160 * ms).empty());
    // Enable with stale state is refused too.
    CHECK(g.on_enable(true, 9300 * ms, zero_first).reason == Reason::Blocked);
}

static void test_gate_disconnect() {
    Gate g = armed_gate();
    feed(g, 3001 * ms, 9000 * ms);
    auto d = g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3100 * ms);
    g.sent(d.twist, 3100 * ms);
    g.disconnected();
    CHECK(!g.tick(3120 * ms));  // nothing reaches a disconnected robotd
    CHECK(blocked(g, 3120 * ms) == "no_state");
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3130 * ms).reason == Reason::Blocked);
    feed(g, 3200 * ms, 5181 * ms);
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 5190 * ms).reason == Reason::Blocked);
    CHECK(blocked(g, 5199 * ms) == "hold_off");
    CHECK(blocked(g, 5200 * ms) == "rearm");
    CHECK(g.on_cmd_vel(kCmdVel, 0.3, 0, 0, 5200 * ms).reason == Reason::NeedsRearm);
    CHECK(g.on_cmd_vel(kCmdVel, 0, 0, 0, 5220 * ms).verdict == Verdict::Forward);
    g.sent({0.2, 0, 0}, 5230 * ms);
    g.state_disconnected(5231 * ms);
    CHECK(g.tick(5231 * ms));
    CHECK(blocked(g, 5231 * ms) == "no_state");
}

static void test_gate_config() {
    Config c;
    c.holdoff_ns = 500 * ms;
    c.state_timeout_ns = 100 * ms;
    Gate g(c);
    feed(g, 1000 * ms, 1600 * ms);
    CHECK(blocked(g, 1499 * ms) == "hold_off");
    CHECK(blocked(g, 1580 * ms) == "rearm");
    CHECK(blocked(g, 1681 * ms) == "stale_state");
    Gate limits(Limits{0.1, 0.1, 0.1});
    feed(limits, 0, 3001 * ms);
    auto d = limits.on_cmd_vel(kCmdVel, 0.3, 0, 0, 3000 * ms);  // first command after silence
    CHECK(d.verdict == Verdict::Forward && d.twist.vx == 0.1);
}

static void test_gate() {
    test_gate_values();
    test_gate_startup();
    test_gate_stale();
    test_gate_conditions();
    test_gate_flap_and_blind_stream();
    test_gate_enable();
    test_gate_disconnect();
    test_gate_config();
}

// The parser keeps "absent" apart from "false" for picked_up.
static void test_safety_fields() {
    State s;
    const std::string with = state_line(minimal_state());
    CHECK(parse_line(with, s).kind == Kind::State && s.has_safety && !s.has_picked_up);
    std::string held = minimal_state();
    held.replace(held.find(R"("limp":false})"), 13, R"("limp":false,"picked_up":true})");
    const std::string line = state_line(held);
    CHECK(parse_line(line, s).kind == Kind::State && s.has_picked_up && s.picked_up);
    std::string none = minimal_state();
    none.replace(none.find(R"("safety":{"fallen":false,"limp":false},)"), 39, "");
    const std::string bare = state_line(none);
    CHECK(parse_line(bare, s).kind == Kind::State && !s.has_safety && !s.has_picked_up);
}

int main(int argc, char** argv) {
    const std::string data = argc > 1 ? argv[1] : "tests/data";
    test_links();
    test_recorded(data);
    test_tf(data);
    test_invalid();
    test_other_frames();
    test_line_buffer();
    test_gate();
    test_safety_fields();
    std::printf("duck_bridge tests: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
