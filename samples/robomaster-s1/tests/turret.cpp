#include <s1/turret.hpp>
#include <atomic>
#include <cstdlib>
#include <vector>

using Bytes = std::vector<std::uint8_t>;

struct Bus {
    std::vector<Bytes> speeds, shots, leds;
    std::vector<s1::RobotMode> modes;
    int mode_status = 0, fire_status = 0;
    std::atomic<bool> moving{false};
    std::atomic<int> stop_status{0}, stops{0};
    std::thread::id stopper;
    int gimbal_speed(const Bytes& p) {
        speeds.push_back(p);
        const bool move = p[0] || p[1] || p[4] || p[5];
        if (!move) {
            ++stops;
            stopper = std::this_thread::get_id();
            if (stop_status) return stop_status;
        }
        moving = move;
        return 0;
    }
    int robot_mode(s1::RobotMode m) { modes.push_back(m); return mode_status; }
    int blaster_fire(const Bytes& p) { shots.push_back(p); return fire_status; }
    int blaster_led(const Bytes& p) { leds.push_back(p); return 0; }
};

static void check(bool ok) { if (!ok) std::abort(); }
static bool has(const std::string& text, const char* part) { return text.find(part) != std::string::npos; }

static bool throws_speed(double y, double p) {
    try { s1::gimbal_speed_payload(y, p); } catch (const std::invalid_argument&) { return true; }
    return false;
}

int main() {
    // Payload layout: yaw, roll, pitch int16 LE in 0.1 deg/s, then 0xdc, 0.
    check(s1::gimbal_speed_payload(30, -12.5) == (Bytes{0x2c, 0x01, 0, 0, 0x83, 0xff, 0xdc, 0}));
    check(s1::gimbal_speed_payload(0, 0) == (Bytes{0, 0, 0, 0, 0, 0, 0xdc, 0}));
    check(s1::gimbal_speed_payload(-180, 180) == (Bytes{0xf8, 0xf8, 0, 0, 0x08, 0x07, 0xdc, 0}));
    check(throws_speed(180.01, 0) && throws_speed(0, -181) && throws_speed(NAN, 0) && throws_speed(0, INFINITY));

    check(s1::blaster_fire_payload(s1::BlasterKind::Gel, 1) == Bytes{0x01});
    check(s1::blaster_fire_payload(s1::BlasterKind::Infrared, 5) == Bytes{0x15});
    check(s1::blaster_led_payload(200, true) == (Bytes{0x71, 200, 200, 200, 1, 100, 0, 100, 0}));
    check(s1::blaster_led_payload(200, false) == (Bytes{0x70, 0, 0, 0, 1, 100, 0, 100, 0}));
    for (int n : {0, 6, -1}) {
        bool rejected = false;
        try { s1::blaster_fire_payload(s1::BlasterKind::Gel, n); } catch (const std::invalid_argument&) { rejected = true; }
        check(rejected);
    }

    // The real bus validates the same layouts and refuses foreign bytes.
    s1::SensorSubscription idle;
    check(idle.gimbal_speed(Bytes(8, 0)) == -4);
    check(idle.gimbal_speed(s1::gimbal_speed_payload(1, 1)) == -1);  // no subscription
    check(idle.blaster_fire(Bytes{0x26}) == -4 && idle.blaster_fire(Bytes{0x10}) == -4);
    check(idle.blaster_fire(Bytes{0x11}) == -1);
    check(idle.blaster_led(Bytes{0x72, 1, 1, 1, 1, 100, 0, 100, 0}) == -4);

    Bus bus;
    {
        s1::BasicGimbalControl<Bus> gimbal(bus);
        check(has(gimbal.apply("SPEED 10 0"), "\"status\":-6"));  // not enabled
        check(!bus.moving);
        bus.mode_status = -3;
        check(has(gimbal.apply("ENABLE"), "\"enabled\":false"));
        bus.mode_status = 0;
        check(has(gimbal.apply("ENABLE"), "\"applied\":true,\"status\":0,\"error\":null,\"enabled\":true"));
        check(bus.modes.back() == s1::RobotMode::Free);
        check(has(gimbal.apply("SPEED 20 -5"), "\"applied\":true"));
        check(bus.moving);
        // The watchdog stops the gimbal when commands are not repeated.
        for (int i = 0; i < 100 && bus.moving; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(!bus.moving);
        check(has(gimbal.apply("SPEED 500 0"), "\"status\":-4"));
        check(has(gimbal.apply("SPEED 1 2 3"), "\"status\":-4"));
        check(has(gimbal.apply("SPEED 10 10"), "\"applied\":true"));
        check(has(gimbal.apply("STOP"), "\"applied\":true"));
        check(!bus.moving);
        check(has(gimbal.apply("SPEED 10 10"), "\"applied\":true"));
        check(bus.moving);
    }
    check(!bus.moving);  // destructor stops

    // A stop that could not be sent is repeated until it is.
    {
        s1::BasicGimbalControl<Bus> gimbal(bus);
        check(has(gimbal.apply("ENABLE"), "\"enabled\":true"));
        check(has(gimbal.apply("SPEED 10 10"), "\"applied\":true"));
        bus.stop_status = -2;
        int n = bus.stops;
        for (int i = 0; i < 200 && bus.stops < n + 6; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(bus.moving && bus.stops >= n + 6);
        bus.stop_status = 0;
        for (int i = 0; i < 100 && bus.moving; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(!bus.moving);
        n = bus.stops;
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        check(bus.stops == n);
        // A new speed command replaces a pending stop instead of being cut short by it.
        bus.stop_status = -2;
        check(has(gimbal.apply("STOP"), "\"applied\":false"));
        bus.stop_status = 0;
        check(has(gimbal.apply("SPEED 10 10"), "\"applied\":true"));
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        check(bus.moving);
        // The destructor still tries when the watchdog stop already failed.
        bus.stop_status = -2;
        n = bus.stops;
        for (int i = 0; i < 200 && bus.stops < n + 6; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(bus.stops >= n + 6);
    }
    check(bus.stopper == std::this_thread::get_id());
    bus.stop_status = 0;
    bus.moving = false;

    {
        s1::BasicBlaster<Bus> blaster(bus);
        check(has(blaster.apply("FIRE ir 1"), "\"status\":-6"));
        check(has(blaster.apply("LED 128 on"), "\"applied\":true") && bus.leds.size() == 1);
        check(has(blaster.apply("ARM ir"), "\"armed\":\"ir\""));
        check(has(blaster.apply("ARM gel"), "\"status\":-6"));  // never escalates
        check(has(blaster.apply("FIRE gel 1"), "\"status\":-6"));
        check(has(blaster.apply("FIRE ir 2"), "\"applied\":true") && bus.shots.back() == Bytes{0x12});
        check(has(blaster.apply("FIRE ir 1"), "\"status\":-7"));  // cooldown
        std::this_thread::sleep_for(s1::BasicBlaster<Bus>::cooldown + std::chrono::milliseconds(20));
        bus.fire_status = -3;
        check(has(blaster.apply("FIRE ir 1"), "not acknowledged"));
        check(has(blaster.apply("FIRE ir 9"), "\"status\":-4"));
        check(has(blaster.apply("FIRE water 1"), "\"status\":-4"));
        check(bus.shots.size() == 2);
    }
    {
        bus.fire_status = 0;
        s1::BasicBlaster<Bus> blaster(bus);
        check(has(blaster.apply("ARM gel"), "\"armed\":\"gel\""));
        check(has(blaster.apply("FIRE gel 1"), "\"applied\":true") && bus.shots.back() == Bytes{0x01});
    }
}
