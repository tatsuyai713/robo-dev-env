#pragma once
#include "stop_latch.hpp"
#include <mbedtls/ssl.h>
#include <mbedtls/net_sockets.h>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>
#include <string>
#include <poll.h>
#include <cerrno>
#include <sys/time.h>

namespace s1::wifi {
struct Channel {
    mbedtls_ssl_context ssl;
    mbedtls_net_context peer;
    Channel() { mbedtls_ssl_init(&ssl); mbedtls_net_init(&peer); }
    ~Channel() { mbedtls_ssl_free(&ssl); mbedtls_net_free(&peer); }
    bool send(const std::string& text) {
        for(size_t i=0;i<text.size();) {
            int n=mbedtls_ssl_write(&ssl,(const unsigned char*)text.data()+i,text.size()-i);
            if(n<=0) return false;
            i+=n;
        }
        return true;
    }
    bool read(void* data, size_t size) {
        auto p=static_cast<unsigned char*>(data);
        while(size) {
            int n=mbedtls_ssl_read(&ssl,p,size);
            if(n<=0) return false;
            p+=n; size-=n;
        }
        return true;
    }
    bool command(std::string& value) {
        value.clear();
        char c;
        while((value.size()<=160 || (value.size()<=256 && value.rfind("CALIB ",0)==0) || (value.size()<=1950 && value.rfind("SPK_DATA ",0)==0)) && read(&c,1)) {
            if(c=='\n') return true;
            if(c<' ' || c>'~') return false;
            value+=c;
        }
        return false;
    }
};

struct Server {
    mbedtls_entropy_context entropy;
    mbedtls_ctr_drbg_context rng;
    mbedtls_ssl_config cfg;
    bool init(const unsigned char* key, unsigned timeout) {
        mbedtls_entropy_init(&entropy); mbedtls_ctr_drbg_init(&rng); mbedtls_ssl_config_init(&cfg);
        if(mbedtls_ctr_drbg_seed(&rng,mbedtls_entropy_func,&entropy,nullptr,0) ||
           mbedtls_ssl_config_defaults(&cfg,MBEDTLS_SSL_IS_SERVER,MBEDTLS_SSL_TRANSPORT_STREAM,MBEDTLS_SSL_PRESET_DEFAULT) ||
           mbedtls_ssl_conf_psk(&cfg,key,32,(const unsigned char*)"s1",2)) return false;
        mbedtls_ssl_conf_rng(&cfg,mbedtls_ctr_drbg_random,&rng);
        mbedtls_ssl_conf_max_tls_version(&cfg,MBEDTLS_SSL_VERSION_TLS1_2);
        static const int suites[]={MBEDTLS_TLS_PSK_WITH_AES_128_GCM_SHA256,0};
        mbedtls_ssl_conf_ciphersuites(&cfg,suites);
        mbedtls_ssl_conf_read_timeout(&cfg,timeout);
        return true;
    }
};

// A separate accept loop and DRBG keep stop independent of APP1 and BENCH_KEEP.
static void safety_loop(int listener, Server& server, const std::atomic<bool>& done) {
    auto& latch = s1::onboard::stop_latch;
    while (!done.load()) {
        pollfd event{listener, POLLIN, 0};
        int n = poll(&event, 1, 100);
        if (n == 0 || (n < 0 && errno == EINTR)) continue;
        if (n < 0 || !(event.revents & POLLIN)) { latch.trip(); return; }
        Channel c;
        c.peer.fd = accept(listener, nullptr, nullptr);
        if (c.peer.fd < 0) { if (errno == EINTR) continue; latch.trip(); return; }
        timeval timeout{1,0};
        setsockopt(c.peer.fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout));
        if (mbedtls_ssl_setup(&c.ssl,&server.cfg)) continue;
        mbedtls_ssl_set_bio(&c.ssl,&c.peer,mbedtls_net_send,mbedtls_net_recv,mbedtls_net_recv_timeout);
        if (mbedtls_ssl_handshake(&c.ssl)) continue;
        std::string cmd;
        if (!c.command(cmd)) continue;
        if (cmd == "ESTOP") latch.trip();
        else if (cmd == "RESET_STOP") {
            if (!latch.reset()) { c.send("BUSY\n"); continue; }
        } else if (cmd != "STOP_STATUS") { c.send("REJECTED\n"); continue; }
        c.send(latch.latched() ? "LATCHED\n" : "CLEAR\n");
        mbedtls_ssl_close_notify(&c.ssl);
    }
}
}
