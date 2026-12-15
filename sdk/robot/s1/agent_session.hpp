#pragma once
#include <s1/subscription.hpp>
#include <s1/speaker.hpp>
#include <s1/launcher.hpp>
#include <s1/wifi/internal_ipc.hpp>
#include <s1/input_state.hpp>
#include <s1/raw.hpp>
#include <s1/bench_drive.hpp>
#include <s1/turret.hpp>
#include <s1/indicators.hpp>
#include <s1/mecanum.hpp>
#include <s1/ros2_command.hpp>
#include <s1/services.hpp>
#include <s1/system.hpp>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <csignal>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Deadline = Clock::time_point;
constexpr int port = 38651;

bool ready(int fd, short event, Deadline until) {
    pollfd p{fd, event, 0};
    while (Clock::now() < until) {
        auto ms = std::chrono::ceil<std::chrono::milliseconds>(until - Clock::now()).count();
        if (ms <= 0) break;
        const int n = poll(&p, 1, static_cast<int>(ms));
        if (n < 0 && errno == EINTR) continue;
        return n > 0 && (p.revents & event) && Clock::now() < until;
    }
    return false;
}

// A partial request never extends the deadline.
bool line(int fd, std::string& text, Deadline until) {
    text.clear();
    while ((text.size()<=160 || (text.size()<=1950 && text.rfind("SPK_DATA ",0)==0)) && ready(fd, POLLIN, until)) {
        char c;
        auto n = recv(fd, &c, 1, MSG_DONTWAIT);
        if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (n != 1) return false;
        if (c == '\n') return true;
        text += c;
    }
    return false;
}

bool reply(int fd, const std::string& text, Deadline until) {
    size_t offset = 0;
    while (offset < text.size()) {
        if (!ready(fd, POLLOUT, until)) return false;
        auto n = send(fd, text.data() + offset, text.size() - offset, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (n <= 0) return false;
        offset += static_cast<size_t>(n);
    }
    return true;
}

void serve(int fd, Deadline stop, bool allow, bool launch,
           std::string (*hardware)(s1::Query)=nullptr,
           std::string endpoint={}, unsigned domain=0) {
    std::uint64_t seq = 0;
    s1::WheelPreview wheels;
    s1::SensorSubscription sensors;
    s1::Speaker speaker(sensors);
    s1::BenchDrive bench(sensors,allow);
    s1::GimbalControl gimbal(sensors);
    s1::Blaster blaster(sensors);
    auto query=[&](s1::Query op)->std::string {
        if(hardware) return hardware(op);
        switch(op) {
        case s1::Query::Raw: return s1::raw_json();
        case s1::Query::Inputs: return s1::input_state_json();
        default: return {};
        }
    };
    s1::Launcher user;
    std::string request;
    auto idle = [stop] { return std::min(stop, Clock::now() + 15s); };
    if (!reply(fd, "READY\n", idle())) return;
    while (line(fd, request, idle())) {
        if (request == "QUIT") {
            reply(fd, "BYE\n", idle());
            return;
        }
        if (launch && request=="USER START") {
            if (!reply(fd,user.start(endpoint,domain) ? "OK\n" : "ERROR\n",idle())) return;
        } else if (launch && request=="USER TICK") {
            if (!reply(fd,user.tick()+"\n",idle())) return;
        } else if (request.rfind("ROS2 ",0)==0) {
            if (!reply(fd, s1::ros2_command(request,wheels,bench,sensors)+"\n",idle())) return;
        } else if (request.rfind("OUTPUT ",0)==0) {
            if (!reply(fd,bench.apply(request.substr(7))+"\n",idle())) return;
        } else if (request.rfind("GIMBAL ",0)==0) {
            if (!reply(fd,gimbal.apply(request.substr(7))+"\n",idle())) return;
        } else if (request.rfind("BLASTER ",0)==0) {
            if (!reply(fd,blaster.apply(request.substr(8))+"\n",idle())) return;
        } else if (request.rfind("SPK_",0)==0 || request.rfind("VOLUME ",0)==0) {
            int status=speaker.command(request);
            if (!reply(fd,status?"ERR "+std::to_string(status)+"\n":"OK\n",idle())) return;
        } else if (request.rfind("LED ",0)==0 || request.rfind("TONE ",0)==0) {
            std::istringstream in(request);
            std::string op,zone,effect,note,extra;
            int r,g,b,mask,flash_hz=2,status=-4;
            in>>op;
            try {
                if(op=="LED" && (in>>zone>>r>>g>>b>>effect>>mask)) {
                    in>>std::ws;
                    if(in.eof() || ((in>>flash_hz) && !(in>>extra)))
                        status=sensors.display(s1::led_payload(zone,r,g,b,effect,mask,flash_hz));
                }
                if(op=="TONE" && (in>>note) && !(in>>extra))
                    status=sensors.chime(s1::tone_payload(note));
            } catch(const std::invalid_argument&) {}
            if(!reply(fd,std::to_string(status)+"\n",idle())) return;
        } else if (request == "PHOTO") {
            s1::SensorSubscription photo;
            if (!reply(fd,photo.stock_snapshot()+"\n",idle())) return;
        } else if (request == "STREAM") {
            sensors.start([](const std::string& batch) {
                std::printf("MOTION %s\n", batch.c_str());
                std::fflush(stdout);
            });
            if (!reply(fd, sensors.subscription_result()+"\n", idle())) return;
        } else if (request == "SENSORS") {
            sensors.start();
            if (!reply(fd, sensors.subscription_result()+"\n", idle())) return;
        } else if (request == "MOTION") {
            if (!reply(fd, sensors.drain() + "\n", idle())) return;
        } else if (request == "RESET") {
            seq = 0;
            wheels.stop();
            if (!reply(fd, "OK\n", idle())) return;
        } else if (request == "READ") {
            const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
                Clock::now().time_since_epoch()).count();
            const auto text = "{\"seq\":" + std::to_string(seq++) +
                ",\"mono_ns\":" + std::to_string(ns) +
                ",\"system\":" + s1::system_json() +
                ",\"services\":" + s1::services_json() +
                ",\"raw\":" + query(s1::Query::Raw) +
                ",\"inputs\":" + query(s1::Query::Inputs) +
                ",\"vbus\":" + sensors.json() +
                ",\"wheels\":" + wheels.json() + "}\n";
            if (!reply(fd, text, idle())) return;
        } else if (request == "STOP" || request.rfind("DRIVE", 0) == 0 ||
                   request.rfind("WHEELS", 0) == 0) {
            if (!reply(fd, wheels.command(request) + "\n", idle())) return;
        } else {
            return;
        }
    }
}
} // namespace

