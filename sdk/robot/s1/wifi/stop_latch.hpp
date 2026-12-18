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
        stopped = true;
        bench_until.store(0);
        if (active >= 0) shutdown(active, SHUT_RDWR);
    }
    bool reset() {
        std::lock_guard<std::mutex> lock(mutex);
        if (active != -1) return false;
        stopped = false;
        return true;
    }
    bool latched() {
        std::lock_guard<std::mutex> lock(mutex);
        return stopped;
    }
};
inline StopLatch stop_latch;
}
