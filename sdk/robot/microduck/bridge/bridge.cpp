// duck_bridge: relays between the stock robotd JSON-RPC socket and ROS 2 topics
// over Zenoh. The same source runs in SIM (x86_64, next to robotd --sim) and
// on the robot (aarch64, next to the unmodified robotd).
//
// Threads: the state thread owns one robotd connection that only streams
// robot.state and publishes it. The control thread owns a second connection
// for intents and replies, the command watchdog, robot.health and
// robot.mode. Subscription callbacks run in the spin thread and write
// intents without blocking. A stalled command path can never delay state.
#include "battery.hpp"
#include "frame.hpp"
#include "link.hpp"
#include "messages.hpp"
#include "safety.hpp"

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cmath>
#include <csignal>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <memory>
#include <mutex>
#include <string>
#include <string_view>
#include <thread>
#include <vector>
#include <poll.h>
#include <unistd.h>

#include <nlohmann/json.hpp>
#include <rclcpp/rclcpp.hpp>
#include <diagnostics.hpp>
#include <std_msgs/msg/bool.hpp>
#include <std_msgs/msg/float32.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>

#ifndef ROBOT_NODE_NAMESPACE
#define ROBOT_NODE_NAMESPACE "/"
#endif

namespace duck_bridge {
namespace {

constexpr int kApiVersion = 78;  // duck-ipc-proto API_VERSION this bridge was written against
constexpr const char* kVersion = "duck_bridge 1.0";

std::int64_t mono_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return static_cast<std::int64_t>(ts.tv_sec) * 1000000000 + ts.tv_nsec;
}
// Liveness: each of the spin thread, the state loop and the control loop stamps its slot
// at least every 2 s. If one stops for 10 s (15 s at startup), the process exits with 70
// so systemd restarts it. A hung bridge must never sit next to robotd unnoticed. The
// startup hang this was first added for (a lost wakeup in LWRCL's Zenoh waitset, fixed
// in LWRCL on branch fix/waitset-stop-race) is gone; the watchdog stays as defence in depth.
enum Beat { kSpinBeat, kStateBeat, kControlBeat, kBeats };
std::atomic<std::int64_t> g_beats[kBeats];
void beat(Beat which) { g_beats[which].store(mono_ns(), std::memory_order_relaxed); }
// SIGINT/SIGTERM before the bridge runs: LWRCL's own handler only sets a flag that
// nothing reads until spin starts, so a stop request during startup would wait for the
// watchdog or SIGKILL. No robotd connection exists yet, so exiting at once is safe.
std::atomic<int> g_signal{0};
std::atomic<bool> g_running{false};
void (*g_previous_handler)(int) = nullptr;
extern "C" void on_stop_signal(int sig) {
    g_signal.store(sig, std::memory_order_relaxed);
    if (g_previous_handler && g_previous_handler != SIG_DFL && g_previous_handler != SIG_IGN) g_previous_handler(sig);
}
void chain_stop_signals() {
    for (int sig : {SIGINT, SIGTERM}) {
        struct sigaction old{}, now{};
        sigaction(sig, nullptr, &old);
        if (!(old.sa_flags & SA_SIGINFO)) g_previous_handler = old.sa_handler;
        now.sa_handler = on_stop_signal;
        sigemptyset(&now.sa_mask);
        sigaction(sig, &now, nullptr);
    }
}
void start_watchdog() {
    for (auto& b : g_beats) b.store(mono_ns() + 5'000'000'000, std::memory_order_relaxed);
    std::thread([] {
        static const char* names[kBeats] = {"spin", "state loop", "control loop"};
        for (;;) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            if (g_signal.load(std::memory_order_relaxed) && !g_running.load(std::memory_order_relaxed)) {
                static const char line[] = "[duck_bridge] stopped by a signal during startup\n";
                (void)!::write(2, line, sizeof line - 1);
                std::_Exit(0);
            }
            const std::int64_t now = mono_ns();
            for (int i = 0; i < kBeats; ++i) {
                if (now - g_beats[i].load(std::memory_order_relaxed) > 10'000'000'000) {
                    std::fprintf(stderr, "[duck_bridge] watchdog: the %s made no progress for 10 s, exiting for a restart\n",
                                 names[i]);
                    std::_Exit(70);
                }
            }
        }
    }).detach();
}

std::int64_t real_ns() {
    timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return static_cast<std::int64_t>(ts.tv_sec) * 1000000000 + ts.tv_nsec;
}

void log(const char* format, ...) {
    char line[512];
    va_list args;
    va_start(args, format);
    std::vsnprintf(line, sizeof line, format, args);
    va_end(args);
    std::fprintf(stderr, "[duck_bridge] %s\n", line);
}

// Logs the first occurrence and then at most once per interval.
class Throttle {
public:
    explicit Throttle(std::int64_t interval_ns = 5'000'000'000) : interval_(interval_ns) {}
    bool ready() {
        const auto now = mono_ns();
        if (last_ && now - last_ < interval_) { ++suppressed_; return false; }
        last_ = now;
        return true;
    }
    std::uint64_t take_suppressed() { auto n = suppressed_; suppressed_ = 0; return n; }
private:
    std::int64_t interval_, last_ = 0;
    std::uint64_t suppressed_ = 0;
};

// Appends a JSON string literal.
void json_string(std::string& out, std::string_view value) {
    out.push_back('"');
    for (char c : value) {
        if (c == '"' || c == '\\') { out.push_back('\\'); out.push_back(c); }
        else if (static_cast<unsigned char>(c) < 0x20) {
            char hex[8];
            std::snprintf(hex, sizeof hex, "\\u%04x", c);
            out.append(hex);
        } else out.push_back(c);
    }
    out.push_back('"');
}

bool valid_skill(std::string_view name) {
    if (name.empty() || name.size() > 48) return false;
    return std::all_of(name.begin(), name.end(), [](char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-';
    });
}

struct Options {
    std::string socket;
    std::string ns;
    int hz = 50;
    int state_timeout_ms = 200;   // see Config::state_timeout_ns
    int holdoff_ms = 2000;        // see Config::holdoff_ns
    bool remote_commands = false; // DUCK_REMOTE_COMMANDS=allow: the launcher did not restrict commands to this host
    std::string skills;      // explicit allow-list, comma separated
    bool skills_given = false;
    std::string trace;
    bool self_test = false;
    bool observe = false;    // never writes to robotd: no command topics, no zero move on exit
};

// What the status topic reports. Written by the state and control threads.
struct Snapshot {
    Text<32> policy, mode;
    Text<64> source;
    Text<160> limited_by;
    bool connected = false, fallen = false, limp = false, picked_up = false, have_state = false;
    bool clock_from_robotd = true;
    int gain = -1;
    double loop_hz = 0;
    std::uint64_t missed = 0;
    int api_version = 0;
    std::int64_t last_state = 0;     // mono ns
    std::uint64_t frames = 0, invalid = 0;
    int cmd_publishers = 0;
};

class Bridge {
public:
    Bridge(std::shared_ptr<rclcpp::Node> node, Options options)
        : node_(std::move(node)), options_(std::move(options)),
          state_link_(options_.socket), control_link_(options_.socket),
          health_(robot::diagnostics(node_)), gate_(gate_config(options_)) {
        constexpr std::uint16_t depth = 5;
        pub_joints_ = node_->create_publisher<Messages::JointState>("microduck/joint_states", depth);
        pub_targets_ = node_->create_publisher<Messages::JointState>("microduck/joint_targets", depth);
        pub_imu_ = node_->create_publisher<Messages::Imu>("microduck/imu", depth);
        pub_odom_ = node_->create_publisher<Messages::Odometry>("microduck/odom", depth);
        pub_pose_ = node_->create_publisher<Messages::PoseStamped>("microduck/base_pose", depth);
        pub_applied_ = node_->create_publisher<Messages::Twist>("microduck/cmd_vel_applied", depth);
        pub_clock_ = node_->create_publisher<Messages::Clock>("microduck/clock", depth);
        pub_raw_ = node_->create_publisher<Messages::String>("microduck/robot_state", depth);
        pub_tf_ = node_->create_publisher<Messages::TF>("tf", depth);
        pub_status_ = node_->create_publisher<Messages::String>("microduck/status", depth);
        battery_ = std::make_unique<BatteryPublisher>(*node_, "microduck/battery");

        using Twist = geometry_msgs::msg::Twist;
        if (!options_.observe) {
            sub_cmd_vel_ = node_->create_subscription<Twist>("microduck/cmd_vel", 1,
                [this](Twist::SharedPtr m) { on_cmd_vel(kCmdVel, *m); });
            sub_sdk_cmd_vel_ = node_->create_subscription<Twist>("microduck/sdk/cmd_vel", 1,
                [this](Twist::SharedPtr m) { on_cmd_vel(kSdkCmdVel, *m); });
            using Head = std_msgs::msg::Float64MultiArray;
            sub_head_ = node_->create_subscription<Head>("microduck/cmd_head", 1,
                [this](Head::SharedPtr m) { on_head(*m); });
            using Mouth = std_msgs::msg::Float32;
            sub_mouth_ = node_->create_subscription<Mouth>("microduck/cmd_mouth", 1,
                [this](Mouth::SharedPtr m) { on_mouth(m->data); });
            using Skill = std_msgs::msg::String;
            sub_skill_ = node_->create_subscription<Skill>("microduck/cmd_skill", 5,
                [this](Skill::SharedPtr m) { on_skill(m->data); });
            using Enable = std_msgs::msg::Bool;
            sub_enable_ = node_->create_subscription<Enable>("microduck/cmd_enable", 5,
                [this](Enable::SharedPtr m) { on_enable(m->data); });
        }
        // Also wakes the spin loop regularly so a stop request is seen at once.
        status_timer_ = node_->create_wall_timer(std::chrono::milliseconds(100), [this] { publish_status(); });

        if (options_.skills_given) set_skills(options_.skills, true);
        if (!options_.trace.empty()) {
            trace_ = std::fopen(options_.trace.c_str(), "w");
            trace_lines_.reserve(100000);
            if (!trace_) log("cannot open trace file %s: %s", options_.trace.c_str(), std::strerror(errno));
        }
        status_.data.reserve(2048);
        log("commands: %s; motion needs robot.state younger than %d ms and %d ms clear after a stop, then a re-arm",
            options_.observe ? "observe only, never written"
            : options_.remote_commands ? "accepted from the network (DUCK_REMOTE_COMMANDS=allow)"
                                       : "accepted from processes on this host only",
            options_.state_timeout_ms, options_.holdoff_ms);
    }

