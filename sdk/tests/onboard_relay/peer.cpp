#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/string.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <atomic>
#include <thread>
#include <iostream>
#include <limits>
#include <cassert>
#include "guard.hpp"
#ifdef SIGNED_TEST
#include "telemetry_auth.hpp"
#include <std_msgs/msg/byte_multi_array.hpp>
#include "onboard/telemetry_cdr.hpp"
#endif

// PEER_NATIVE_SIDE (run.sh): this build is the Native IPC app; otherwise the Zenoh robot side.
int main(int argc, char** argv) {
    rclcpp::init(argc, argv);
    using Msg = std_msgs::msg::String;
    using Imu = sensor_msgs::msg::Imu;
    std::atomic<int> received{0}, unexpected{0};
#ifdef PEER_NATIVE_SIDE
    const std::string here = "first", there = "second";
    auto node = std::make_shared<rclcpp::Node>(here, "/sim");
    auto pub = node->create_publisher<Msg>("peer/first", 1);
    auto sub = node->create_subscription<Imu>("imu", 1, [&](Imu::SharedPtr msg) {
        if (msg->header.frame_id == "valid") ++received;
        else ++unexpected;
    });
#else
    const std::string here = "second", there = "first";
    auto node = std::make_shared<rclcpp::Node>(here, "/sim");
#ifdef SIGNED_TEST
    s1::TelemetryAuth auth;
    std_msgs::msg::ByteMultiArray packet;
    auto pub = node->create_publisher<std_msgs::msg::ByteMultiArray>("sdk/auth/imu", rclcpp::QoS(1).best_effort());
#else
    auto pub = node->create_publisher<Imu>("imu", rclcpp::QoS(1).best_effort());
#endif
    auto sub = node->create_subscription<Msg>("peer/first", 1,
        [&](Msg::SharedPtr msg) { if (msg->data == there) ++received; });
    Imu imu{};
    imu.orientation.w = 1.;
    Ingress gate;
    imu.header.stamp.sec = 1;
    assert(gate.accept<Sensor::imu>(imu, 1200000000));
    assert(!gate.accept<Sensor::imu>(imu, 1200000001));
    assert(!gate.accept<Sensor::imu>(imu, 1100000000));
    imu.header.stamp.sec = 2;
    assert(!gate.accept<Sensor::imu>(imu, 2200000001));
    assert(!gate.accept<Sensor::imu>(imu, 1999999999));
    imu.header.stamp.nanosec = 1000000000;
    assert(!gate.accept<Sensor::imu>(imu, 3000000000));
#endif
    auto blocked = node->create_publisher<Msg>("peer/ignored", 1);
    auto guard = node->create_subscription<Msg>("peer/ignored", 1,
        [&](Msg::SharedPtr msg) { if (msg->data == there) ++unexpected; });
    Msg message;
    message.data = here;
    for (int i = 0; i < 100; ++i) {
#ifdef PEER_NATIVE_SIDE
        pub->publish(message);
#else
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        imu.header.stamp.sec = ns / 1000000000;
        imu.header.stamp.nanosec = ns % 1000000000;
        imu.header.frame_id = "invalid";
        imu.angular_velocity.x = 0.;
        imu.orientation.w = 1.;
        switch (i % 5) {
            case 0: imu.header.frame_id = "valid"; break;
            case 1: imu.header.stamp.sec -= 1; break;
            case 2: imu.header.stamp.sec += 1; break;
            case 3: imu.orientation.w = 0.; break;
            case 4: imu.angular_velocity.x = std::numeric_limits<double>::infinity(); break;
        }
#ifdef SIGNED_TEST
        if(i%5==4) imu.angular_velocity.x=0.;
        rclcpp::SerializedMessage cdr;
        rclcpp::Serialization<Imu>().serialize_message(&imu,&cdr);
        const auto* bytes=reinterpret_cast<const uint8_t*>(cdr.get_rcl_serialized_message().buffer);
        auth.sign(1,std::vector<uint8_t>(bytes,bytes+cdr.size()),packet.data);
        if(i%5==4) packet.data.back()^=1;
        pub->publish(packet);
#else
        pub->publish(imu);
#endif
#endif
        blocked->publish(message);
        rclcpp::spin_some(node);
        std::this_thread::sleep_for(std::chrono::milliseconds(40));
    }
    std::cout << here << " received=" << received << " unexpected=" << unexpected << std::endl;
    rclcpp::shutdown();
    return received >= 3 && !unexpected ? 0 : 1;
}
