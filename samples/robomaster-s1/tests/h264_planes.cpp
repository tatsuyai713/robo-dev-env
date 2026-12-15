// Host-only encoder regression test. Pipe stdout to ffprobe or ffmpeg.
#include <s1/h264.hpp>
#include <s1/nv12.hpp>
#include <cstring>
#include <algorithm>
#include <cstdio>
#include <stdexcept>

int main() {
    // Observed L1860 metadata: do not reinterpret 1920 as a packed stride.
    using Layout = s1::Nv12Layout;
    const char* issue = Layout::capture_error(1280, 720, 1920, 1382432);
    if (!issue || std::strcmp(issue, "stride_exceeds_sizeimage") != 0 ||
        Layout::required(1920) != 2073600 ||
        Layout::capture_error(1280, 720, 1920, 2073600) ||
        !Layout::capture_error(640, 720, 1280, 1382400) ||
        !Layout::capture_error(1280, 720, 0xffffffffu, 1382400))
        throw std::runtime_error("incorrect V4L2 layout classification");
    using Encoder = s1::H264Encoder;
    using Plane = Encoder::Plane;
    constexpr unsigned ys = 1920, uvs = 1344;
    constexpr unsigned width = Encoder::source_width, height = Encoder::source_height;
    std::vector<std::uint8_t> y(ys * (height - 1) + width, 255);
    std::vector<std::uint8_t> uv(uvs * (height / 2 - 1) + width, 255);
    std::vector<std::uint8_t> packed(width * height * 3 / 2);
    Plane luma{y.data(), y.size(), ys}, chroma{uv.data(), uv.size(), uvs};
    Encoder split, contiguous;
    auto reject = [&](Plane a, Plane b) {
        try { split.encode_planes(a, b, 0); }
        catch (const std::invalid_argument&) { return; }
        throw std::runtime_error("invalid plane accepted");
    };
    reject({nullptr, y.size(), ys}, chroma);
    reject({y.data(), y.size() - 1, ys}, chroma);
    reject(luma, {uv.data(), uv.size() - 1, uvs});
    reject(luma, {uv.data(), uv.size(), 1278});
    reject(luma, {uv.data(), uv.size(), 1281});
    for (unsigned i = 0; i < 30; ++i) {
        for (unsigned row = 0; row < height; ++row) {
            auto* src = y.data() + ys * row;
            std::fill_n(src, width, 16 + (row + i) % 220);
            std::copy_n(src, width, packed.data() + width * row);
        }
        for (unsigned row = 0; row < height / 2; ++row) {
            auto* src = uv.data() + uvs * row;
            for (unsigned x = 0; x < width; x += 2) {
                src[x] = 80 + row % 40;
                src[x + 1] = 180 - i;
            }
            std::copy_n(src, width, packed.data() + width * (height + row));
        }
        auto ms = i * 1000 / Encoder::fps;
        const auto unit = split.encode_planes(luma, chroma, ms);
        if (unit != contiguous.encode(packed.data(), packed.size(), width, ms))
            throw std::runtime_error("padded and packed H.264 units differ");
        if (std::fwrite(unit.data(), 1, unit.size(), stdout) != unit.size()) return 1;
    }
    return std::fflush(stdout) == 0 ? 0 : 1;
}
