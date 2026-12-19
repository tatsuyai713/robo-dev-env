#pragma once
// Gimbal travel limits for every gimbal rate command an app sends (cmd_gimbal, and the gimbal part of
// local/follow_rates on both of its routes: the hardware node's own subscription and the relay of a
// Native app, which republishes it as cmd_gimbal). s1/onboard/controls.hpp applies it in one place.
//
// Angles in the joint_states convention (position[4], [5]): pan +left, tilt +down, rad.
// Rates in the cmd_gimbal convention: yaw_speed +left, pitch_speed +down, rad/s.
// The S1 range (models/s1.xml, DJI's specification): pan +-250 deg, tilt 20 deg down ... 35 deg up.
// The firmware also stops at its own ends; this makes the SDK's behaviour explicit and the same in
// the SIM: within 1 deg of an end, the rate component that would go further out becomes zero, the
// one back into the range is kept. Without a recent angle (no telemetry for 200 ms) nothing is
// changed: the firmware's own ends still hold.
#include <chrono>
#include <cmath>
#include <mutex>

namespace s1 {
inline constexpr double gimbal_pan_limit = 4.363323129985824;     // 250 deg
inline constexpr double gimbal_tilt_down = 0.3490658503988659;    // 20 deg
inline constexpr double gimbal_tilt_up = 0.6108652381980153;      // 35 deg
inline constexpr double gimbal_end_margin = 0.017453292519943295;  // 1 deg

// Zero the parts of (yaw, pitch) that would move the gimbal further past an end of its range.
inline void gimbal_travel(double pan, double tilt, double& yaw, double& pitch) {
    if (!std::isfinite(pan) || !std::isfinite(tilt)) return;
    if ((pan >= gimbal_pan_limit - gimbal_end_margin && yaw > 0) ||
        (pan <= -gimbal_pan_limit + gimbal_end_margin && yaw < 0)) yaw = 0;
    if ((tilt >= gimbal_tilt_down - gimbal_end_margin && pitch > 0) ||
        (tilt <= -gimbal_tilt_up + gimbal_end_margin && pitch < 0)) pitch = 0;
}

// The newest gimbal angles, written by the telemetry reader, read by the command callbacks.
class GimbalAngles {
    using Clock = std::chrono::steady_clock;
    mutable std::mutex mutex;
    double pan = 0, tilt = 0;
    Clock::time_point time{};
    bool known = false;
public:
    void set(double p, double t, Clock::time_point now = Clock::now()) {
        std::lock_guard<std::mutex> lock(mutex);
        pan = p;
        tilt = t;
        time = now;
        known = true;
    }
    // Applies gimbal_travel with the newest angles, if they are at most 200 ms old.
    void limit(double& yaw, double& pitch, Clock::time_point now = Clock::now()) const {
        std::lock_guard<std::mutex> lock(mutex);
        if (known && now - time <= std::chrono::milliseconds(200)) gimbal_travel(pan, tilt, yaw, pitch);
    }
};
}