    static Config gate_config(const Options& o) {
        Config c;
        c.state_timeout_ns = static_cast<std::int64_t>(o.state_timeout_ms) * 1'000'000;
        c.holdoff_ns = static_cast<std::int64_t>(o.holdoff_ms) * 1'000'000;
        return c;
    }

    ~Bridge() {
        if (!trace_) return;
        for (const auto& l : trace_lines_)
            std::fprintf(trace_, "move %" PRId64 " %" PRId64 " %.9g %.9g %.9g\n", l.received, l.written, l.twist.vx, l.twist.vy, l.twist.wz);
        std::fclose(trace_);
    }

    void state_loop() {
        LineBuffer buffer;
        std::int64_t backoff = 100'000'000;
        Throttle connect_log(30'000'000'000);
        while (rclcpp::ok()) {
            beat(kStateBeat);
            std::string error;
            if (!state_link_.open(error)) {
                if (connect_log.ready()) log("waiting for robotd (%s)", error.c_str());
                // Until robotd listens, poll every 20 ms: robotd sends nothing before the
                // subscribe, so every millisecond here is a lost frame at startup.
                if (state_link_.absent()) { sleep_while_running(20'000'000); continue; }
                sleep_while_running(backoff);
                backoff = std::min<std::int64_t>(backoff * 2, 2'000'000'000);
                continue;
            }
            buffer.clear();
            char line[160];
            std::snprintf(line, sizeof line,
                          "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"hello\",\"params\":{\"api_version\":%d,\"client\":\"duck_bridge\"}}\n",
                          kApiVersion);
            state_link_.send(line);
            std::snprintf(line, sizeof line,
                          "{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"robot.subscribe\",\"params\":{\"hz\":%d}}\n", options_.hz);
            state_link_.send(line);
            log("connected to %s, subscribed at %d Hz", state_link_.path().c_str(), options_.hz);
            {
                std::lock_guard<std::mutex> lock(snapshot_mutex_);
                snapshot_.connected = true;
            }
            std::int64_t last_data = mono_ns();
            bool alive = true;
            while (alive && rclcpp::ok()) {
                beat(kStateBeat);
                pollfd fd{state_link_.fd(), POLLIN, 0};
                const int ready = ::poll(&fd, 1, 100);
                if (ready < 0 && errno != EINTR) break;
                if (ready > 0) {
                    if (!state_link_.read_into(buffer)) { alive = false; }
                    std::string_view text;
                    bool overflow = false;
                    while (buffer.next(text, overflow)) {
                        if (handle_state_line(text)) backoff = 100'000'000;
                    }
                    if (overflow) log("dropped an oversized robotd frame");
                    last_data = mono_ns();
                } else if (mono_ns() - last_data > 3'000'000'000) {
                    log("no data from robotd for 3 s, reconnecting");
                    alive = false;
                }
            }
            state_link_.close();
            {
                std::lock_guard<std::mutex> lock(gate_mutex_);
                gate_.state_disconnected(mono_ns());
            }
            {
                std::lock_guard<std::mutex> lock(snapshot_mutex_);
                snapshot_.connected = false;
            }
            if (rclcpp::ok()) {
                log("robotd disconnected, retrying");
                // A restarting robotd removes its socket: the fast poll above takes over.
                sleep_while_running(std::min<std::int64_t>(backoff, 100'000'000));
                backoff = std::min<std::int64_t>(backoff * 2, 2'000'000'000);
            }
        }
    }

    void control_loop() {
        LineBuffer buffer;
        std::int64_t backoff = 100'000'000;
        while (rclcpp::ok()) {
            beat(kControlBeat);
            std::string error;
            if (!control_link_.open(error)) {
                if (control_link_.absent()) { sleep_while_running(20'000'000); continue; }
                sleep_while_running(backoff);
                backoff = std::min<std::int64_t>(backoff * 2, 2'000'000'000);
                continue;
            }
            backoff = 100'000'000;
            buffer.clear();
            {
                std::lock_guard<std::mutex> lock(gate_mutex_);
                gate_.disconnected();
            }
            request("hello", "{\"api_version\":" + std::to_string(kApiVersion) + ",\"client\":\"duck_bridge\"}");
            std::int64_t next_poll = 0;
            bool alive = true;
            while (alive && rclcpp::ok()) {
                beat(kControlBeat);
                const bool urgent = gate_busy();
                pollfd fd{control_link_.fd(), static_cast<short>(POLLIN | (control_link_.pending_output() ? POLLOUT : 0)), 0};
                const int ready = ::poll(&fd, 1, urgent ? 2 : 50);
                if (ready < 0 && errno != EINTR) break;
                if (ready > 0) {
                    if (fd.revents & POLLOUT) alive = control_link_.flush();
                    if (fd.revents & (POLLIN | POLLHUP | POLLERR)) {
                        if (!control_link_.read_into(buffer)) alive = false;
                        std::string_view text;
                        bool overflow = false;
                        while (buffer.next(text, overflow)) handle_control_line(text);
                    }
                }
                const auto now = mono_ns();
                tick(now);
                if (now >= next_poll) {
                    next_poll = now + 1'000'000'000;
                    request("robot.health", "{}");
                    request("robot.mode", "{}");
                    check_publishers();
                }
            }
            control_link_.close();
            {
                std::lock_guard<std::mutex> lock(gate_mutex_);
                gate_.disconnected();
            }
            if (rclcpp::ok()) sleep_while_running(backoff);
        }
    }

    // Called once after spin returns: robotd must not keep a velocity from us.
    void shutdown() {
        if (options_.observe) return;  // it never moved the robot
        // Only when our last move was not zero, or recent enough for robotd to still hold it:
        // otherwise a zero would overwrite another client's twist (pad, phone) on every restart.
        const std::int64_t last = last_nonzero_sent_.load();
        if (!last || mono_ns() - last > 1'000'000'000) {
            log("shutdown: no recent non-zero move from the bridge, nothing to stop");
            return;
        }
        std::string error;
        const bool fresh = !control_link_.is_open();
        if (fresh && !control_link_.open(error)) {
            log("shutdown: robotd unreachable, its deadman stops the robot (%s)", error.c_str());
            return;
        }
        // A fresh connection says hello first, so robotd attributes the zero to duck_bridge. It is a
        // notification (no id): robotd answers a request, and that answer fails once we have exited,
        // which ends robotd's handler before it reads the zero (seen with robotd --sim: the robot kept
        // walking until the deadman). Lines on one connection are handled in order.
        if (fresh) {
            const std::string hello = "{\"jsonrpc\":\"2.0\",\"method\":\"hello\",\"params\":{\"api_version\":" +
                                      std::to_string(kApiVersion) + ",\"client\":\"duck_bridge\"}}\n";
            control_link_.send(hello);
        }
        send_move({0, 0, 0}, true);
        for (int i = 0; i < 20 && control_link_.pending_output(); ++i) {
            control_link_.flush();
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        log("shutdown: sent zero velocity");
    }

private:
    void sleep_while_running(std::int64_t ns) {
        const auto until = mono_ns() + ns;
        while (rclcpp::ok() && mono_ns() < until) std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }

    // ---- state path ---------------------------------------------------
    bool handle_state_line(std::string_view text) {
        const Frame frame = parse_line(text, state_);
        if (frame.kind == Kind::State) {
            publish_state(frame);
            return true;
        }
        if (frame.kind == Kind::Reply) {
            handle_state_reply(frame);
        } else if (frame.kind == Kind::Invalid) {
            {
                std::lock_guard<std::mutex> lock(snapshot_mutex_);
                ++snapshot_.invalid;
            }
            if (invalid_log_.ready()) log("ignored invalid robotd frame: %s", frame.why);
        }
        return false;
    }

    void publish_state(const Frame& frame) {
        health_.received();
        const std::int64_t mono = mono_ns(), real = real_ns();
        // t_ns is robotd's CLOCK_MONOTONIC at the sensor read. Converted on
        // this host it is the true sample time. Over a forwarded socket the
        // clocks differ; then fall back to the receipt time.
        std::int64_t stamp_ns = real;
        bool from_robotd = false;
        if (state_.t_ns) {
            const std::int64_t converted = static_cast<std::int64_t>(state_.t_ns) + (real - mono);
            if (std::llabs(converted - real) < 1'000'000'000) { stamp_ns = converted; from_robotd = true; }
        }
        messages_.fill(state_, Stamp::from_ns(stamp_ns), frame.params);
        pub_raw_->publish(messages_.raw);
        pub_joints_->publish(messages_.joints);
        pub_tf_->publish(messages_.tf);
        if (state_.has_imu) pub_imu_->publish(messages_.imu);
        if (state_.has_odom) {
            pub_odom_->publish(messages_.odom);
            pub_pose_->publish(messages_.pose);
        }
        pub_targets_->publish(messages_.targets);
        if (state_.has_move) pub_applied_->publish(messages_.applied);
        pub_clock_->publish(messages_.clock);
        health_.sent();

        // Safety fields missing (an older robotd without picked_up, or a renamed field)
        // mean "unknown", which blocks motion: the bridge never assumes "not held".
        const bool known = state_.has_safety && state_.has_picked_up;
        if (state_.has_safety && !state_.has_picked_up && unknown_log_.ready())
            log("robot.state has no safety.picked_up: motion is held (robotd too old for this bridge?)");
        bool stop = false;
        const char* why = nullptr;
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            gate_.on_state(known, state_.fallen, state_.limp, state_.picked_up, mono);
            stop = gate_.tick(mono);
            why = block_text(gate_.block(mono));
        }
        if (stop) {
            log("motion stopped (%s): sent zero velocity", why ? why : "watchdog");
            send_move({0, 0, 0}, false);
        }
        std::lock_guard<std::mutex> lock(snapshot_mutex_);
        auto& s = snapshot_;
        s.have_state = true;
        s.policy = state_.policy;
        s.source = state_.source;
        s.limited_by = state_.limited_by;
        s.fallen = state_.fallen;
        s.limp = state_.limp;
        s.picked_up = state_.picked_up;
        s.gain = state_.gain;
        s.loop_hz = state_.loop_hz;
        s.missed = state_.missed;
        s.last_state = mono;
        s.clock_from_robotd = from_robotd;
        ++s.frames;
    }

    void handle_state_reply(const Frame& frame) {
        if (frame.error) {
            log("robotd refused request %" PRId64 ": %.*s", frame.id, static_cast<int>(frame.result.size()), frame.result.data());
            return;
        }
        try {
            const auto result = nlohmann::json::parse(frame.result);
            if (frame.id == 1 && result.is_object()) {
                const int api = result.value("api_version", 0);
                std::lock_guard<std::mutex> lock(snapshot_mutex_);
                if (api != snapshot_.api_version) {
                    if (api != kApiVersion)
                        log("warning: robotd api_version %d, this bridge was written for %d. Commands are still "
                            "relayed (robotd stays authoritative); motion is held whenever a safety field is missing",
                            api, kApiVersion);
                    else log("robotd api_version %d", api);
                    if (api && api < 24) log("robotd < v24 has no t_ns/imu; the bridge uses receipt time");
                }
                snapshot_.api_version = api;
            } else if (frame.id == 2 && result.is_object() && !options_.skills_given) {
                std::string list;
                for (const auto& skill : result.value("skills", nlohmann::json::array()))
                    if (skill.is_string()) list += (list.empty() ? "" : ",") + skill.get<std::string>();
                set_skills(list, false);
            }
        } catch (const std::exception& e) {
            log("unreadable robotd reply: %s", e.what());
        }
    }

    // ---- commands -------------------------------------------------------
    bool gate_busy() {
        std::lock_guard<std::mutex> lock(gate_mutex_);
        return gate_.busy();
    }

    void tick(std::int64_t now) {
        Twist twist;
        bool due = false, zero = false;
        const char* why = nullptr;
        std::uint64_t stops = 0;
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            due = gate_.due(now, twist);
            const auto before = gate_.watchdog_stops();
            if (!due) zero = gate_.tick(now);
            stops = gate_.watchdog_stops() - before;
            why = block_text(gate_.block(now));
        }
        if (due) send_move(twist, false);
        if (zero) {
            if (stops) log("watchdog: no cmd_vel for 300 ms, sent zero velocity");
            else if (zero_log_.ready()) log("motion stopped (%s): sent zero velocity", why ? why : "retry");
            send_move({0, 0, 0}, false);
        }
    }

    bool send_move(const Twist& t, bool force) {
        char line[192];
        const int n = std::snprintf(line, sizeof line,
            "{\"jsonrpc\":\"2.0\",\"method\":\"robot.move\",\"params\":{\"vx\":%.9g,\"vy\":%.9g,\"vyaw\":%.9g}}\n",
            t.vx, t.vy, t.wz);
        const auto sent = control_link_.send(std::string_view(line, static_cast<std::size_t>(n)));
        const bool ok = sent == Link::Sent::Ok || sent == Link::Sent::Queued;
        const std::int64_t written = trace_ ? real_ns() : 0;
        const std::int64_t now = mono_ns();
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            if (ok) gate_.sent(t, now);
            else if (!force) gate_.send_failed(t);
        }
        if (ok && (t.vx != 0 || t.vy != 0 || t.wz != 0)) last_nonzero_sent_.store(now);
        if (ok && trace_) {  // measurement only (DUCK_BRIDGE_TRACE); written at exit
            std::lock_guard<std::mutex> lock(trace_mutex_);
            if (trace_lines_.size() < 100000) trace_lines_.push_back({trace_received_.load(), written, t});
        }
        return ok;
    }

    void on_cmd_vel(int source, const geometry_msgs::msg::Twist& m) {
        if (trace_) trace_received_.store(real_ns());
        const auto now = mono_ns();
        Decision d;
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            // Validate the unused axes too, before the planar command can arm or claim the gate.
            if (!std::isfinite(m.linear.z) || !std::isfinite(m.angular.x) || !std::isfinite(m.angular.y)) {
                gate_.count_rejected();
                d.verdict = Verdict::Rejected;
                d.reason = Reason::NonFinite;
            } else {
                d = gate_.on_cmd_vel(source, m.linear.x, m.linear.y, m.angular.z, now);
            }
        }
        {
            std::lock_guard<std::mutex> lock(snapshot_mutex_);
            last_cmd_ = now;
        }
        if (d.verdict == Verdict::Forward) {
            if (!send_move(d.twist, false)) reject_log(source_topic(source), Reason::Disconnected, false);
        } else if (d.verdict == Verdict::Rejected) {
            reject_log(source_topic(source), d.reason);
        }
    }

    void on_head(const std_msgs::msg::Float64MultiArray& m) {
        Decision d;
        double head[4] = {0, 0, 0, 0};
        for (std::size_t i = 0; i < 4 && i < m.data.size(); ++i) head[i] = m.data[i];
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            d = gate_.on_head(head, m.data.size(), mono_ns());
        }
        if (d.verdict != Verdict::Forward) return reject_log("microduck/cmd_head", d.reason);
        char line[256];
        const int n = std::snprintf(line, sizeof line,
            "{\"jsonrpc\":\"2.0\",\"method\":\"robot.head\",\"params\":{\"neck_pitch\":%.9g,\"head_pitch\":%.9g,\"head_yaw\":%.9g,\"head_roll\":%.9g}}\n",
            head[0], head[1], head[2], head[3]);
        relay(std::string_view(line, static_cast<std::size_t>(n)), "microduck/cmd_head");
    }

    void on_mouth(double open) {
        double value = 0;
        Decision d;
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            d = gate_.on_mouth(open, value, mono_ns());
        }
        if (d.verdict != Verdict::Forward) return reject_log("microduck/cmd_mouth", d.reason);
        char line[128];
        const int n = std::snprintf(line, sizeof line,
            "{\"jsonrpc\":\"2.0\",\"method\":\"robot.mouth\",\"params\":{\"open\":%.9g}}\n", value);
        relay(std::string_view(line, static_cast<std::size_t>(n)), "microduck/cmd_mouth");
    }

