#pragma once
#include <cstddef>

namespace s1 {
// A single caller-supplied memory record. Offsets and pitches must come from
// the producer. Never derive a smaller pitch from sizeimage on a mismatch.
struct Nv12Layout {
    static constexpr unsigned width = 1280, height = 720;
    static constexpr unsigned max_bytes = 16u << 20;
    std::size_t bytes, y_offset;
    unsigned y_stride;
    std::size_t uv_offset;
    unsigned uv_stride;

    static constexpr bool valid_stride(unsigned n) {
        return n >= width && n <= 8192 && !(n & 1);
    }
    static constexpr std::size_t required(unsigned stride) {
        return valid_stride(stride) ? std::size_t(stride) * (height + height / 2) : 0;
    }
    // Require distinct, complete planes; padding after the final visible row
    // is optional. Subtract only after checking offsets to avoid wrap on ARM.
    const char* error() const {
        if (!bytes || bytes > max_bytes) return "invalid_frame_size";
        if (!valid_stride(y_stride) || !valid_stride(uv_stride)) return "invalid_stride";
        if (y_offset >= uv_offset || uv_offset >= bytes) return "invalid_offsets";
        if (uv_offset - y_offset < y_stride * (height - 1) + width) return "short_luma";
        if (bytes - uv_offset < uv_stride * (height / 2 - 1) + width) return "short_chroma";
        return nullptr;
    }

    // More restrictive contract for single-plane V4L2 capture. Check this
    // before requesting or mapping any buffers.
    static const char* capture_error(unsigned w, unsigned h, unsigned stride, unsigned size) {
        if (w != width || h != height) return "unsupported_dimensions";
        if (!valid_stride(stride)) return "invalid_stride";
        if (size < required(stride)) return "stride_exceeds_sizeimage";
        if (size > max_bytes) return "invalid_frame_size";
        return nullptr;
    }
};
} // namespace s1
