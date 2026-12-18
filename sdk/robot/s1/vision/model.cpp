#include "model.hpp"
#include "weights.hpp"
#include <cmath>
#include <cstdlib>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace s1::vision {
namespace {
#ifdef __ARM_NEON
inline unsigned sum8(uint8x8_t v) {
    auto s = vpaddl_u16(vpaddl_u8(v));
    return vget_lane_u32(vpadd_u32(s, s), 0);
}
#endif

template<int step> inline float logit(const uint8_t* p) {
    // Eight luma samples, packed or interleaved. Measure
    // alternating texture using four absolute differences between pixel pairs.
#ifdef __ARM_NEON
    auto y = step == 1 ? vld1_u8(p) : vld2_u8(p).val[0];
    unsigned total = sum8(y);
    unsigned diff = sum8(vabd_u8(y, vrev16_u8(y))) >> 1;
#else
    unsigned total = 0, diff = 0;
    for (unsigned i=0; i<8*step; i+=2*step) {
        int a=p[i], b=p[i+step];
        total += a+b;
        diff += std::abs(a-b);
    }
#endif
    return weights::bias + weights::luminance*total + weights::difference*diff;
}
} // namespace

template<int step, bool patches=false> static Result detect(const uint8_t* yuy2, int stride) {
    if (!yuy2) return {};
    float xsum=0, ysum=0, sum=0;
    unsigned hits=0;
    // One sparse pass over 40 x 30 patches. Skip the sigmoid for rejected
    // patches and for saturated probabilities to avoid per-pixel libm calls.
    for (int y=6; y<360; y+=12) {
        const auto* row=yuy2 + (patches ? y/12 : y)*stride;
        for (int x=0; x<640; x+=16) {
            float z=logit<step>(row + (patches ? x/2 : step*x));
            if (z < 1.38629436f) continue; // logit(0.8)
            float p=z>=12.f ? 1.f : 1.f/(1.f+std::exp(-z));
            xsum += p*(x+4);
            ysum += p*(y+.5f);
            sum += p;
            ++hits;
        }
    }
    if (hits<3) return {};
    return {xsum/(sum*640.f), ysum/(sum*360.f), sum/hits};
}
Result infer(const uint8_t* yuy2) { return detect<2>(yuy2, 1280); }
Result infer_nv12(const uint8_t* pixels) { return detect<2>(pixels, 2560); }
Result infer_gray(const uint8_t* pixels) { return detect<1>(pixels, 640); }
Result infer_patches(const uint8_t* pixels) { return detect<1,true>(pixels, 320); }
} // namespace s1::vision
