#include "behavior.hpp"
#include <limits>
int main() {
    State state{};
    auto result = control(state, {1., -1., .2});
    if (result.x != .1 || result.y != -.05 || result.yaw != .2) return 1;
    state.gyro[0] = std::numeric_limits<double>::quiet_NaN();
    return control(state, {.1, 0., 0.}).x != 0.;
}
