// Compiled separately with -mfpu=neon. The runtime dispatcher is baseline ARMv7.
#include "policy.hpp"
#include <arm_neon.h>

namespace s1_policy {
namespace {
// Truncate Lambert's continued fraction for tanh after denominator 21.
// Evaluate both polynomials in parallel, then refine a reciprocal twice.
inline float32x4_t activate(float32x4_t input) {
    auto one = vdupq_n_f32(1.f);
    auto x = vmaxq_f32(vdupq_n_f32(-8.f), vminq_f32(input, vdupq_n_f32(8.f)));
    auto u = vmulq_f32(x, x);
    auto p = vaddq_f32(vdupq_n_f32(2145.f), u);
    auto q = vmlaq_n_f32(vdupq_n_f32(45045.f), u, 66.f);
    p = vmlaq_f32(vdupq_n_f32(675675.f), p, u);
    q = vmlaq_f32(vdupq_n_f32(7567560.f), q, u);
    p = vmlaq_f32(vdupq_n_f32(64324260.f), p, u);
    q = vmlaq_f32(vdupq_n_f32(413513100.f), q, u);
    p = vmlaq_f32(vdupq_n_f32(1964187225.f), p, u);
    q = vmlaq_f32(vdupq_n_f32(6547290750.f), q, u);
    p = vmlaq_f32(vdupq_n_f32(13749310575.f), p, u);
    q = vmlaq_f32(vdupq_n_f32(13749310575.f), q, u);
    auto r = vrecpeq_f32(q);
    r = vmulq_f32(r, vrecpsq_f32(q, r));
    r = vmulq_f32(r, vrecpsq_f32(q, r));
    auto y = vmulq_f32(vmulq_f32(x, p), r);
    return vmaxq_f32(vnegq_f32(one), vminq_f32(one, y));
}

inline float32x4_t hidden(int i, Vec a) {
    // Transpose a block of four rows of W1 for the two multiply-adds.
    float32x4_t wx = {W1[i][0], W1[i+1][0], W1[i+2][0], W1[i+3][0]};
    float32x4_t wy = {W1[i][1], W1[i+1][1], W1[i+2][1], W1[i+3][1]};
    return activate(vmlaq_n_f32(vmulq_n_f32(wx, a[0]), wy, a[1]));
}
} // namespace

Vec infer_neon(Vec a) {
    if (!std::isfinite(a[0]) || !std::isfinite(a[1])) return {};
    auto h0 = hidden(0, a), h1 = hidden(4, a);
    auto reduce = [&](int i) {
        auto v = vmlaq_f32(vmulq_f32(h0, vld1q_f32(W2[i])), h1, vld1q_f32(W2[i]+4));
        return vadd_f32(vget_low_f32(v), vget_high_f32(v));
    };
    auto sum = vpadd_f32(reduce(0), reduce(1));
    auto result = vmul_n_f32(vget_low_f32(activate(vcombine_f32(sum, sum))), speed);
    return {vget_lane_f32(result, 0), vget_lane_f32(result, 1)};
}
} // namespace s1_policy
