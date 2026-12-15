#pragma once
#include <array>
struct State {
    std::array<double, 15> joints;
    std::array<double, 3> gyro;
};
struct Velocity { double x{}, y{}, yaw{}; };
Velocity control(const State& state, Velocity request);
