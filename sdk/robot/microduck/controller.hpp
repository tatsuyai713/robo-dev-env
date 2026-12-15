#pragma once
#include <array>

namespace microduck {
using Observation = std::array<float, 61>;
using Action = std::array<float, 14>;
// Called once per 20 ms simulation tick. Return normalized joint commands.
Action control(const Observation& observation, const Action& prediction);
}
