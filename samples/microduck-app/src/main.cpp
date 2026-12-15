#include "transport.hpp"
#include <microduck/body.hpp>
#include <iostream>
#include <string_view>

int main(int argc, char** argv) try {
    const bool probe = argc == 2 && std::string_view(argv[1]) == "--self-test";
    start_transport(argc, argv, [probe](Exchange exchange) {
        if (probe) {
            exchange(R"({"self_test":true})");
            std::cout << "Transport initialized" << std::endl;
            return;
        }
        auto body = microduck::open_body();
        for (unsigned tick = 0; DUCK_FRAMES == 0 || tick < DUCK_FRAMES; ++tick) {
            auto raw = body->read();
            State state{raw.at("joints").get<std::array<double, 15>>(),
                        raw.at("imu").at("gyro").get<std::array<double, 3>>()};
            auto velocity = control(state, exchange(raw.dump()));
            if constexpr (DUCK_COMMANDS) body->move(velocity.x, velocity.y, velocity.yaw);
            if (tick % 25 == 0)
                std::cout << "frame=" << tick << " joints=" << state.joints.size()
                          << " gyro_z=" << state.gyro[2] << " vx=" << velocity.x << std::endl;
        }
        if constexpr (DUCK_COMMANDS) body->move(0., 0., 0.);
    });
} catch (const std::exception& error) {
    std::cerr << error.what() << std::endl;
    return 1;
}
