#pragma once
#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>
#include <array>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <locale>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>

namespace s1 {
using Vector = std::array<float,3>;
struct Sample {
    std::optional<Vector> gyro, accel;
    double value = 0;
};

inline std::string encode(const Sample& sample, uint64_t sequence) {
    using namespace std::chrono;
    std::ostringstream out;
    out.imbue(std::locale::classic());
    if (!std::isfinite(sample.value)) throw std::invalid_argument("invalid value");
    out << std::setprecision(9) << "{\"schema\":1,\"seq\":" << sequence
        << ",\"mono_ns\":" << duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count()
        << ",\"value\":" << sample.value;
    auto field = [&](const char* key, const std::optional<Vector>& data) {
        if (!data) return;
        const auto& v = *data;
        for (float x : v) if (!std::isfinite(x)) throw std::invalid_argument("invalid sensor");
        out << ",\"" << key << "\":[" << v[0] << ',' << v[1] << ',' << v[2] << ']';
    };
    field("gyro", sample.gyro);
    field("accel", sample.accel);
    return out.str() + "}";
}

class Sender {
    int fd;
    sockaddr_in addr{};
public:
    explicit Sender(const char* host) {
        addr.sin_family=AF_INET;
        addr.sin_port=htons(17651);
        if (inet_pton(AF_INET,host,&addr.sin_addr)!=1) throw std::invalid_argument("Expected PC IPv4");
        fd=socket(AF_INET,SOCK_DGRAM,0);
        if (fd<0) throw std::runtime_error("UDP socket unavailable");
    }
    Sender(const Sender&)=delete;
    Sender& operator=(const Sender&)=delete;
    ~Sender(){ close(fd); }
    void send(const std::string& msg) {
        if (sendto(fd,msg.data(),msg.size(),0,reinterpret_cast<const sockaddr*>(&addr),sizeof(addr))<0)
            throw std::runtime_error("Wi-Fi telemetry send failed");
    }
};
}
