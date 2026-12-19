#pragma once
#include <mbedtls/md.h>
#include <mbedtls/constant_time.h>
#include <mbedtls/platform_util.h>
#include <array>
#include <fstream>
#include <stdexcept>
#include <vector>

// Each setup installs a separate, device-local telemetry key. The launcher PSK
// is never exposed to the sensor process or a user application.
namespace s1 {
class TelemetryAuth {
    using Digest = std::array<unsigned char,32>;
    Digest key{};
    Digest mac(const unsigned char* data, size_t count) const {
        Digest tag{};
        auto info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
        if (!info || mbedtls_md_hmac(info,key.data(),key.size(),data,count,tag.data()))
            throw std::runtime_error("Telemetry HMAC failed");
        return tag;
    }
public:
    explicit TelemetryAuth(const char* path="/data/s1-launcher/telemetry.key") {
        std::ifstream file(path,std::ios::binary);
        if (!file.read(reinterpret_cast<char*>(key.data()),key.size()) || file.peek()!=EOF)
            throw std::runtime_error("Missing or invalid S1 telemetry key");
    }
    TelemetryAuth(const TelemetryAuth&)=delete;
    ~TelemetryAuth() { mbedtls_platform_zeroize(key.data(),key.size()); }
    // Version and signal ID precede the timestamped CDR message. Authenticate
    // before decoding, then apply the usual freshness and replay checks.
    void sign(unsigned char signal,const std::vector<uint8_t>& cdr,std::vector<uint8_t>& out) const {
        sign(signal,cdr.data(),cdr.size(),out);
    }
    void sign(unsigned char signal,const uint8_t* cdr,size_t size,std::vector<uint8_t>& out) const {
        out.clear();
        out.reserve(size+36);
        out.insert(out.end(),{1, signal, 0, 0});
        out.insert(out.end(),cdr,cdr+size);
        auto digest=mac(out.data(),out.size());
        out.insert(out.end(),digest.begin(),digest.end());
    }
    bool verify(unsigned char signal,const std::vector<uint8_t>& data) const {
        if(data.size()<40 || data.size()>4096 || data[0]!=1 || data[1]!=signal || data[2] || data[3]) return false;
        auto size=data.size()-32;
        auto digest=mac(data.data(),size);
        return mbedtls_ct_memcmp(digest.data(),data.data()+size,digest.size())==0;
    }
};
}
