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
    Frame f = parse_line(state_line(minimal_state(R"(,"velocities":[],"currents_ma":[],"future":{"x":[1,{"y":"}"}]})")), s);
    CHECK(f.kind == Kind::State);
    CHECK(!s.has_velocities && !s.has_currents && !s.has_imu && !s.has_odom && s.gain == -1);
    Messages m;
    m.fill(s, Stamp{}, f.params);
    CHECK(m.joints.velocity.empty() && m.joints.effort.empty());
    CHECK(m.pose.pose.orientation.w == 1.0);
    f = parse_line(state_line(minimal_state(R"(,"imu":{"gyro":[0,0,0],"quat":[0,0,0,0]})")), s);
    CHECK(f.kind == Kind::State && s.has_imu);
    m.fill(s, Stamp{}, f.params);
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

static void test_gate() {
    constexpr std::int64_t ms = 1000000;
    Gate g;
    // Clamping to the trained ranges and NaN rejection.
    auto d = g.on_cmd_vel(kCmdVel, 1.0, -1.0, 3.0, 1000 * ms);
    CHECK(d.verdict == Verdict::Forward && d.clamped);
    CHECK(d.twist.vx == 0.4 && d.twist.vy == -0.3 && d.twist.wz == 1.0);
    g.sent(d.twist, 1000 * ms);
    CHECK(g.on_cmd_vel(kCmdVel, NAN, 0, 0, 1020 * ms).verdict == Verdict::Rejected);
    CHECK(g.on_cmd_vel(kCmdVel, 0, INFINITY, 0, 1021 * ms).verdict == Verdict::Rejected);
    CHECK(g.rejected() == 2);
    // Rate limit: a command 5 ms after the last write is coalesced.
    d = g.on_cmd_vel(kCmdVel, 0.1, 0, 0, 1030 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 1030 * ms);
    d = g.on_cmd_vel(kCmdVel, 0.2, 0, 0, 1035 * ms);
    CHECK(d.verdict == Verdict::Coalesce);
    Twist due;
    CHECK(!g.due(1036 * ms, due));
    CHECK(g.due(1041 * ms, due) && due.vx == 0.2);
    g.sent(due, 1041 * ms);
    CHECK(!g.due(1060 * ms, due));
    // Only one source within the watchdog window.
    d = g.on_cmd_vel(kSdkCmdVel, 0.1, 0, 0, 1100 * ms);
    CHECK(d.verdict == Verdict::Rejected && d.reason == Reason::OtherSource);
    CHECK(g.holder() == kCmdVel);
    // Watchdog: exactly one stop 300 ms after the last cmd_vel, then silence.
    CHECK(!g.watchdog(1334 * ms));
    CHECK(g.watchdog(1335 * ms));
    CHECK(!g.watchdog(1400 * ms));
    CHECK(!g.watchdog(5000 * ms));
    CHECK(g.watchdog_stops() == 1 && g.holder() == -1);
    // After the watchdog released it, another source may take over.
    d = g.on_cmd_vel(kSdkCmdVel, 0.1, 0, 0, 5000 * ms);
    CHECK(d.verdict == Verdict::Forward);
    g.sent(d.twist, 5000 * ms);
    CHECK(g.moving());
    // Robot safety: picked up while moving -> one zero move, motion held.
    CHECK(g.on_safety(false, false, true));
    CHECK(std::string(g.blocked()) == "picked_up");
    CHECK(!g.on_safety(false, false, true));
    d = g.on_cmd_vel(kSdkCmdVel, 0.1, 0, 0, 5050 * ms);
    CHECK(d.verdict == Verdict::Rejected && d.reason == Reason::Blocked);
    double head[4] = {0, 0, 0, 0};
    CHECK(g.on_head(head, 4).reason == Reason::Blocked);
    double mouth;
    CHECK(g.on_mouth(0.5, mouth).reason == Reason::Blocked);
    CHECK(g.on_skill(true).reason == Reason::Blocked);
    CHECK(!g.watchdog(6000 * ms));  // the safety stop already stopped it
    CHECK(!g.on_safety(true, false, false) && std::string(g.blocked()) == "fallen");
    CHECK(!g.on_safety(false, true, false) && std::string(g.blocked()) == "limp");
    CHECK(!g.on_safety(false, false, false) && g.blocked() == nullptr);
    // Not moving when blocked -> nothing to stop.
    CHECK(!g.on_safety(true, false, false));
    g.on_safety(false, false, false);
    // Head, mouth, skill validation.
    CHECK(g.on_head(head, 3).reason == Reason::BadShape);
    head[2] = NAN;
    CHECK(g.on_head(head, 4).reason == Reason::NonFinite);
    head[2] = 0.3;
    CHECK(g.on_head(head, 4).verdict == Verdict::Forward);
    CHECK(g.on_mouth(1.7, mouth).verdict == Verdict::Forward && mouth == 1.0);
    CHECK(g.on_mouth(-1, mouth).verdict == Verdict::Forward && mouth == 0.0);
    CHECK(g.on_skill(false).reason == Reason::NotAllowed);
    // Disable: always a zero move first, and the holder is released.
    d = g.on_cmd_vel(kCmdVel, 0.1, 0, 0, 7000 * ms);
    CHECK(d.verdict == Verdict::Forward);
    CHECK(g.on_enable(false));
    CHECK(g.holder() == -1);
    CHECK(!g.on_enable(true));
    // No negative zero on the wire.
    d = g.on_cmd_vel(kCmdVel, -0.0, 0, 0, 8000 * ms);
    CHECK(!std::signbit(d.twist.vx));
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
    std::printf("duck_bridge tests: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
