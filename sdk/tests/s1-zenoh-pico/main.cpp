// Compile/link with ./sdk/s1 app-build sdk/tests/s1-zenoh-pico zenoh_link.
// Never open a connection unless invoked manually with a TCP endpoint.
#include <zenoh-pico.h>

static_assert(Z_FEATURE_MULTI_THREAD && Z_FEATURE_LINK_TCP && Z_FEATURE_UNICAST_TRANSPORT);
static_assert(Z_FEATURE_PUBLICATION && Z_FEATURE_SUBSCRIPTION);
static_assert(!Z_FEATURE_SCOUTING && !Z_FEATURE_LINK_UDP_MULTICAST);

static void receive(z_loaned_sample_t*, void*) {}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    z_owned_config_t config;
    z_config_default(&config);
    zp_config_insert(z_loan_mut(config), Z_CONFIG_MODE_KEY, "client");
    zp_config_insert(z_loan_mut(config), Z_CONFIG_CONNECT_KEY, argv[1]);
    z_owned_session_t session;
    if (z_open(&session, z_move(config), nullptr) < 0) return 1;
    z_view_keyexpr_t key;
    z_view_keyexpr_from_str(&key, "s1/test/link");
    z_owned_closure_sample_t callback;
    z_closure_sample(&callback, receive, nullptr, nullptr);
    z_owned_subscriber_t sub;
    z_owned_publisher_t pub;
    int rc = z_declare_subscriber(z_loan(session), &sub, z_loan(key), z_move(callback), nullptr);
    if (rc == 0) {
        rc = z_declare_publisher(z_loan(session), &pub, z_loan(key), nullptr);
        if (rc == 0) z_drop(z_move(pub));
        z_drop(z_move(sub));
    }
    z_drop(z_move(session));
    return rc != 0;
}
