#pragma once
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <exception>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace robot {
// Independent of the control executor and simulated time. Never issues commands.
class PackageHealth {
    using Clock = std::chrono::steady_clock;
    static int64_t now() {
        return std::chrono::duration_cast<std::chrono::milliseconds>(
            Clock::now().time_since_epoch()).count();
    }
    const int64_t start = now();
    std::atomic<int64_t> last_rx{0}, last_tx{0}, rx{0}, tx{0};
    std::mutex mutex;
    std::condition_variable wake;
    bool stopping = false;
    std::thread worker;
public:
    using Values = std::vector<std::pair<std::string, std::string>>;
    void received() { last_rx = now(); ++rx; }
    void sent() { last_tx = now(); ++tx; }

    template<class Publish>
    explicit PackageHealth(Publish publish, int limit_ms = 500)
        : worker([this, publish, limit_ms] {
            std::unique_lock<std::mutex> lock(mutex);
            unsigned trips = 0;
            bool stale = false;
            do {
                lock.unlock();
                auto r = last_rx.load(), w = last_tx.load(), t = now();
                bool timeout = (r && t-r > limit_ms) || (w && t-w > limit_ms) ||
                               ((!r || !w) && t-start > 3000);
                if (timeout && !stale) ++trips;
                stale = timeout;
                const char* state = stale ? "stale" : (!r || !w) ? "starting" : "ok";
                Values values{{"watchdog", state}, {"limit_ms", std::to_string(limit_ms)},
                    {"trips", std::to_string(trips)}, {"uptime_ms", std::to_string(t-start)},
                    {"rx_count", std::to_string(rx.load())}, {"tx_count", std::to_string(tx.load())},
                    {"rx_age_ms", r ? std::to_string(t-r) : "unknown"},
                    {"tx_age_ms", w ? std::to_string(t-w) : "unknown"}};
                try {
                    publish(stale ? 3 : (!r || !w) ? 1 : 0, state, values);
                } catch (const std::exception& error) {
                    std::cerr << "Diagnostics: " << error.what() << '\n';
                }
                lock.lock();
            } while (!wake.wait_for(lock, std::chrono::milliseconds(100), [this]{return stopping;}));
        }) {}
    ~PackageHealth() {
        {
            std::lock_guard<std::mutex> guard(mutex);
            stopping = true;
        }
        wake.notify_all();
        worker.join();
    }
};
}