    void on_skill(const std::string& name) {
        bool allowed = false;
        if (valid_skill(name)) {
            std::lock_guard<std::mutex> lock(skills_mutex_);
            allowed = std::find(skills_.begin(), skills_.end(), name) != skills_.end();
        }
        Decision d;
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            d = gate_.on_skill(allowed, mono_ns());
        }
        if (d.verdict != Verdict::Forward) return reject_log("microduck/cmd_skill", d.reason);
        if (request("robot.do", "{\"skill\":\"" + name + "\"}")) {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            gate_.relayed_one();
        }
    }

    void on_enable(bool on) {
        bool zero = false;
        Decision d;
        const char* why = nullptr;
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            const auto now = mono_ns();
            d = gate_.on_enable(on, now, zero);
            why = block_text(gate_.condition(now));
        }
        if (d.verdict != Verdict::Forward) {
            log("cmd_enable true refused: robot reports %s", why ? why : "a blocking condition");
            return;
        }
        if (zero) send_move({0, 0, 0}, true);
        if (request("robot.enable", on ? "{\"on\":true}" : "{\"on\":false}")) {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            gate_.relayed_one();
        }
        log("cmd_enable %s relayed to robotd%s", on ? "true" : "false",
            on ? "; motion resumes after a zero cmd_vel (or a 300 ms pause)" : "; motion held until cmd_enable true");
    }

