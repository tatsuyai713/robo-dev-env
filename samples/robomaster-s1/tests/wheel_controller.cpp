#include <s1/wheel_controller.hpp>
#include <atomic>
#include <cstring>

namespace {
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;

std::int64_t now_ns() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now().time_since_epoch()).count();
}

struct Fake final : s1::WheelIO {
    s1::WheelSample sample{{0, -1, 3, 4}, std::nullopt};
    s1::WheelRates last{};
    bool fail_read = false, fail_write = false, throw_write = false;
    int writes = 0;
    std::atomic<int> stops{0};
    s1::WheelSample read() override {
        if (fail_read) throw std::runtime_error("read");
        return sample;
    }
    bool write(const s1::WheelRates& w) override {
        ++writes;
        if (throw_write) throw std::runtime_error("write");
        last = w;
        return !fail_write;
    }
    void stop() noexcept override { ++stops; }
};

void require(bool condition) {
    if (!condition) throw std::runtime_error("wheel controller contract");
}
}

int main() {
    s1::WheelController absent(nullptr);
    require(!absent.drive(.1, 0, 0) && absent.fault() && !absent.active());
    absent.stop();
    require(!absent.wheels({1, 2, 3, 4}));

    Fake io;
    {
        s1::WheelController c(io);
        auto invalid = [&] {
            c.stop();
            const int before = io.stops;
            require(!c.drive(.1, 0, 0) && c.fault() && !c.active());
            require(io.stops == before + 1 && io.writes == 0);
        };
        invalid(); // no timestamp
        io.sample.mono_ns = now_ns() - 250000000;
        invalid();
        io.sample.mono_ns = now_ns() + 1000000000;
        invalid();
        io.sample.mono_ns = now_ns();
        io.sample.encoder_ticks[2].reset();
        invalid();
        io.sample.encoder_ticks[2] = 3;
        io.fail_read = true;
        invalid();
        io.fail_read = false;
        c.stop();
        require(!c.wheels({1, 2, 3, 21}) && io.writes == 0);
        c.stop();
        io.sample.mono_ns = now_ns();
        require(c.drive(.1, 0, 0) && io.last == s1::WheelRates{2, 2, 2, 2});
        require(c.active() && !c.fault());
        const int stops = io.stops;
        require(!c.wheels({1, 2, 3, 4})); // replay
        require(io.stops == stops + 1 && io.writes == 1);
        io.sample.mono_ns = now_ns();
        require(!c.drive(.1, 0, 0)); // latched
        c.stop();
        io.fail_write = true;
        require(!c.wheels({1, 2, 3, 4}) && !c.active() && c.fault());
        io.fail_write = false;
        io.throw_write = true;
        c.stop();
        io.sample.mono_ns = now_ns();
        require(!c.drive(.1, 0, 0) && c.fault());
        io.throw_write = false;
        c.stop();
        io.sample.mono_ns = now_ns();
        require(c.wheels({1, -2, 3, -4}) && io.last == s1::WheelRates{1, -2, 3, -4});
        const auto start = Clock::now();
        const int initial = io.stops;
        while (io.stops == initial && Clock::now() - start < 1s) std::this_thread::sleep_for(5ms);
        require(io.stops == initial + 1 && Clock::now() - start >= 220ms);
        require(!c.active() && c.fault() && std::strcmp(c.fault(), "command timeout") == 0);
    }
    const auto before = io.stops.load();
    {
        s1::WheelController c(io);
        io.sample.mono_ns = now_ns();
        require(c.drive(.1, 0, 0));
    }
    require(io.stops == before + 1);
}
