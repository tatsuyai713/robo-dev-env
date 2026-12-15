#pragma once
#include "robot_policy.hpp"

// This is the application entry point for both robots. Units are m/s.
inline robot::Velocity control(const robot::Policy& model, robot::Observation state) {
    auto action = model.predict(state);
    return action;
}