    void relay(std::string_view line, const char* topic) {
        const auto sent = control_link_.send(line);
        std::lock_guard<std::mutex> lock(gate_mutex_);
        if (sent == Link::Sent::Ok || sent == Link::Sent::Queued) gate_.relayed_one();
        else {
            gate_.count_rejected();
            if (reject_throttle_.ready()) log("%s: %s", topic, reason_text(Reason::Disconnected));
        }
    }

    void reject_log(const char* topic, Reason reason, bool counted = true) {
        if (reason == Reason::Disconnected && counted) {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            gate_.count_rejected();
        }
        std::lock_guard<std::mutex> lock(log_mutex_);
        if (reject_throttle_.ready()) {
            const auto more = reject_throttle_.take_suppressed();
            log("rejected %s: %s%s", topic, reason_text(reason), more ? " (and earlier rejections)" : "");
        }
    }

    // A request with an id; its reply arrives on the control thread.
    bool request(const char* method, const std::string& params) {
        const std::int64_t id = next_id_.fetch_add(1);
        {
            std::lock_guard<std::mutex> lock(pending_mutex_);
            pending_[static_cast<std::size_t>(id) % pending_.size()] = {id, method};
        }
        std::string line = "{\"jsonrpc\":\"2.0\",\"id\":" + std::to_string(id) + ",\"method\":\"" + method +
                           "\",\"params\":" + params + "}\n";
        const auto sent = control_link_.send(line);
        return sent == Link::Sent::Ok || sent == Link::Sent::Queued;
    }

