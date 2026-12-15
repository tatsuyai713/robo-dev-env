#pragma once
#include "blaster.hpp"
#include "gimbal.hpp"
#include "subscription.hpp"

#include <chrono>
#include <condition_variable>
#include <locale>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>

namespace s1 {
namespace turret_detail {
inline std::string result(const char* backend, int status, const char* error,
                          const std::string& extra = {}) {
    return std::string("{\"backend\":\"") + backend + "\",\"applied\":" +
           (status == 0 ? "true" : "false") + ",\"status\":" + std::to_string(status) +
           ",\"error\":" + (status == 0 ? std::string("null") : std::string("\"") + error + "\"") +
           extra + "}";
}
} // namespace turret_detail

// Gimbal speed control for one agent session.
//   ENABLE            switch the robot to free mode (chassis never follows)
//   SPEED yaw pitch   deg/s, |v| <= 180, valid for 300 ms unless repeated
//   STOP              zero speed
// The watchdog sends zero speed when SPEED is not repeated in time, repeats a
// stop that could not be sent, and the destructor stops the gimbal when the
// session ends.
template<class Bus> class BasicGimbalControl {
    using Clock = std::chrono::steady_clock;
    Bus& bus;
    std::mutex mu;
    std::condition_variable cv;
    bool enabled = false, moving = false, unstopped = false, quit = false;
    Clock::time_point deadline{};
    std::thread watchdog;

    int halt() {
        moving = false;
        int status = -1;
        for (int i = 0; i < 3 && status != 0; ++i) status = bus.gimbal_speed(gimbal_speed_payload(0, 0));
        unstopped = status != 0;
        return status;
    }
    void watch() {
        std::unique_lock<std::mutex> lock(mu);
        while (!quit) {
            if (moving && Clock::now() >= deadline) halt();
            // A stop that could not be sent is repeated every period.
            else if (!moving && unstopped && bus.gimbal_speed(gimbal_speed_payload(0, 0)) == 0) unstopped = false;
            cv.wait_for(lock, std::chrono::milliseconds(10));
        }
    }

public:
    static constexpr std::chrono::milliseconds timeout{300};

    explicit BasicGimbalControl(Bus& b) : bus(b) { watchdog = std::thread([this] { watch(); }); }
    BasicGimbalControl(const BasicGimbalControl&) = delete;
    BasicGimbalControl& operator=(const BasicGimbalControl&) = delete;
    ~BasicGimbalControl() {
        {
            std::lock_guard<std::mutex> lock(mu);
            quit = true;
            if (moving || unstopped) halt();
            if (unstopped) std::fprintf(stderr, "gimbal stop not confirmed\n");
        }
        cv.notify_one();
        watchdog.join();
    }

    std::string apply(const std::string& line) {
        std::lock_guard<std::mutex> lock(mu);
        std::istringstream input(line);
        input.imbue(std::locale::classic());
        std::string op, extra;
        input >> op;
        int status = -4;
        const char* error = "invalid gimbal command";
        if (op == "ENABLE" && !(input >> extra)) {
            status = bus.robot_mode(RobotMode::Free);
            enabled = status == 0;
            error = "free mode not acknowledged";
        } else if (op == "STOP" && !(input >> extra)) {
            status = halt();
            error = "gimbal stop not sent";
        } else if (op == "SPEED") {
            double yaw = 0, pitch = 0;
            if (!enabled) {
                status = -6;
                error = "gimbal not enabled";
            } else if (input >> yaw >> pitch && !(input >> extra)) {
                try {
                    const auto payload = gimbal_speed_payload(yaw, pitch);
                    status = bus.gimbal_speed(payload);
                    if (status == 0) unstopped = false;  // superseded by this command
                    moving = status == 0 && (yaw != 0 || pitch != 0);
                    deadline = Clock::now() + timeout;
                    error = "gimbal speed not sent";
                } catch (const std::invalid_argument&) {
                    status = -4;
                    error = "gimbal speed out of range";
                }
            }
            if (status != 0) halt();
        }
        return turret_detail::result("stock", status, error,
                                     std::string(",\"enabled\":") + (enabled ? "true" : "false"));
    }
};

// Blaster control for one agent session.
//   ARM ir|gel             once per session; gel also allows ir
//   LED brightness on|off  barrel LED, always allowed
//   FIRE ir|gel count      count 1..5, at most one request per 500 ms
// Status -3 means the shot request was sent but not acknowledged: the blaster
// may have fired. No request is ever retried.
template<class Bus> class BasicBlaster {
    using Clock = std::chrono::steady_clock;
    Bus& bus;
    std::mutex mu;
    int armed = -1;  // -1 none, 1 infrared only, 2 gel and infrared
    Clock::time_point last{};
    bool fired = false;

    static int level(BlasterKind kind) { return kind == BlasterKind::Gel ? 2 : 1; }

public:
    static constexpr std::chrono::milliseconds cooldown{500};

    explicit BasicBlaster(Bus& b) : bus(b) {}

    std::string apply(const std::string& line) {
        std::lock_guard<std::mutex> lock(mu);
        std::istringstream input(line);
        input.imbue(std::locale::classic());
        std::string op, name, state, extra;
        input >> op;
        int status = -4;
        const char* error = "invalid blaster command";
        try {
            if (op == "ARM" && input >> name && !(input >> extra)) {
                const int wanted = level(blaster_kind(name));
                status = armed < 0 ? 0 : -6;
                if (!status) armed = wanted;
                else error = "blaster already armed in this session";
            } else if (op == "LED") {
                int brightness = -1;
                if (input >> brightness >> state && !(input >> extra) && (state == "on" || state == "off")) {
                    status = bus.blaster_led(blaster_led_payload(brightness, state == "on"));
                    error = "blaster LED not sent";
                }
            } else if (op == "FIRE") {
                int count = 0;
                if (input >> name >> count && !(input >> extra)) {
                    const auto kind = blaster_kind(name);
                    const auto payload = blaster_fire_payload(kind, count);
                    const auto now = Clock::now();
                    if (armed < level(kind)) {
                        status = -6;
                        error = "blaster not armed for this kind";
                    } else if (fired && now - last < cooldown) {
                        status = -7;
                        error = "blaster cooldown";
                    } else {
                        fired = true;
                        last = now;
                        status = bus.blaster_fire(payload);
                        error = status == -3 ? "shot sent but not acknowledged" : "shot not sent";
                    }
                }
            }
        } catch (const std::invalid_argument&) {
            status = -4;
        }
        const char* arm = armed == 2 ? "\"gel\"" : armed == 1 ? "\"ir\"" : "null";
        return turret_detail::result("stock", status, error, std::string(",\"armed\":") + arm);
    }
};

using GimbalControl = BasicGimbalControl<SensorSubscription>;
using Blaster = BasicBlaster<SensorSubscription>;
} // namespace s1
