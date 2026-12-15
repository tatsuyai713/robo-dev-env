#pragma once
#include <stdint.h>

namespace s1::vision {
struct Result {
    float x, y; // Normalized centroid from the top left, meaningful only for score > 0.
    float score; // Mean patch confidence or zero if fewer than 3 patches qualify.
};

// Read-only, 640 x 360 YUY2, 1280 bytes per row. Never retains the input.
Result infer(const uint8_t* yuy2);
} // namespace s1::vision
