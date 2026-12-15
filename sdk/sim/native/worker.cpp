#include "control.hpp"

#include <cmath>
#include <cstdint>
#include <iomanip>
#include <iostream>

int main() {
    std::uint64_t step;
    double position, angle, velocity, angular_velocity;
    std::cout << std::setprecision(17);
    while (std::cin >> step >> position >> angle >> velocity >> angular_velocity) {
        if (!std::isfinite(position) || !std::isfinite(angle) ||
            !std::isfinite(velocity) || !std::isfinite(angular_velocity)) {
            return 2;
        }
        std::cout << step << ' ' << control_step(position, angle, velocity, angular_velocity) << std::endl;
    }
    return std::cin.eof() ? 0 : 2;
}
