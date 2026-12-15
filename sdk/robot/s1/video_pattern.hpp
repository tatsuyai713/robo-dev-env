#pragma once
#include <cstdint>
#include <cstring>

namespace s1 {
inline void video_pattern(std::uint8_t* frame, unsigned index) {
    constexpr unsigned width=1280, height=720, luma_size=width*height;
    // Limited-range YUV color bars, followed by a moving black/white marker.
    struct Color { std::uint8_t y, u, v; };
    constexpr Color bars[] = {
        {235,128,128}, {210,16,146}, {170,166,16}, {145,54,34},
        {106,202,222}, {81,90,240}, {41,240,110}, {16,128,128}
    };
    constexpr unsigned band = width / 8;
    constexpr unsigned marker = 48;
    const unsigned left = (index * 12) % (width - marker + 2);
    auto* uv = frame + luma_size;
    for (unsigned i = 0; i < 8; ++i) {
        const unsigned start = i * band;
        std::memset(frame + start, bars[i].y, band);
        for (unsigned x = start; x < start + band; x += 2) {
            uv[x] = bars[i].u;
            uv[x + 1] = bars[i].v;
        }
    }
    std::memset(frame + left, 16, marker);
    std::memset(frame + left + 8, 235, marker - 16);
    std::memset(uv + left, 128, marker);
    for (unsigned y = 1; y < height; ++y)
        std::memcpy(frame + y * width, frame, width);
    for (unsigned y = 1; y < height / 2; ++y)
        std::memcpy(uv + y * width, uv, width);
}

} // namespace s1
