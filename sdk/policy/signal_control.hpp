#pragma once
#include "signals.hpp"

// Called once per LWRCL policy cycle. Inputs are null until the first sample.
// Enable imu in io.yaml before using the example below.
inline void on_signals(RobotSignals& signals) {
    // if (auto imu = std::atomic_load(&signals.imu)) {
    //     const double yaw_rate = imu->angular_velocity.z;
    // }
    // Output publishers send nothing until you call publish(message).
}
