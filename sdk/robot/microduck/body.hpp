#pragma once
#include <memory>
#include <nlohmann/json.hpp>

namespace microduck {
// A driver owns its bus. read() waits for the next sensor frame.
// The frame uses robot.state joint order and gyro units (rad/s).
struct Body {
    virtual ~Body() = default;
    virtual nlohmann::json read() = 0;
    virtual void move(double vx, double vy, double yaw_rate) = 0;
};
std::unique_ptr<Body> open_body();
}
