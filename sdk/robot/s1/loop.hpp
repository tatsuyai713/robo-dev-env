#pragma once
#include "telemetry.hpp"
#include <thread>

namespace s1 {
// Acquisition, user code and output share a monotonic timeline. Never catch up
// with a burst of late frames. A finite session stops after a missed deadline.
struct Tick {
    uint64_t sequence;
    double elapsed;
};

template<class Read, class Update, class Publish>
void run_loop(uint64_t frames, std::chrono::milliseconds period, Read read,
              Update update, Publish publish, bool strict = true) {
    using Clock = std::chrono::steady_clock;
    if (period.count() <= 0) throw std::invalid_argument("invalid period");
    const auto start = Clock::now();
    auto deadline = start;
    for (uint64_t i = 0; !frames || i < frames; ++i) {
        deadline += period;
        auto sample = read();
        Tick tick{i, std::chrono::duration<double>(Clock::now() - start).count()};
        update(sample, tick);
        auto current = Clock::now();
        if (strict && current >= deadline) throw std::runtime_error("late update");
        publish(sample, tick);
        current = Clock::now();
        if (current >= deadline) {
            if (strict) throw std::runtime_error("late output");
            deadline = current;
        }
        std::this_thread::sleep_until(deadline);
    }
}
} // namespace s1
