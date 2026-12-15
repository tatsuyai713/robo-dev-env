#pragma once
#include "h264.hpp"
#include "nv12.hpp"
#include <chrono>
#include <thread>

namespace s1 {
// Experimental capture only. The callback borrows one Annex B access unit
// until it returns. Keep it bounded because a camera buffer is held meanwhile.
template<class Callback>
void capture_h264(unsigned frames, Callback&& callback) {
    if (!frames || frames > 300) throw std::invalid_argument("expected 1..300 frames");
    using namespace std::chrono;
    H264Encoder encoder;
    unsigned index = 0;
    auto next = steady_clock::now();
    capture_nv12(frames, [&](const std::uint8_t* data, unsigned stride) {
        std::this_thread::sleep_until(next);
        next = steady_clock::now() + microseconds(1000000 / H264Encoder::fps);
        // capture_nv12 validates bytesused against this lower bound.
        const auto bytes = std::size_t(stride) * H264Encoder::source_height * 3 / 2;
        const auto unit = encoder.encode(data, bytes, stride, index++ * 1000 / H264Encoder::fps);
        callback(unit);
    });
}
} // namespace s1