    void handle_control_line(std::string_view text) {
        State ignored;
        const Frame frame = parse_line(text, ignored);
        if (frame.kind != Kind::Reply) return;
        const char* method = "";
        {
            std::lock_guard<std::mutex> lock(pending_mutex_);
            const auto& slot = pending_[static_cast<std::size_t>(frame.id) % pending_.size()];
            if (slot.first == frame.id) method = slot.second;
        }
        if (frame.error) {
            log("robotd error for %s: %.*s", method, static_cast<int>(frame.result.size()), frame.result.data());
            return;
        }
        try {
            const auto result = nlohmann::json::parse(frame.result);
            const std::string_view m(method);
            if (m == "robot.health") publish_battery(result);
            else if (m == "robot.mode" && result.is_object()) {
                std::lock_guard<std::mutex> lock(snapshot_mutex_);
                snapshot_.mode.assign(result.value("mode", ""));
            } else if ((m == "robot.enable" || m == "robot.do") && result.is_object()) {
                const bool accepted = result.value("accepted", false);
                const auto reason = result.contains("reason") && result["reason"].is_string()
                                        ? result["reason"].get<std::string>() : std::string();
                log("%s %s%s%s", method, accepted ? "accepted" : "refused", reason.empty() ? "" : ": ", reason.c_str());
            }
        } catch (const std::exception& e) {
            log("unreadable reply to %s: %s", method, e.what());
        }
    }

