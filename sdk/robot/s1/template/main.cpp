// Zenoh-Pico client for the ROS 2 Jazzy rmw_zenoh_cpp wire format.
// Both topics are std_msgs/msg/String using little-endian XCDR1.
#include <zenoh-pico.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <unistd.h>

namespace {
constexpr char type[] = "/std_msgs::msg::dds_::String_/"
    "RIHS01_df668c740482bbd48fb39d76a70dfd4bd59db1288021743503259e948f6b1a18";
constexpr char qos[] = "/::,10:,:,:,,";  // reliable, volatile, keep last 10
constexpr char greeting[] = "Hello from RoboMaster S1!";

void check(z_result_t rc, const char* operation) {
    if (rc < 0) throw std::runtime_error(operation);
}

// Drop handles in reverse declaration order, including on a timeout.
template<class T> struct Owned {
    T value{};
    Owned() = default;
    Owned(const Owned&) = delete;
    Owned& operator=(const Owned&) = delete;
    ~Owned() { z_drop(z_move(value)); }
};

void receive(z_loaned_sample_t* sample, void* context) {
    z_owned_slice_t slice;
    if (z_bytes_to_slice(z_sample_payload(sample), &slice) < 0) return;
    const auto* data = z_slice_data(z_loan(slice));
    const auto size = z_slice_len(z_loan(slice));
    if (size >= 9 && data[0] == 0 && data[1] == 1) {
        uint32_t length = 0;
        for (unsigned i = 0; i < 4; ++i) length |= uint32_t(data[4+i]) << (8*i);
        // Length includes the terminating NUL. Some serializers pad up to 4 bytes.
        if (length && length <= size-8 && size-8-length <= 3 &&
            data[7+length] == 0 && !std::memchr(data+8, 0, length-1)) {
            auto& count = *static_cast<std::atomic<unsigned>*>(context);
            if (count.load() < 3) ++count;
        }
    }
    z_drop(z_move(slice));
}

void announce(const z_loaned_session_t* session, z_owned_liveliness_token_t* token,
              const std::string& path) {
    z_view_keyexpr_t key;
    check(z_view_keyexpr_from_str(&key, path.c_str()), "graph key");
    check(z_liveliness_declare_token(session, token, z_loan(key), nullptr), "graph declaration");
}

void publish(const z_loaned_publisher_t* pub, const z_id_t& zid, uint64_t seq) {
    static_assert(sizeof(greeting) < 256);
    uint8_t cdr[8 + sizeof(greeting)] = {0,1,0,0,sizeof(greeting),0,0,0};
    std::memcpy(cdr+8, greeting, sizeof(greeting));

    // rmw_zenoh attachment: sequence, source timestamp (ns), length-prefixed GID.
    using namespace std::chrono;
    uint64_t ns = duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count();
    uint8_t meta[33]{};
    for (unsigned i = 0; i < 8; ++i) {
        meta[i] = uint8_t(seq >> (8*i));
        meta[i+8] = uint8_t(ns >> (8*i));
    }
    meta[16] = 16;
    std::memcpy(meta+17, zid.id, 16);  // one publisher per session
    Owned<z_owned_bytes_t> payload, attachment;
    check(z_bytes_copy_from_buf(&payload.value, cdr, sizeof(cdr)), "CDR payload");
    check(z_bytes_copy_from_buf(&attachment.value, meta, sizeof(meta)), "attachment");
    z_publisher_put_options_t options;
    z_publisher_put_options_default(&options);
    options.attachment = z_move(attachment.value);
    check(z_publisher_put(pub, z_move(payload.value), &options), "publish /user/hello");
}
}  // namespace

int main() try {
    std::cout << "App UID " << geteuid() << std::endl;
    const char* endpoint = std::getenv("ZENOH_CONNECT");
    const char* domain_env = std::getenv("ROS_DOMAIN_ID");
    const std::string domain = domain_env ? domain_env : "0";
    if (!endpoint || !*endpoint || domain.empty() || domain.size() > 3 ||
        domain.find_first_not_of("0123456789") != std::string::npos)
        throw std::runtime_error("Set ZENOH_CONNECT and a numeric ROS_DOMAIN_ID");

    std::atomic<unsigned> received{0};
    Owned<z_owned_config_t> config;
    check(z_config_default(&config.value), "default config");
    check(zp_config_insert(z_loan_mut(config.value), Z_CONFIG_MODE_KEY, "client"), "client mode");
    check(zp_config_insert(z_loan_mut(config.value), Z_CONFIG_CONNECT_KEY, endpoint), "endpoint");
    Owned<z_owned_session_t> session;
    check(z_open(&session.value, z_move(config.value), nullptr), "open Zenoh session");
    const auto* s = z_loan(session.value);
    const auto zid = z_info_zid(s);
    Owned<z_owned_string_t> id;
    check(z_id_to_string(&zid, &id.value), "session ID");
    const auto graph = "@ros2_lv/" + domain + "/" +
        std::string(z_string_data(z_loan(id.value)), z_string_len(z_loan(id.value))) + "/0/";

    const auto input = domain + "/sdk/raw" + type;
    const auto output = domain + "/user/hello" + type;
    z_view_keyexpr_t in, out;
    check(z_view_keyexpr_from_str(&in, input.c_str()), "input key");
    check(z_view_keyexpr_from_str(&out, output.c_str()), "output key");
    Owned<z_owned_publisher_t> pub;
    check(z_declare_publisher(s, &pub.value, z_loan(out), nullptr), "publisher");
    Owned<z_owned_subscriber_t> sub;
    z_owned_closure_sample_t callback;
    check(z_closure_sample(&callback, receive, nullptr, &received), "callback");
    check(z_declare_subscriber(s, &sub.value, z_loan(in), z_move(callback), nullptr), "subscriber");

    Owned<z_owned_liveliness_token_t> node, writer, reader;
    announce(s, &node.value, graph + "0/NN/%/%/s1_app");
    announce(s, &writer.value, graph + "10/MP/%/%/s1_app/%user%hello" + type + qos);
    announce(s, &reader.value, graph + "11/MS/%/%/s1_app/%sdk%raw" + type + qos);

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(15);
    while (received.load() < 3 && std::chrono::steady_clock::now() < deadline) z_sleep_ms(20);
    std::cout << "/sdk/raw received=" << received.load() << std::endl;
    if (received.load() < 3) throw std::runtime_error("timeout waiting for /sdk/raw");
    for (unsigned seq = 1; seq <= 3; ++seq) {
        publish(z_loan(pub.value), zid, seq);
        z_sleep_ms(100);
    }
    std::cout << "/user/hello published=3 " << greeting << std::endl;
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
    return 1;
}
