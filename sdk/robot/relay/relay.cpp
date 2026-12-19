// Plain rclcpp: one node on Zenoh (the default context) and one on the robot's Native IPC graph (a
// context of its own whose enclave "/" names that graph, see the LWRCL rclcpp documentation).
#include <rclcpp/rclcpp.hpp>
#include <cctype>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <sys/stat.h>
#include <system_error>
#include <thread>
#include <unistd.h>
#include "middleware.hpp"
#include "guard.hpp"
#include "routes.hpp"
#include "contract.hpp"
#ifdef ROBOT_FOLLOW
#include <s1/follow_rates.hpp>  // the same check as the Zenoh hardware node
#endif
#ifdef S1_TELEMETRY_AUTH
#include "telemetry_auth.hpp"
#include <std_msgs/msg/byte_multi_array.hpp>
#endif

namespace {
// An open lock file (fcntl locks belong to the process and end with the descriptor).
struct Fd {
    int fd = -1;
    explicit Fd(int value) : fd(value) {}
    Fd(Fd&& other) noexcept : fd(other.fd) { other.fd = -1; }
    Fd& operator=(Fd&&) = delete;
    ~Fd() { if (fd >= 0) close(fd); }
};

Fd lock_file(const std::string& path, short type, const std::string& failure) {
    Fd lock(open(path.c_str(), O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600));
    if (lock.fd < 0) throw std::system_error(errno, std::generic_category(), "relay lock");
    struct flock request{};
    request.l_type = type;
    request.l_whence = SEEK_SET;
    if (fcntl(lock.fd, F_SETLK, &request) < 0) throw std::system_error(errno, std::generic_category(), failure);
    return lock;
}

// One relay per Native domain and robot. A second binary could contain the reverse routes.
// The relays of an IPC group (io.yaml runtime.ipc_group) share the domain instead and
// claim each bridged topic, see Relay::claim. The two kinds never share a domain.
Fd lock_relay(const std::string& directory, const std::string& ns) {
#ifdef ROBOT_IPC_GROUP
    const short type = F_RDLCK;
#else
    const short type = F_WRLCK;
#endif
    // The IPC directory as Native creates it (the lock is taken before the node exists).
    if (mkdir(directory.c_str(), 0700) < 0 && errno != EEXIST)
        throw std::system_error(errno, std::generic_category(), "relay IPC directory " + directory);
    return lock_file(directory + "/.onboard_relay_" + ns.substr(1), type, "relay lock already held or unavailable");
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
    std::shared_ptr<rclcpp::Node> local;  // on the Native IPC graph
    std::shared_ptr<rclcpp::Node> peer = std::make_shared<rclcpp::Node>("onboard_relay");
    std::vector<std::shared_ptr<void>> subscriptions;

    std::vector<std::shared_ptr<Monitor>> monitors;
    std::string directory;
    std::vector<Fd> claims;

    // Every route calls this with its Native topic. In an IPC group, a topic bridged by
    // two relays would arrive twice, or loop forever when the directions differ.
    // The lock file name percent-encodes the topic (every byte but [A-Za-z0-9_-], '%' too),
    // so two different topics never share a file. fcntl locks belong to the process and do
    // not exclude each other within it: one relay bridging a topic in both directions is not
    // caught here, only two relays of the group.
    void claim(const std::string& topic) {
#ifdef ROBOT_IPC_GROUP
        std::string name;
        for (unsigned char c : topic) {
            if (std::isalnum(c) || c == '_' || c == '-') { name += char(c); continue; }
            static const char hex[] = "0123456789ABCDEF";
            name += '%'; name += hex[c >> 4]; name += hex[c & 15];
        }
        claims.push_back(lock_file(directory + "/.relay_route." + name, F_WRLCK,
            "IPC group " ROBOT_IPC_GROUP ": another app already relays " + topic));
#else
        (void)topic;
#endif
    }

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
        claim(topic);
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = peer->create_publisher<T>(topic, qos);
        subscriptions.push_back(local->create_subscription<T>(topic, qos,
            [writer, monitor, safety = gate](typename T::ConstSharedPtr msg, const rclcpp::MessageInfo& info) {
                const auto start = Monotonic::now();
                const auto now = wall_ns();
                const int64_t source = info.get_rmw_message_info().source_timestamp;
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
        claim(topic);
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = local->create_publisher<T>(topic, qos);
        auto wire = topic.substr(0,topic.rfind('/')) + "/sdk/auth" + topic.substr(topic.rfind('/'));
        subscriptions.push_back(peer->create_subscription<Envelope>(wire, qos,
            [this, writer, monitor, gate = Ingress{}, cdr = rclcpp::SerializedMessage()](Envelope::ConstSharedPtr packet) mutable {
                const auto start = Monotonic::now();
                const auto& data = packet->data;
                if (!auth.verify(kind == Sensor::imu ? 1 : 2, data)) return monitor->drop();
                // The CDR between the 4-byte envelope header and the 32-byte MAC (reused buffer).
                const size_t size = data.size() - 36;
                cdr.reserve(size);
                auto& raw = cdr.get_rcl_serialized_message();
                std::memcpy(raw.buffer, data.data() + 4, size);
                raw.buffer_length = size;
                auto msg = std::make_unique<T>();
                rclcpp::Serialization<T>().deserialize_message(&cdr, msg.get());
                auto now = wall_ns();
                if (!gate.accept<kind>(*msg, now)) return monitor->drop();
                writer->publish(std::move(msg));
                monitor->record(now, gate.last, start);
            }));
    }
#endif
#ifdef ROBOT_FOLLOW
    template<class T> void follow(const std::string& ns) {
        const auto once=std::getenv("S1_ONESHOT");
        if (!once || std::strcmp(once,"1")) throw std::runtime_error("follow requires a temporary session");
        claim(ns+"/local/follow_rates");
        using Drive=geometry_msgs::msg::Twist;
        using Head=robomaster_msgs::msg::GimbalCommand;
        auto wheels=peer->create_publisher<Drive>(ns+"/cmd_vel",1);
        auto head=peer->create_publisher<Head>(ns+"/cmd_gimbal",1);
        using Status=std_msgs::msg::String;
        subscriptions.push_back(peer->create_subscription<Status>(ns+"/sdk/ack",5,
            [last=std::string{}](Status::SharedPtr msg) mutable {
                if(last!=msg->data && msg->data.find("enabled")==std::string::npos) {
                    last=msg->data;
                    std::fprintf(stderr,"%s ack %.180s\n",last.find("led_status")==std::string::npos?"drive":"led",last.c_str());
                }
            }));
        subscriptions.push_back(local->create_subscription<T>(ns+"/local/follow_rates",rclcpp::QoS(1),
            [wheels,head,last=int64_t{0},stops=0,refused=s1::FollowRejectLog{}](typename T::ConstSharedPtr in) mutable {
                // Checked and limited by the code the hardware node uses for its own subscription.
                const auto rates=s1::follow_rates(*in,wall_ns(),last);
                refused(rates,"relay");  // still a stop, but say why (throttled)
                Drive d{}; Head h{};
                d.linear.x=rates.vx; d.linear.y=rates.vy; d.angular.z=rates.wz;
                h.yaw_speed=rates.yaw; h.pitch_speed=rates.pitch;
                wheels->publish(d);
                if(h.yaw_speed || h.pitch_speed) stops=0;
                if(stops<3) head->publish(h);
                if(!h.yaw_speed && !h.pitch_speed && stops<3) ++stops;
            }));
    }
#endif
#ifdef ROBOT_RAW_IMAGE
    template<class T, bool color = false> void raw_image(const std::string& topic, const rclcpp::QoS& qos) {
        claim(topic);
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = local->create_publisher<T>(topic, qos);
        if (color && !writer->can_loan_messages())
            throw std::runtime_error("FixedImage requires Native SHM loans");
        using Image = sensor_msgs::msg::Image;
        // Accept only frames the camera on this robot wrote into shared memory.
        subscriptions.push_back(peer->create_subscription<Image>(
            topic.substr(0, topic.rfind('/')) + (color?"/gal_yuy2":"/gal_gray"), qos,
            [writer, monitor, output = topic.substr(topic.rfind('/')), gate = Ingress{}](
                std::shared_ptr<const Image> in, const rclcpp::MessageInfo& info) mutable {
                const auto start = Monotonic::now();
                const auto now = wall_ns();
                if (!relay_middleware::from_shared_memory(info) || in->data.size() != (color?460800u:230400u) ||
                    !(color ? gate.accept<Sensor::gal_yuy2>(*in, now)
                            : gate.accept<Sensor::gal_gray>(*in, now))) return monitor->drop();
                if constexpr (color) {
                    auto loan=writer->borrow_loaned_message();
                    auto& frame=loan.get();
                    const auto& id=in->header.frame_id;
                    if(id.size()>frame.header.frame_id.data.size() || in->encoding.size()>frame.encoding.data.size() || in->data.size()!=frame.data.size())
                        return monitor->drop();
                    frame.header.stamp.sec=in->header.stamp.sec;
                    frame.header.stamp.nanosec=in->header.stamp.nanosec;
                    frame.header.frame_id.size=id.size();
                    std::copy(id.begin(),id.end(),frame.header.frame_id.data.begin());
                    frame.width=in->width;
                    frame.height=in->height;
                    frame.step=in->step;
                    frame.encoding.size=in->encoding.size();
                    std::copy(in->encoding.begin(),in->encoding.end(),frame.encoding.data.begin());
                    std::memcpy(frame.data.data(),in->data.data(),frame.data.size());
                    writer->publish(std::move(loan));
                } else {
                    auto msg = std::make_unique<T>();
                    msg->header = in->header;
                    msg->height = in->height;
                    msg->width = in->width;
                    msg->encoding = in->encoding;
                    msg->is_bigendian = in->is_bigendian;
                    msg->step = in->step;
                    if (output == "/image_small") {
                        msg->width = msg->step = 160;
                        msg->height = 90;
                        msg->data.resize(160*90);
                        for (unsigned y=0;y<90;++y) {
                            const auto* row=in->data.data()+(4*y+1)*640+1;
                            for (unsigned x=0;x<160;++x,row+=4)
                                msg->data[160*y+x]=(row[0]+row[1]+row[640]+row[641]+2)/4;
                        }
                    } else if (output == "/patches") {
                        msg->width = msg->step = 320;
                        msg->height = 30;
                        msg->data.resize(320*30);
                        for (unsigned y=0; y<30; ++y) {
                            const auto* row = in->data.data() + 640*(12*y+6);
                            for (unsigned i=0; i<40; ++i)
                                std::memcpy(msg->data.data()+320*y+8*i, row+16*i, 8);
                        }
                    } else {
                        msg->data.assign(in->data.data(),in->data.data()+in->data.size());
                    }
                    writer->publish(std::move(msg));
                }
                monitor->record(now, gate.last, start);
            }));
    }
#endif
    template<class T, Sensor kind> void zenoh_to_native(const std::string& topic, const rclcpp::QoS& qos) {
        claim(topic);
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = local->create_publisher<T>(topic, qos);
        subscriptions.push_back(peer->create_subscription<T>(topic, qos,
            [writer, monitor, gate = Ingress{}](typename T::ConstSharedPtr msg) mutable {
                const auto start = Monotonic::now();
                const auto now = wall_ns();
                if (!gate.accept<kind>(*msg, now)) return monitor->drop();
                writer->publish(*msg);  // LWRCL forwards this received sample without a copy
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
        const auto directory = relay_middleware::ipc_directory();
        auto lock = lock_relay(directory, ns);
        rclcpp::init(argc, argv);
        // The robot's Native IPC graph: a context of its own, enclave "/" (the configured graph).
        auto ipc = std::make_shared<rclcpp::Context>();
        const char* ipc_args[] = {"onboard_relay", "--ros-args", "--enclave", "/"};
        ipc->init(4, ipc_args);
        Relay relay{std::make_shared<rclcpp::Node>("onboard_relay_ipc", rclcpp::NodeOptions().context(ipc))};
        relay.directory = directory;
        routes(relay, ns);
        auto watchdog = relay.peer->create_wall_timer(std::chrono::seconds(5), [&] { relay.report(); });
        rclcpp::executors::SingleThreadedExecutor executor;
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
        ipc->shutdown("relay done");
    } catch (const std::exception& error) {
        std::cerr << "onboard_relay: " << error.what() << '\n';
        return 1;
    }
}