    void publish_battery(const nlohmann::json& health) {
        Battery b;
        const auto stamp = Stamp::from_ns(real_ns());
        b.sec = stamp.sec;
        b.nanosec = stamp.nanosec;
        // Absent means not known yet, never an empty battery (duck-ipc-proto HealthResult).
        if (health.is_object() && health.contains("battery") && health["battery"].is_object()) {
            const auto& battery = health["battery"];
            b.voltage = static_cast<float>(battery.value("volts", NAN));
            b.percentage = static_cast<float>(battery.value("percent", NAN) / 100.0);
            b.present = true;
        }
        if (health.is_object() && health.contains("motors") && health["motors"].is_object())
            b.temperature = static_cast<float>(health["motors"].value("max_c", NAN));
        battery_->publish(b);
    }

    void check_publishers() {
        if (!sub_cmd_vel_) return;  // --observe has no command topics
        const int n = sub_cmd_vel_->get_publisher_count();
        int previous;
        {
            std::lock_guard<std::mutex> lock(snapshot_mutex_);
            previous = snapshot_.cmd_publishers;
            snapshot_.cmd_publishers = n;
        }
        if (n > 1 && n != previous)
            log("warning: %d publishers on microduck/cmd_vel. LWRCL cannot tell their samples apart; "
                "use one publisher per robot", n);
    }

    void set_skills(const std::string& list, bool explicit_list) {
        std::vector<std::string> names;
        std::size_t start = 0;
        while (start <= list.size()) {
            const auto end = std::min(list.find(',', start), list.size());
            auto name = list.substr(start, end - start);
            if (valid_skill(name)) names.push_back(name);
            start = end + 1;
        }
        std::lock_guard<std::mutex> lock(skills_mutex_);
        skills_ = std::move(names);
        std::string joined;
        for (const auto& n : skills_) joined += (joined.empty() ? "" : ",") + n;
        log("cmd_skill allow-list (%s): %s", explicit_list ? "configured" : "reported by robotd",
            joined.empty() ? "(none)" : joined.c_str());
    }

