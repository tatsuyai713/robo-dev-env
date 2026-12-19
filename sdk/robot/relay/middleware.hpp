#pragma once
// The two facts the relay needs about the middleware itself, which rclcpp has no API for. Everything
// else in relay.cpp is plain rclcpp (the Native IPC graph is a second rclcpp::Context, see there).
//  - The Native IPC directory of this process's domain: the relay keeps its lock files there (one
//    relay per domain and robot, and the topic claims of an IPC group). It is read from the same
//    middleware configuration LWRCL reads: LWRCL_NATIVE_CONFIG, else LWRCL_IPC_DIR, else
//    /tmp/lwrcl-<uid>, each with "-<ROS_DOMAIN_ID>".
//  - Whether a Zenoh sample arrived through shared memory, i.e. was written on this robot (the raw
//    camera ingress accepts only such frames).
#include <rclcpp/rclcpp.hpp>
#include <yaml-cpp/yaml.h>
#include <cstdlib>
#include <stdexcept>
#include <string>
#include <unistd.h>

namespace relay_middleware {
inline std::string ipc_directory() {
    const char* value = std::getenv("ROS_DOMAIN_ID");
    const std::string id = value ? value : "0";
    size_t end = 0;
    const int domain = std::stoi(id, &end);
    if (domain < 0 || end != id.size()) throw std::invalid_argument("Invalid ROS_DOMAIN_ID");
    const auto suffix = "-" + std::to_string(domain);
    if (const char* file = std::getenv("LWRCL_NATIVE_CONFIG"))
        return YAML::LoadFile(file)["lwrcl"]["ipc_directory"].as<std::string>() + suffix;
    const char* dir = std::getenv("LWRCL_IPC_DIR");
#ifdef __ANDROID__
    if (!dir) throw std::invalid_argument("Set LWRCL_IPC_DIR on Android");
#endif
    return (dir ? std::string(dir) : "/tmp/lwrcl-" + std::to_string(geteuid())) + suffix;
}

inline bool from_shared_memory(const rclcpp::MessageInfo& info) {
    return info.delivery_path == lwrcl::DeliveryPath::SharedMemory;
}
}
