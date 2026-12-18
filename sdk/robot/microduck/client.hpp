#pragma once
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <nlohmann/json.hpp>

namespace microduck {
using Json = nlohmann::json;

class Client {
    int fd;
    bool jsonl;
    std::string buffer;
public:
    Client() {
        sockaddr_un addr{};
        addr.sun_family = AF_UNIX;
        const char* backend = std::getenv("MICRODUCK_BACKEND");
        jsonl = backend && std::string(backend) == "jsonl";
        if (backend && !jsonl && std::string(backend) != "robotd")
            throw std::invalid_argument("Unknown Microduck backend");
        const char* path = std::getenv("MICRODUCK_SOCKET");
        if (!path && jsonl) path = "/run/microduck.sock";
        if (!path) path = std::getenv("ROBOTD_SOCKET");
        if (!path) path = "/run/robotd.sock";
        if (std::strlen(path) >= sizeof addr.sun_path) throw std::length_error("Microduck socket path");
        std::strcpy(addr.sun_path, path);
        fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        timeval timeout{5, 0};
        if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout) ||
            connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof addr)) {
            std::string error = std::strerror(errno);
            if (fd >= 0) close(fd);
            throw std::runtime_error(std::string(path) + ": " + error);
        }
    }
    ~Client() { close(fd); }
    Client(const Client&) = delete;
    Client& operator=(const Client&) = delete;

    void send_request(const std::string& method, const Json& params, int id = 1) {
        Json packet{{"method",method},{"params",params}};
        if (!jsonl) {
            packet["jsonrpc"] = "2.0";
            packet["id"] = id;
        }
        auto line = packet.dump() + "\n";
        for (size_t i = 0; i < line.size();) {
            auto n = send(fd, line.data()+i, line.size()-i, MSG_NOSIGNAL);
            if (n <= 0) throw std::runtime_error("Microduck write failed");
            i += n;
        }
    }
    Json receive() {
        size_t end;
        while ((end = buffer.find('\n')) == std::string::npos) {
            char block[4096];
            auto n = read(fd, block, sizeof block);
            if (n <= 0) throw std::runtime_error("Microduck disconnected or timed out");
            buffer.append(block, n);
            if (buffer.size() > 1048576) throw std::length_error("Microduck frame");
        }
        auto msg = Json::parse(buffer.substr(0, end));
        buffer.erase(0, end + 1);
        if (msg.contains("error")) throw std::runtime_error(msg.at("error").dump());
        return msg;
    }
    void subscribe(int hz = 50) { send_request(jsonl ? "subscribe" : "robot.subscribe", {{"hz",hz}}); }
    bool uses_robotd() const noexcept { return !jsonl; }
    void move(double vx, double vy, double vyaw) {
        send_request(jsonl ? "move" : "robot.move", {{"vx",vx},{"vy",vy},{"vyaw",vyaw}}, 2);
    }
    Json state() {
        for (;;) {
            auto msg = receive();
            if (jsonl && msg.contains("joints")) return msg;
            if (msg.value("method","") == "robot.state") return msg.at("params");
        }
    }
};
}
