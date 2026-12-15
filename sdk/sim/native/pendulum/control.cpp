#include "control.hpp"

double control_step(double position, double angle, double velocity, double angular_velocity) {
    const auto effort = 0.15 * position + 2.0 * angle + 0.25 * velocity + 0.4 * angular_velocity;
    if (effort > 1.0) return 1.0;
    if (effort < -1.0) return -1.0;
    return effort;
}
