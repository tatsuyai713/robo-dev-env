#pragma once
#include <cstdint>
namespace ball {
struct Detection { int x, y, diameter; float logit; };
// 160 x 90 mono8, center and diameter in input pixels. diameter=0 means no match.
Detection detect(const uint8_t* image, bool filter=true, int* evaluated=nullptr);
}