    // ---- status ---------------------------------------------------------
    void publish_status() {
        beat(kSpinBeat);
        Snapshot s;
        std::int64_t last_cmd;
        {
            std::lock_guard<std::mutex> lock(snapshot_mutex_);
            s = snapshot_;
            last_cmd = last_cmd_;
        }
        std::uint64_t relayed, rejected, stops, safety_stops;
        const char* blocked;
        int holder;
        const auto now = mono_ns();
        {
            std::lock_guard<std::mutex> lock(gate_mutex_);
            relayed = gate_.relayed();
            rejected = gate_.rejected();
            stops = gate_.watchdog_stops();
            safety_stops = gate_.safety_stops();
            blocked = options_.observe ? nullptr : block_text(gate_.block(now));
            holder = gate_.holder();
        }
        const bool enabled = s.have_state && !s.limp && !(s.policy == "held") && !(s.policy == "rest") && s.policy.size;
        auto& out = status_.data;
        out.clear();
        char number[64];
        auto field = [&](const char* key) { out += out.size() > 1 ? ",\"" : "\""; out += key; out += "\":"; };
        auto text = [&](const char* key, std::string_view value, bool null_if_empty = false) {
            field(key);
            if (null_if_empty && value.empty()) out += "null";
            else json_string(out, value);
        };
        auto flag = [&](const char* key, bool value) { field(key); out += value ? "true" : "false"; };
        auto integer = [&](const char* key, long long value) {
            field(key);
            std::snprintf(number, sizeof number, "%lld", value);
            out += number;
        };
        out += "{";
        text("mode", s.mode.view(), true);
        text("policy", s.policy.view(), true);
        flag("enabled", enabled);
        flag("fallen", s.fallen);
        flag("limp", s.limp);
        flag("picked_up", s.picked_up);
        if (s.gain >= 0) integer("gain", s.gain); else { field("gain"); out += "null"; }
        field("loop_hz");
        std::snprintf(number, sizeof number, "%.2f", s.loop_hz);
        out += number;
        integer("missed", static_cast<long long>(s.missed));
        text("move_source", s.source.view(), true);
        field("limited_by");
        out += "[";
        {
            std::string_view rest = s.limited_by.view();
            bool first = true;
            while (!rest.empty()) {
                const auto comma = rest.find(',');
                if (!first) out += ",";
                json_string(out, rest.substr(0, comma));
                first = false;
                if (comma == std::string_view::npos) break;
                rest.remove_prefix(comma + 1);
            }
        }
        out += "]";
        integer("api_version", s.api_version);
        flag("api_mismatch", s.api_version && s.api_version != kApiVersion);
        text("motion_blocked", blocked ? std::string_view(blocked) : std::string_view(), true);
        field("bridge");
        out += "{";
        const std::size_t inner = out.size();
        auto ifield = [&](const char* key) { out += out.size() > inner ? ",\"" : "\""; out += key; out += "\":"; };
        ifield("connected"); out += s.connected ? "true" : "false";
        ifield("observe_only"); out += options_.observe ? "true" : "false";
        ifield("commands"); out += options_.observe ? "\"none\"" : options_.remote_commands ? "\"network\"" : "\"robot_only\"";
        ifield("state_timeout_ms"); std::snprintf(number, sizeof number, "%d", options_.state_timeout_ms); out += number;
        ifield("holdoff_ms"); std::snprintf(number, sizeof number, "%d", options_.holdoff_ms); out += number;
        ifield("safety_stops"); std::snprintf(number, sizeof number, "%llu", static_cast<unsigned long long>(safety_stops)); out += number;
        ifield("state_age_ms");
        if (s.last_state) { std::snprintf(number, sizeof number, "%lld", static_cast<long long>((now - s.last_state) / 1000000)); out += number; }
        else out += "null";
        ifield("cmd_age_ms");
        if (last_cmd) { std::snprintf(number, sizeof number, "%lld", static_cast<long long>((now - last_cmd) / 1000000)); out += number; }
        else out += "null";
        ifield("relayed"); std::snprintf(number, sizeof number, "%llu", static_cast<unsigned long long>(relayed)); out += number;
        ifield("rejected"); std::snprintf(number, sizeof number, "%llu", static_cast<unsigned long long>(rejected)); out += number;
        ifield("watchdog_stops"); std::snprintf(number, sizeof number, "%llu", static_cast<unsigned long long>(stops)); out += number;
        ifield("cmd_holder");
        if (holder >= 0) json_string(out, source_topic(holder)); else out += "null";
        ifield("cmd_vel_publishers"); std::snprintf(number, sizeof number, "%d", s.cmd_publishers); out += number;
        ifield("frames"); std::snprintf(number, sizeof number, "%llu", static_cast<unsigned long long>(s.frames)); out += number;
        ifield("invalid_frames"); std::snprintf(number, sizeof number, "%llu", static_cast<unsigned long long>(s.invalid)); out += number;
        ifield("stamp"); out += s.clock_from_robotd ? "\"robotd\"" : "\"receipt\"";
        out += "}}";
        pub_status_->publish(status_);
    }

    std::shared_ptr<rclcpp::Node> node_;
    Options options_;
    Link state_link_, control_link_;
    robot::PackageHealth health_;
    State state_;
    Messages messages_;
    Messages::String status_;

    std::mutex gate_mutex_;
    Gate gate_;
    std::mutex snapshot_mutex_;
    Snapshot snapshot_;
    std::int64_t last_cmd_ = 0;
    std::mutex skills_mutex_;
    std::vector<std::string> skills_;
    std::mutex pending_mutex_;
    std::array<std::pair<std::int64_t, const char*>, 64> pending_{};
    std::atomic<std::int64_t> next_id_{100};
    std::mutex log_mutex_;
    Throttle reject_throttle_, invalid_log_, unknown_log_, zero_log_{1'000'000'000};
    std::atomic<std::int64_t> last_nonzero_sent_{0};
    FILE* trace_ = nullptr;
    struct TraceLine { std::int64_t received, written; Twist twist; };
    std::mutex trace_mutex_;
    std::vector<TraceLine> trace_lines_;
    std::atomic<std::int64_t> trace_received_{0};

    template <class T> using Pub = std::shared_ptr<rclcpp::Publisher<T>>;
    template <class T> using Sub = std::shared_ptr<rclcpp::Subscription<T>>;
    Pub<Messages::JointState> pub_joints_, pub_targets_;
    Pub<Messages::Imu> pub_imu_;
    Pub<Messages::Odometry> pub_odom_;
    Pub<Messages::PoseStamped> pub_pose_;
    Pub<Messages::Twist> pub_applied_;
    Pub<Messages::Clock> pub_clock_;
    Pub<Messages::String> pub_raw_, pub_status_;
    Pub<Messages::TF> pub_tf_;
    std::unique_ptr<BatteryPublisher> battery_;
    Sub<geometry_msgs::msg::Twist> sub_cmd_vel_, sub_sdk_cmd_vel_;
    Sub<std_msgs::msg::Float64MultiArray> sub_head_;
    Sub<std_msgs::msg::Float32> sub_mouth_;
    Sub<std_msgs::msg::String> sub_skill_;
    Sub<std_msgs::msg::Bool> sub_enable_;
    std::shared_ptr<rclcpp::TimerBase> status_timer_;
};

void usage() {
    std::fprintf(stderr,
        "Usage: duck_bridge [--socket PATH] [--namespace NS] [--hz N] [--skills a,b] [--trace FILE] [--observe]\n"
        "                   [--state-timeout-ms 50..400] [--holdoff-ms 500..30000]\n"
        "       duck_bridge --self-test | --version\n"
        "Environment: MICRODUCK_SOCKET or ROBOTD_SOCKET, DUCK_NAMESPACE, DUCK_BRIDGE_SKILLS, DUCK_BRIDGE_TRACE,\n"
        "             DUCK_BRIDGE_STATE_TIMEOUT_MS, DUCK_BRIDGE_HOLDOFF_MS, DUCK_REMOTE_COMMANDS=allow (status only)\n");
}

}  // namespace
}  // namespace duck_bridge

