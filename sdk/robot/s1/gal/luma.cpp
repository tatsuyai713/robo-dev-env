#include <cstdint>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

namespace s1::gal {
// Read the locked GAL surface sequentially. Byte-at-a-time reads from
// uncached graphics memory can cost more than the resize itself.
void unpack_luma(const uint8_t* yuy2, uint8_t* gray) {
    constexpr unsigned pixels=640*360;
#ifdef __ARM_NEON
    static_assert(pixels%16==0);
    for(unsigned i=0;i<pixels;i+=16) {
        const auto pair=vld2q_u8(yuy2+2*i);
        vst1q_u8(gray+i,pair.val[0]);
    }
#else
    for(unsigned i=0;i<pixels;++i) gray[i]=yuy2[2*i];
#endif
}
}
