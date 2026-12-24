#pragma once
#include <atomic>
#include <mutex>
#include <sys/socket.h>

namespace s1::onboard {
inline std::atomic<long long> bench_until{0};
class StopLatch {
    std::mutex mutex;
    int active = -1;
    bool stopped = false;
    bool held = false;  // after a stop, also once it is reset: the resident apps wait for the next start
public:
    bool enter(int fd) {
        std::lock_guard<std::mutex> lock(mutex);
        if (stopped || active != -1 || fd < 0) return false;
        active = fd;
        return true;
    }
    void leave() {
        std::lock_guard<std::mutex> lock(mutex);
        bench_until.store(0);
        active = -1;
    }
    bool renew(long long deadline) {
        std::lock_guard<std::mutex> lock(mutex);
        if (stopped) return false;
        bench_until.store(deadline);
        return true;
    }
    void trip() {
        std::lock_guard<std::mutex> lock(mutex);
        stopped = held = true;
        bench_until.store(0);
        if (active >= 0) shutdown(active, SHUT_RDWR);
    }
    bool reset() {
        std::lock_guard<std::mutex> lock(mutex);
        if (active != -1) return false;
        stopped = false;
        return true;
    }
    // Whether the resident apps may drive. A reset alone must not set a robot in motion whose app still runs.
    bool resident() {
        std::lock_guard<std::mutex> lock(mutex);
        return !stopped && !held;
    }
    // The paired PC has started an app (s1 project start, restart, enable --now).
    void started() {
        std::lock_guard<std::mutex> lock(mutex);
        if (!stopped) held = false;
    }
    bool latched() {
        std::lock_guard<std::mutex> lock(mutex);
        return stopped;
    }
};
inline StopLatch stop_latch;
}
