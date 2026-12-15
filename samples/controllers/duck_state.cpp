#include <microduck/client.hpp>
#include <iostream>

int main() try {
    microduck::Client duck;
    duck.subscribe();
    for (int i = 0; i < 150; ++i) {
        auto state = duck.state();
        if (i % 25 == 0)
            std::cout << "frame=" << i << " joints=" << state.at("joints").size()
                      << " imu=" << state.value("imu", microduck::Json(nullptr)) << std::endl;
    }
} catch (const std::exception& e) {
    std::cerr << e.what() << std::endl;
    return 1;
}
