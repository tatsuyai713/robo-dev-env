#include <rclcpp/rclcpp.hpp>
// LWRCL Zenoh provides Serialization<T>. Use Native's direct CDR buffer codec for IPC.
#include <dds/topic/TopicTraits.hpp>
#define LWRCL_NATIVE_RUNTIME 1
#include <transport/route_config.hpp>
#include <transport/idl.hpp>
#undef LWRCL_NATIVE_RUNTIME
#include <cstdlib>
#include <thread>
#include "guard.hpp"
#include "routes.hpp"
#include "contract.hpp"
#ifdef S1_TELEMETRY_AUTH
#include "telemetry_auth.hpp"
#include <std_msgs/msg/byte_multi_array.hpp>
#endif

namespace {
std::shared_ptr<lwrcl::native::Context> context(std::string& directory) {
    const char* value = std::getenv("ROS_DOMAIN_ID");
    const std::string id = value ? value : "0";
    size_t end = 0;
    const int domain = std::stoi(id, &end);
    if (domain < 0 || end != id.size()) throw std::invalid_argument("Invalid ROS_DOMAIN_ID");
    const auto suffix = "-" + std::to_string(domain);
    if (auto file = std::getenv("LWRCL_NATIVE_CONFIG")) {
        auto config = YAML::LoadFile(file);
        auto dir = config["lwrcl"]["ipc_directory"];
        directory = dir.as<std::string>() + suffix;
        dir = directory;
        return lwrcl::native::context_from_yaml(config);
    }
    const char* dir = std::getenv("LWRCL_IPC_DIR");
#ifdef __ANDROID__
    if (!dir) throw std::invalid_argument("Set LWRCL_IPC_DIR on Android");
#endif
    const std::string path = dir ? dir : "/tmp/lwrcl-" + std::to_string(geteuid());
    directory = path + suffix;
    return std::make_shared<lwrcl::native::Context>(directory);
}

// One relay per Native domain and robot. A second binary could contain the reverse routes.
lwrcl::native::Fd lock_relay(const std::string& directory, const std::string& ns) {
    using namespace lwrcl::native;
    const std::string path = directory + "/.onboard_relay_" + ns.substr(1);
    Fd lock(checked(open(path.c_str(), O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600), "relay lock"));
    struct flock request{};
    request.l_type = F_WRLCK;
    request.l_whence = SEEK_SET;
    checked(fcntl(lock.get(), F_SETLK, &request), "relay lock already held or unavailable");
    return lock;
}

std::string robot_namespace() {
#ifdef RELAY_SIM
    return "/sim";
#else
    const char* value = std::getenv(namespace_env);
    const std::string ns = value ? value : "";
    if (ns.rfind(namespace_prefix, 0) != 0 || ns.size() == std::strlen(namespace_prefix) ||
        ns.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_", 1) != std::string::npos)
        throw std::invalid_argument(namespace_env);
    return ns;
#endif
}

struct Relay {
    std::shared_ptr<lwrcl::native::Node> local;
    std::shared_ptr<rclcpp::Node> peer = std::make_shared<rclcpp::Node>("onboard_relay");
    std::vector<std::shared_ptr<void>> subscriptions;

    std::vector<std::shared_ptr<Monitor>> monitors;

    void report() {
        for (auto& monitor : monitors) monitor->report();
    }

    std::shared_ptr<MotionGate> gate = std::make_shared<MotionGate>();
    template<class T> void observe_bridge(const std::string& topic) {
        subscriptions.push_back(peer->create_subscription<T>(topic, 1,
            [safety = gate](typename T::SharedPtr msg) {
                safety->status(msg->data, Monotonic::now());
            }));
    }

    template<class T, Motion kind = Motion::none> void native_to_zenoh(const std::string& topic, const rclcpp::QoS& qos) {
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = peer->create_publisher<T>(topic, qos);
        subscriptions.push_back(local->create_subscription<T>(topic, qos,
            [writer, monitor, safety = gate](std::shared_ptr<const T> msg, const lwrcl::MessageInfo& info) {
                const auto start = Monotonic::now();
                const auto now = wall_ns();
                const auto source = std::chrono::duration_cast<std::chrono::nanoseconds>(
                    info.source_timestamp.time_since_epoch()).count();
                if constexpr (kind != Motion::none) {
                    if (!safety->allow(start, now, source)) {
                        if constexpr (kind == Motion::velocity) writer->publish(T{});
                        return monitor->drop();
                    }
                }
                writer->publish(*msg);
                monitor->record(now, source, start);
            }));
    }
#ifdef S1_TELEMETRY_AUTH
    s1::TelemetryAuth auth{};
    template<class T, Sensor kind> void authenticated(const std::string& topic, const rclcpp::QoS& qos) {
        using Envelope = std_msgs::msg::ByteMultiArray;
        static_assert(kind == Sensor::imu || kind == Sensor::odometry);
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = local->create_publisher<T>(topic, qos);
        auto wire = topic.substr(0,topic.rfind('/')) + "/sdk/auth" + topic.substr(topic.rfind('/'));
        subscriptions.push_back(peer->create_subscription<Envelope>(wire, qos,
            [this, writer, monitor, gate = Ingress{}](Envelope::SharedPtr packet) mutable {
                const auto start = Monotonic::now();
                const auto& data = packet->data;
                if (!auth.verify(kind == Sensor::imu ? 1 : 2, data)) return monitor->drop();
                auto msg = std::make_shared<T>();
                lwrcl::Serialization<T>::deserialize_from_buffer(data.data()+4,data.size()-36,msg.get());
                auto now = wall_ns();
                if (!gate.accept<kind>(*msg, now)) return monitor->drop();
                writer->publish(std::shared_ptr<const T>(std::move(msg)));
                monitor->record(now, gate.last, start);
            }));
    }
#endif
    template<class T, Sensor kind> void zenoh_to_native(const std::string& topic, const rclcpp::QoS& qos) {
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = local->create_publisher<T>(topic, qos);
        subscriptions.push_back(peer->create_subscription<T>(topic, qos,
            [writer, monitor, gate = Ingress{}](typename T::SharedPtr msg) mutable {
                const auto start = Monotonic::now();
                const auto now = wall_ns();
                if (!gate.accept<kind>(*msg, now)) return monitor->drop();
                writer->publish(std::shared_ptr<const T>(std::move(msg)));
                monitor->record(now, gate.last, start);
            }));
    }
};
}

int main(int argc, char** argv) {
    try {
        int ready = -1;
        if (argc == 3 && std::strcmp(argv[1], "--ready-fd") == 0) {
            size_t end = 0;
            ready = std::stoi(argv[2], &end);
            struct stat info{};
            if (ready < 0 || argv[2][end] || fstat(ready, &info) || !S_ISFIFO(info.st_mode)) return 2;
            argc = 1;
            argv[1] = nullptr;
        } else if (argc != 1) return 2;
        const auto ns = robot_namespace();
        std::string directory;
        auto graph = context(directory);
        auto lock = lock_relay(directory, ns);
        rclcpp::init(argc, argv);
        Relay relay{std::make_shared<lwrcl::native::Node>(graph)};
        routes(relay, ns);
        auto watchdog = relay.peer->create_wall_timer(std::chrono::seconds(5), [&] { relay.report(); });
        lwrcl::native::Executor executor;
        executor.add_node(relay.local);
        std::exception_ptr failure;
        std::thread local([&] {
            try { executor.spin(); }
            catch (...) { failure = std::current_exception(); rclcpp::shutdown(); }
        });
        try {
            if (ready >= 0) {
                if (write(ready, relay_ready, sizeof relay_ready) != sizeof relay_ready) throw std::runtime_error("relay readiness pipe closed");
                close(ready);
            }
            rclcpp::spin(relay.peer);
        }
        catch (...) { executor.cancel(); local.join(); throw; }
        executor.cancel();
        local.join();
        relay.report();
        if (failure) std::rethrow_exception(failure);
        rclcpp::shutdown();
    } catch (const std::exception& error) {
        std::cerr << "onboard_relay: " << error.what() << '\n';
        return 1;
    }
}
