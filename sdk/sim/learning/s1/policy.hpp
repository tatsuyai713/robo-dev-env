#pragma once
#include "weights.hpp"
#include <algorithm>
#include <array>
#include <cmath>

// Inference only. Callers own timestamp validation and actuator authorization.
namespace s1_policy {
using Vec = std::array<float, 2>;
#ifdef ROBOT_POLICY_SPEED
inline constexpr float speed = ROBOT_POLICY_SPEED;
static_assert(speed > 0.f && speed <= .20f);
#else
inline constexpr float speed = 0.08f;
#endif
inline constexpr float goal_tolerance = 0.05f;
inline constexpr float observation_scale = 0.20f;

// ROS odometry pose and goal are expressed in the same frame, in metres/radians.
inline Vec observe(float x, float y, float yaw, float goal_x, float goal_y) {
    const float dx = goal_x - x, dy = goal_y - y;
    const float distance = std::hypot(dx, dy);
    if (!std::isfinite(distance) || !std::isfinite(yaw) || distance <= goal_tolerance)
        return {};
    const float c = std::cos(yaw), s = std::sin(yaw);
    const float norm = std::max(observation_scale, distance);
    return {(c * dx + s * dy) / norm, (-s * dx + c * dy) / norm};
}

// Body-frame velocity in m/s. Yaw velocity is always zero.
inline Vec infer(Vec obs) {
    if (!std::isfinite(obs[0]) || !std::isfinite(obs[1])) return {};
    Vec sum{};
    for (int i = 0; i < 8; ++i) {
        const float h = std::tanh(W1[i][0] * obs[0] + W1[i][1] * obs[1]);
        for (int j = 0; j < 2; ++j) sum[j] += W2[j][i] * h;
    }
    return {speed * std::tanh(sum[0]), speed * std::tanh(sum[1])};
}
} // namespace s1_policy
