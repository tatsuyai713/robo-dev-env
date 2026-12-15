#pragma once
#include "mecanum.hpp"
#include <condition_variable>
#include <mutex>
#include <thread>

namespace s1 {
// The caller owns the single, calibrated WheelIO and must keep it alive until
// destruction. Driver calls are serialized, must be bounded and must not call
// back into this controller. A hardware timeout is still required for blocked
// I/O, process loss and scheduling failures. No driver is selected implicitly.
class WheelController {
    using Clock = std::chrono::steady_clock;
    using Ns = std::chrono::nanoseconds;

public:
    static constexpr auto timeout = std::chrono::milliseconds(250);

    explicit WheelController(WheelIO* driver, Mecanum model = Mecanum{})
        : driver_(driver), model_(model), fault_(driver ? nullptr : "no wheel driver"),
          watchdog_(&WheelController::watch, this) {}

    explicit WheelController(WheelIO& driver, Mecanum model = Mecanum{})
        : WheelController(&driver, model) {}

    WheelController(const WheelController&) = delete;
    WheelController& operator=(const WheelController&) = delete;

    ~WheelController() {
        {
            std::lock_guard<std::mutex> guard(lock_);
            closing_ = true;
            halt(nullptr);
        }
        watchdog_.join();
    }

    bool drive(double vx, double vy, double wz) {
        return apply([&] { return model_.inverse(vx, vy, wz); });
    }

    bool wheels(const WheelRates& rates) {
        return apply([&] { return model_.direct(rates); });
    }

    // Explicit stop acknowledges a latched fault. A subsequent command still
    // requires a new observation, even if ticks have not changed.
    void stop() noexcept {
        std::lock_guard<std::mutex> guard(lock_);
        halt(driver_ ? nullptr : "no wheel driver");
    }

    bool active() const {
        std::lock_guard<std::mutex> guard(lock_);
        return deadline_ && Clock::now() < *deadline_;
    }

    const char* fault() const {
        std::lock_guard<std::mutex> guard(lock_);
        return fault_;
    }

private:
    bool halt(const char* reason) noexcept {
        deadline_.reset();
        fault_ = reason;
        if (driver_) driver_->stop();
        changed_.notify_all();
        return false;
    }

    template<class Compute>
    bool apply(Compute compute) {
        const auto requested = Clock::now();
        std::lock_guard<std::mutex> guard(lock_);
        if (closing_ || fault_ || !driver_) return false;
        const auto allowed = std::min(requested + timeout, deadline_.value_or(Clock::time_point::max()));
        if (Clock::now() >= allowed) return halt("command timeout");
        WheelRates rates;
        try {
            rates = compute();
        } catch (const std::invalid_argument&) {
            return halt("invalid wheel target");
        }
        try {
            const WheelSample sample = driver_->read();
            for (const auto& ticks : sample.encoder_ticks)
                if (!ticks) return halt("missing encoder");
            if (!sample.mono_ns || *sample.mono_ns < 0)
                return halt("missing encoder timestamp");
            const auto now = Clock::now();
            const auto ns = std::chrono::duration_cast<Ns>(now.time_since_epoch()).count();
            const auto stamp = *sample.mono_ns;
            if (stamp <= last_stamp_ || stamp > ns || Ns(ns - stamp) >= timeout)
                return halt("stale or invalid encoder timestamp");
            last_stamp_ = stamp;
            // Neither an old sample nor a slow read may extend a previous command.
            const auto expires = std::min(requested + timeout,
                now + std::chrono::duration_cast<Clock::duration>(timeout - Ns(ns - stamp)));
            const auto write_by = std::min(allowed, expires);
            if (Clock::now() >= write_by) return halt("command timeout");
            if (!driver_->write(rates)) return halt("wheel write failed");
            if (Clock::now() >= write_by) return halt("command timeout");
            deadline_ = expires;
            changed_.notify_all();
            return true;
        } catch (...) {
            return halt("wheel I/O error");
        }
    }

    void watch() {
        std::unique_lock<std::mutex> guard(lock_);
        while (!closing_) {
            if (!deadline_) {
                changed_.wait(guard, [&] { return closing_ || deadline_.has_value(); });
            } else {
                const auto until = *deadline_;
                if (Clock::now() >= until) halt("command timeout");
                else changed_.wait_until(guard, until);
            }
        }
    }

    WheelIO* const driver_;
    const Mecanum model_;
    mutable std::mutex lock_;
    std::condition_variable changed_;
    std::optional<Clock::time_point> deadline_;
    std::int64_t last_stamp_ = -1;
    const char* fault_;
    bool closing_ = false;
    std::thread watchdog_;
};
} // namespace s1
