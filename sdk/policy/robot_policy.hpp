#pragma once
#include "policy.hpp"
namespace robot {
struct Velocity { float x{}, y{}; };
using Observation = s1_policy::Vec;
using Kernel = Observation (*)(Observation);
struct Policy {
    Kernel kernel = s1_policy::infer;
    Velocity predict(Observation obs) const {
        const auto action = kernel(obs);
        return {action[0], action[1]};
    }
};
inline Observation observe(float x, float y, float yaw, float goal_x, float goal_y) {
    return s1_policy::observe(x,y,yaw,goal_x,goal_y);
}
inline Velocity checked_action(const Policy& model, Observation state,
                     Velocity (*control)(const Policy&,Observation)) {
    if ((!state[0] && !state[1]) || !std::isfinite(state[0]) || !std::isfinite(state[1])) return {};
    auto v = control(model,state);
    if (!std::isfinite(v.x) || !std::isfinite(v.y)) return {};
    return v;
}
inline Velocity step(const Policy& model, Observation state,
                     Velocity (*control)(const Policy&,Observation)) {
    const auto v=checked_action(model,state,control);
    constexpr float limit = s1_policy::speed;
    return {std::clamp(v.x,-limit,limit),std::clamp(v.y,-limit,limit)};
}
}
