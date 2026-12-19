#include <microduck/dynamixel.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <rclcpp/rclcpp.hpp>
#include <rmw/rmw.h>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/string.hpp>
#include <nlohmann/json.hpp>
#include <iostream>
#include <fstream>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <optional>
#include <random>
#include <thread>

namespace {
using namespace microduck::io;
using namespace std::chrono_literals;
using Json = nlohmann::json;
using String = std_msgs::msg::String;
using Twist = geometry_msgs::msg::Twist;
using JointState = sensor_msgs::msg::JointState;
using ImuMsg = sensor_msgs::msg::Imu;
using Node = std::shared_ptr<rclcpp::Node>;
constexpr auto sample_topic = "microduck/control/sample";
constexpr auto goal_topic = "microduck/control/goal";
constexpr auto health_topic = "microduck/control/health";
constexpr auto trace_topic = "microduck/control/trace";
constexpr int64_t cycle = 20000000;
struct Options {
    std::string role, port, mount;
    int steps = 0;
    bool bench = false, sim = false;
};
Options parse(int argc, char **argv) {
    require(argc >= 2,
            "duck_nodes bus|hold|policy|record [--steps N] [--port TTY --mount zero3|beta [--bench]]");
    Options o;
    o.role = argv[1];
    for (int i = 2; i < argc; i++) {
        std::string arg = argv[i];
        if (arg == "--sim") {
            o.sim = true;
            continue;
        }
        if (arg == "--bench") {
            o.bench = true;
            continue;
        }
        require(i + 1 < argc, "missing value");
        std::string value = argv[++i];
        if (arg == "--steps") {
            require(value.find_first_not_of("0123456789") == std::string::npos, "invalid steps");
            o.steps = std::stoi(value);
        } else if (arg == "--port")
            o.port = value;
        else if (arg == "--mount")
            o.mount = value;
        else
            throw std::runtime_error("unknown option " + arg);
    }
    require(!o.sim || o.port.empty(), "sim requires a virtual bus");
    require(!o.bench || o.steps > 0, "bench requires a finite --steps");
    if (o.port.empty())
        require(o.mount.empty() && !o.bench, "bench requires a serial device");
    else
        require(o.role == "bus" && (o.mount == "beta" || o.mount == "zero3"),
                "specify bus and --mount beta|zero3");
    if (std::strcmp(rmw_get_implementation_identifier(), "rmw_lwrcl_native") != 0)
        require(!o.bench, "physical output requires Native local IPC");
    return o;
}
template <class Pub> void emit(const Pub &pub, const Json &json) {
    String msg;
    msg.data = json.dump();
    pub->publish(msg);
}
struct Telemetry {
    std::shared_ptr<rclcpp::Publisher<JointState>> joints;
    std::shared_ptr<rclcpp::Publisher<ImuMsg>> imu;
    explicit Telemetry(Node node)
        : joints(node->create_publisher<JointState>("microduck/joint_states", 1)),
          imu(node->create_publisher<ImuMsg>("microduck/imu", 1)) {}
    void publish(const Sample &s) {
        JointState j{};
        auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
                      std::chrono::system_clock::now().time_since_epoch())
                      .count();
        j.header.stamp.sec = ns / 1000000000;
        j.header.stamp.nanosec = ns % 1000000000;
        j.name.assign(names.begin(), names.end());
        j.position.assign(s.q.begin(), s.q.end());
        j.velocity.assign(s.dq.begin(), s.dq.end());
        joints->publish(j);
        if (!s.ready)
            return;
        ImuMsg m{};
        m.header = j.header;
        m.header.frame_id = "trunk_base";
        m.orientation.w = s.quat[0];
        m.orientation.x = s.quat[1];
        m.orientation.y = s.quat[2];
        m.orientation.z = s.quat[3];
        m.angular_velocity.x = s.gyro[0];
        m.angular_velocity.y = s.gyro[1];
        m.angular_velocity.z = s.gyro[2];
        m.linear_acceleration_covariance[0] = -1.;
        imu->publish(m);
    }
};
Joints angles(const Json &j) {
    require(j.is_array() && j.size() == 15, "expected 15 targets");
    for (auto &v : j)
        require(v.is_number(), "invalid target");
    auto q = j.get<Joints>();
    validate(q);
    return q;
}
void bus(const Options &o) {
    const bool mock = o.port.empty();
    std::unique_ptr<JointIO> io;
    if (mock)
        io = std::make_unique<Mock>();
    else
        io = std::make_unique<Dynamixel>(o.port, o.mount == "beta", o.bench);
    auto node = std::make_shared<rclcpp::Node>("duck_bus", o.sim ? "/sim" : "/");
    auto samples = node->create_publisher<String>(sample_topic, 1);
    auto health = node->create_publisher<String>(health_topic, 4);
    Telemetry telemetry(node);
    std::optional<Json> goal;
    auto input = node->create_subscription<String>(goal_topic, 1, [&](String::SharedPtr m) {
        if (mock || o.bench)
            goal = Json::parse(m->data);
    });
    auto session = std::to_string(now()) + "-" + std::to_string(std::random_device{}());
    std::string owner;
    auto next = std::chrono::steady_clock::now();
    const auto started = now();
    int64_t last_write = 0, missed = 0;
    int seq = 0, writes = 0;
    const auto mode = o.sim ? "mujoco" : mock ? "mock" : o.bench ? "bench" : "read-only";
    try {
        while (rclcpp::ok() && (!o.steps || seq < o.steps)) {
            auto s = io->read();
            Json truth;
            if (o.sim) {
                std::string line;
                require(bool(std::getline(std::cin, line)), "simulation disconnected");
                auto input = Json::parse(line);
                s.q = input.at("joints").get<Joints>();
                s.dq = input.at("velocities").get<Joints>();
                s.gyro = input.at("gyro").get<Vec>();
                s.gravity = input.at("gravity").get<Vec>();
                s.quat = input.at("quat").get<Quat>();
                truth = input.at("truth");
                if (!seq)
                    next = std::chrono::steady_clock::now();
            }
            auto stamp = now();
            if (o.bench && !last_write)
                require(stamp - started < 2000000000LL, "arming timeout");
            if (o.bench && last_write)
                require(stamp - last_write < 3 * cycle, "goal timeout");
            ++seq;
            Json frame = {{"session", session},
                          {"seq", seq},
                          {"t_ns", stamp},
                          {"mode", mode},
                          {"joints", s.q},
                          {"velocities", s.dq},
                          {"currents_ma", s.ma},
                          {"voltage_v", s.voltage},
                          {"temperature_c", s.temperature},
                          {"ready", s.ready},
                          {"imu", {{"gyro", s.gyro}, {"gravity", s.gravity}, {"quat", s.quat}}}};
            frame["names"] = names;
            if (mock) {
                frame.erase("currents_ma");
                frame.erase("voltage_v");
                frame.erase("temperature_c");
            }
            if (o.sim)
                frame["truth"] = truth;
            emit(samples, frame);
            telemetry.publish(s);
            next += 20ms;
            bool used = false;
            Json applied = nullptr;
            do {
                rclcpp::spin_some(node);
                if (goal) {
                    auto g = std::move(*goal);
                    goal.reset();
                    if (g.at("session") == session && g.at("seq") == seq && g.at("t_ns") == stamp &&
                        !used && now() < stamp + cycle && std::chrono::steady_clock::now() < next) {
                        auto sender = g.at("controller").get<std::string>();
                        require(!sender.empty() && (owner.empty() || owner == sender),
                                "controller changed");
                        auto q = angles(g.at("targets"));
                        check_sensors(s);
                        if (o.bench && last_write)
                            require(now() - last_write < 3 * cycle, "goal timeout");
                        if (o.sim)
                            applied = q;
                        else
                            io->write(q);
                        owner = sender;
                        used = true;
                        last_write = now();
                        ++writes;
                    }
                }
                if (o.bench && last_write && now() - last_write > 3 * cycle)
                    throw std::runtime_error("goal timeout");
                if (used || (!mock && !o.bench))
                    break;
                std::this_thread::sleep_for(250us);
            } while (rclcpp::ok() && std::chrono::steady_clock::now() < next - 500us);
            if (std::chrono::steady_clock::now() > next) {
                ++missed;
                if (o.bench && last_write)
                    throw std::runtime_error("cycle overrun");
                next = std::chrono::steady_clock::now();
            }
            if (o.sim)
                std::cout << applied.dump() << std::endl;
            emit(health, {{"session", session},
                          {"seq", seq},
                          {"mode", mode},
                          {"ready", s.ready},
                          {"applied", used},
                          {"writes", writes},
                          {"overruns", missed},
                          {"t_ns", now()}});
            std::this_thread::sleep_until(next);
        }
        io->stop();
    } catch (const std::exception &err) {
        // A failed stop must not hide the fault report.
        std::string fault = err.what();
        try {
            io->stop();
        } catch (const std::exception &failed) {
            fault += std::string("; stop failed: ") + failed.what();
        }
        emit(health, {{"session", session}, {"seq", seq}, {"fault", fault}});
        throw;
    }
    std::cerr << "mode=" << mode << " frames=" << seq << " writes=" << writes << " overruns=" << missed
              << std::endl;
}
void signal_ready(const Options &o) {
    if (const auto *dir = std::getenv("DUCK_READY_DIR")) {
        std::ofstream file(std::string(dir) + "/" + o.role + ".ready");
        require(bool(file << "ready" << std::endl), "failed to mark ready");
    }
}
void control(const Options &o) {
    auto node = std::make_shared<rclcpp::Node>("duck_" + o.role, o.sim ? "/sim" : "/");
    const auto id = std::to_string(now()) + "-" + o.role;
    auto output = node->create_publisher<String>(goal_topic, 1);
    auto trace = node->create_publisher<String>(trace_topic, 1);
    int64_t received = 0;
    Vec cmd{};
    auto velocity =
        node->create_subscription<Twist>("microduck/sdk/cmd_vel", 1, [&](Twist::SharedPtr m) {
            cmd = {m->linear.x, m->linear.y, m->angular.z};
            constexpr Vec limits{.1, .05, .3};
            for (int i = 0; i < 3; i++) {
                require(std::isfinite(cmd[i]), "non-finite velocity");
                cmd[i] = std::clamp(cmd[i], -limits[i], limits[i]);
            }
            received = now();
        });
    std::optional<Json> sample;
    auto sub = node->create_subscription<String>(
        sample_topic, 1, [&](String::SharedPtr m) { sample = Json::parse(m->data); });
    std::optional<Joints> hold;
    std::string session;
    int count = 0, seq = 0;
    auto last = now();
    signal_ready(o);
    while (rclcpp::ok() && (!o.steps || count < o.steps)) {
        rclcpp::spin_some(node);
        require(now() - last < 5000000000LL, "sample timeout");
        if (!sample) {
            std::this_thread::sleep_for(250us);
            continue;
        }
        Json s = std::move(*sample);
        sample.reset();
        if (!s.at("ready").get<bool>())
            continue;
        auto t = s.at("t_ns").get<int64_t>();
        if (t > now() || now() - t >= cycle)
            continue;
        if (session.empty())
            session = s.at("session").get<std::string>();
        require(session == s.at("session"), "bus restarted");
        if (s.at("seq").get<int>() <= seq)
            continue;
        seq = s.at("seq").get<int>();
        last = now();
        if (!hold)
            hold = angles(s.at("joints"));
        Json g = {{"session", session}, {"seq", seq}, {"t_ns", t}, {"controller", id}};
        if (o.role == "hold")
            g["targets"] = *hold;
        else {
            s["command"] = now() - received < 250000000 ? cmd : Vec{};
            s["home"] = home;
            std::cout << s.dump() << std::endl;
            std::string line;
            require(bool(std::getline(std::cin, line)), "policy stopped");
            auto result = Json::parse(line);
            g["targets"] = angles(result.at("targets"));
            result["session"] = session;
            result["seq"] = seq;
            result["t_ns"] = t;
            result["elapsed_ns"] = now() - last;
            result["command"] = s["command"];
            emit(output, g);
            emit(trace, result);
        }
        if (o.role == "hold")
            emit(output, g);
        ++count;
    }
}
void record(const Options &o) {
    auto node = std::make_shared<rclcpp::Node>("duck_recorder", o.sim ? "/sim" : "/");
    std::vector<std::shared_ptr<void>> subs;
    int n = 0;
    auto last = now();
    for (auto topic : {sample_topic, goal_topic, health_topic, trace_topic}) {
        subs.push_back(node->create_subscription<String>(topic, 64, [&, topic](String::SharedPtr m) {
            auto j = Json::parse(m->data);
            j["topic"] = topic;
            std::cout << j.dump() << '\n';
            require(bool(std::cout), "recording write failed");
            if (topic == health_topic) {
                ++n;
                last = now();
            }
        }));
    }
    signal_ready(o);
    while (rclcpp::ok() && (!o.steps || n < o.steps)) {
        rclcpp::spin_some(node);
        require(now() - last < 5000000000LL, "recording timeout");
        std::this_thread::sleep_for(1ms);
    }
    std::cout.flush();
}
} // namespace
int main(int argc, char **argv) try {
    auto o = parse(argc, argv);
    rclcpp::init(argc, argv);
    struct Shutdown {
        ~Shutdown() { rclcpp::shutdown(); }
    } shutdown;
    if (o.role == "bus")
        bus(o);
    else if (o.role == "hold" || o.role == "policy")
        control(o);
    else if (o.role == "record")
        record(o);
    else
        throw std::runtime_error("expected bus, hold, policy or record");
} catch (const std::exception &e) {
    std::cerr << "duck_nodes: " << e.what() << std::endl;
    return 1;
}
