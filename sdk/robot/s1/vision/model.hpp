#pragma once
#include <stdint.h>

namespace s1::vision {
struct Result {
    float x, y; // Normalized centroid from the top left, meaningful only for score > 0.
    float score; // Mean patch confidence or zero if fewer than 3 patches qualify.
};

// Read-only, 640 x 360 YUY2, 1280 bytes per row. Never retains the input.
Result infer(const uint8_t* yuy2);
// 1280 x 720 NV12, stride 1280. Sample every other luma row and column in place.
Result infer_nv12(const uint8_t* pixels);
// 640 x 360 mono8, stride 640.
Result infer_gray(const uint8_t* pixels);
// 40 x 30 patches of 8 luma samples, packed row-major.
Result infer_patches(const uint8_t* pixels);
} // namespace s1::vision
