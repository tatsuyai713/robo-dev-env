#include <microduck/controller.hpp>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <string_view>

extern "C" const unsigned char _binary_policy_onnx_start[], _binary_policy_onnx_end[];

int main(int argc, char** argv) {
    if (argc == 2 && std::string_view(argv[1]) == "--weights") {
        std::cout.write(reinterpret_cast<const char*>(_binary_policy_onnx_start),
                        _binary_policy_onnx_end - _binary_policy_onnx_start);
        return std::cout ? 0 : 1;
    }
    std::cout << std::setprecision(9);
    microduck::Observation obs{};
    microduck::Action prediction{};
    unsigned long tick;
    while (std::cin >> tick) {
        for (auto& x : obs) if (!(std::cin >> x) || !std::isfinite(x)) return 2;
        for (auto& x : prediction) if (!(std::cin >> x) || !std::isfinite(x)) return 2;
        auto action = microduck::control(obs, prediction);
        std::cout << tick;
        for (float x : action) {
            if (!std::isfinite(x)) return 3;
            std::cout << ' ' << x;
        }
        std::cout << std::endl;
    }
    return std::cin.eof() ? 0 : 2;
}
