#include "application.hpp"
#include <s1/sensors.hpp>
#include <iostream>
#include <s1/loop.hpp>
#include <memory>
int main(int argc,char** argv) try {
    using namespace std::chrono;
    if (argc < 2 || argc > 4) {
        std::cerr << "s1_node PC_IP|--local [frames, 0=continuous] [--sensors]\n";
        return 2;
    }
    const auto limit = argc>=3 ? std::stoull(argv[2]) : 0;
    if (argc==4 && std::string(argv[3])!="--sensors") return 2;
    const bool local = std::string(argv[1]) == "--local";
    if (local && (!limit || limit > 1200)) return 2;
    std::unique_ptr<s1::Sender> sender;
    if (!local) sender = std::make_unique<s1::Sender>(argv[1]);
    s1::Sensors sensors(argc==4);
    if (argc==4 && !sensors.available())
        std::cerr << "Android sensors unavailable, omitting gyro and accel\n";
    s1::run_loop(limit, milliseconds(50),
        [&]{ return sensors.read(); },
        [](s1::Sample& frame, s1::Tick tick){ update(frame, tick.elapsed); },
        [&](const s1::Sample& frame, s1::Tick tick){
            const auto message = s1::encode(frame, tick.sequence);
            if (sender) sender->send(message);
            if (local || tick.sequence % 20 == 0) std::cout << message << std::endl;
            if (!std::cout) throw std::runtime_error("output failed");
        }, local);
} catch(const std::exception& error) {
    std::cerr << error.what() << std::endl;
    return 1;
}
