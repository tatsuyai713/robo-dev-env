#include "behavior.hpp"
#include <algorithm>
#include <cmath>

// Replace this function with your own state-dependent behavior.
Velocity control(const State& state, Velocity request) {
    for (double x : state.joints) if (!std::isfinite(x)) return {};
    for (double x : state.gyro) if (!std::isfinite(x)) return {};
    if (!std::isfinite(request.x) || !std::isfinite(request.y) || !std::isfinite(request.yaw))
        return {};
    return {std::clamp(request.x, -.1, .1), std::clamp(request.y, -.05, .05),
            std::clamp(request.yaw, -.3, .3)};
}