int main(int argc, char** argv) {
    using namespace duck_bridge;
    Options options;
    for (const char* name : {"MICRODUCK_SOCKET", "ROBOTD_SOCKET"}) {
        if (options.socket.empty() && std::getenv(name) && *std::getenv(name)) options.socket = std::getenv(name);
    }
    if (options.socket.empty()) options.socket = "/run/robotd.sock";
    const char* ns = std::getenv("DUCK_NAMESPACE");
    options.ns = ns && *ns ? ns : ROBOT_NODE_NAMESPACE;
    if (const char* skills = std::getenv("DUCK_BRIDGE_SKILLS")) { options.skills = skills; options.skills_given = true; }
    if (const char* trace = std::getenv("DUCK_BRIDGE_TRACE")) options.trace = trace;
    if (const char* v = std::getenv("DUCK_BRIDGE_STATE_TIMEOUT_MS"); v && *v) options.state_timeout_ms = std::atoi(v);
    if (const char* v = std::getenv("DUCK_BRIDGE_HOLDOFF_MS"); v && *v) options.holdoff_ms = std::atoi(v);
    if (const char* v = std::getenv("DUCK_REMOTE_COMMANDS")) options.remote_commands = std::string_view(v) == "allow";
    for (int i = 1; i < argc; ++i) {
        const std::string_view arg(argv[i]);
        auto value = [&]() -> std::string {
            if (i + 1 >= argc) { usage(); std::exit(2); }
            return argv[++i];
        };
        if (arg == "--socket") options.socket = value();
        else if (arg == "--namespace") options.ns = value();
        else if (arg == "--hz") options.hz = std::atoi(value().c_str());
        else if (arg == "--skills") { options.skills = value(); options.skills_given = true; }
        else if (arg == "--trace") options.trace = value();
        else if (arg == "--state-timeout-ms") options.state_timeout_ms = std::atoi(value().c_str());
        else if (arg == "--holdoff-ms") options.holdoff_ms = std::atoi(value().c_str());
        else if (arg == "--self-test") options.self_test = true;
        else if (arg == "--observe") options.observe = true;
        else if (arg == "--version") { std::puts(kVersion); return 0; }
        else if (arg == "-h" || arg == "--help") { usage(); return 0; }
        else if (arg == "--ros-args") break;
        else { usage(); return 2; }
    }
    if (options.hz < 1 || options.hz > 1000) { usage(); return 2; }
    // The freshness window must close well before robotd's 500 ms deadman, and must
    // cover at least three frames at the subscribed rate.
    if (options.state_timeout_ms < 50 || options.state_timeout_ms > 400 ||
        options.state_timeout_ms * options.hz < 3000) {
        std::fprintf(stderr, "duck_bridge: --state-timeout-ms must be 50..400 and cover 3 frames at --hz\n");
        return 2;
    }
    if (options.holdoff_ms < 500 || options.holdoff_ms > 30000) { usage(); return 2; }
    // Zenoh batches small messages for up to 1 ms by default. Measured in SIM, that
    // batching alone put the publish->receive p95 at 1.1 ms instead of 0.25 ms, so
    // the bridge turns it off unless the user already chose a batching setting.
    start_watchdog();  // also bounds a hanging --self-test
    if (options.self_test) {
        // The install check proves loader, libraries and node creation only. It must not
        // join, or wait for, whatever Zenoh network the robot is on.
        unsetenv("ZENOH_ROUTER");
        unsetenv("ZENOH_SESSION_CONFIG_URI");
        setenv("ZENOH_CONFIG_OVERRIDE",
               "mode=\"peer\";scouting/multicast/enabled=false;scouting/gossip/enabled=false;"
               "listen/endpoints=[\"tcp/127.0.0.1:0\"];connect/endpoints=[];"
               "transport/shared_memory/enabled=false", 1);
    }
    {
        const char* current = std::getenv("ZENOH_CONFIG_OVERRIDE");
        std::string overrides = current ? current : "";
        if (overrides.find("batching") == std::string::npos) {
            if (!overrides.empty()) overrides += ';';
            overrides += "transport/link/tx/queue/batching/enabled=false";
            setenv("ZENOH_CONFIG_OVERRIDE", overrides.c_str(), 1);
        }
    }
    try {
        rclcpp::init(argc, argv);
        chain_stop_signals();  // after LWRCL installed its own handlers, which still run
        auto node = std::make_shared<rclcpp::Node>("duck_bridge", options.ns);
        if (options.self_test) {
            Bridge bridge(node, options);
            std::printf("%s self-test OK: node %s, robotd socket %s\n", kVersion,
                        std::string(node->get_fully_qualified_name()).c_str(), options.socket.c_str());
            std::fflush(stdout);
            // Loader, libraries and node creation are proven, which is all the install check
            // needs. Exit without tearing the Zenoh session down: that teardown proves nothing
            // and only adds time under qemu-user. (The hangs once seen here were in node
            // creation, LWRCL's waitset lost wakeup, not in teardown; LWRCL fixes that.)
            std::_Exit(0);
        }
        log("%s starting: node %s, robotd %s", kVersion, std::string(node->get_fully_qualified_name()).c_str(),
            options.socket.c_str());
        Bridge bridge(node, options);
        std::thread state([&] { bridge.state_loop(); });
        std::thread control([&] { bridge.control_loop(); });
        g_running.store(true);
        rclcpp::spin(node);  // returns on SIGINT/SIGTERM, which also ends both loops
        control.join();
        state.join();
        // The zero move goes out on the plain robotd socket before Zenoh is torn down:
        // closing a session can take seconds, and systemd stops us after 5.
        bridge.shutdown();
        rclcpp::shutdown();
    } catch (const std::exception& e) {
        log("fatal: %s", e.what());
        return 1;
    }
    return 0;
}
