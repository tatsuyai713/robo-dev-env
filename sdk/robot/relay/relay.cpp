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
#ifdef ROBOT_FOLLOW
    template<class T> void follow(const std::string& ns) {
        const auto once=std::getenv("S1_ONESHOT");
        if (!once || std::strcmp(once,"1")) throw std::runtime_error("follow requires a temporary session");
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
            [wheels,head,last=int64_t{0},stops=0](std::shared_ptr<const T> in,const lwrcl::MessageInfo&) mutable {
                const auto& s=in->header.stamp;
                const int64_t stamp=int64_t(s.sec)*1000000000LL+s.nanosec;
                const auto age=wall_ns()-stamp;
                const auto& v=in->twist;
                Drive d{}; Head h{};
                if (stamp>last && s.nanosec<1000000000 && age>=0 && age<=80000000 &&
                    finite_vector(v.linear) && !v.linear.z && finite_vector(v.angular)) {
                    last=stamp;
                    constexpr double omega=1.5707963267948966;
                    const double scale=std::max(1.,std::hypot(v.linear.x,v.linear.y)/1.5);
                    d.linear.x=v.linear.x/scale;
                    d.linear.y=v.linear.y/scale;
                    // Local follow_rates packs chassis yaw in angular.x and head yaw in z.
                    d.angular.z=std::clamp(v.angular.x,-omega,omega);
                    h.yaw_speed=std::clamp(v.angular.z,-omega,omega);
                    h.pitch_speed=std::clamp(v.angular.y,-omega,omega);
                }
                wheels->publish(d);
                if(h.yaw_speed || h.pitch_speed) stops=0;
                if(stops<3) head->publish(h);
                if(!h.yaw_speed && !h.pitch_speed && stops<3) ++stops;
            }));
    }
#endif
#ifdef ROBOT_RAW_IMAGE
    template<class T, bool color = false> void raw_image(const std::string& topic, const rclcpp::QoS& qos) {
        auto monitor = monitors.emplace_back(std::make_shared<Monitor>(topic));
        auto writer = local->create_publisher<T>(topic, qos);
        static_assert(!color || lwrcl::native::mapped_idl<T>, "FixedImage requires mapped IDL");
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
                if (info.delivery_path != lwrcl::DeliveryPath::SharedMemory || in->data.size() != (color?460800u:230400u) ||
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
                    auto msg = std::make_shared<T>();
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
                    writer->publish(std::shared_ptr<const T>(std::move(msg)));
                }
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
