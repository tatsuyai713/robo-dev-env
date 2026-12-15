#include <s1/video_pattern.hpp>
#include <s1/h264.hpp>
#include <s1/nv12_layout.hpp>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <exception>
#include <signal.h>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

namespace {
constexpr unsigned width = 1280, height = 720, fps = 15;
constexpr std::size_t luma_size = width * height;
constexpr std::size_t frame_size = luma_size + luma_size / 2;

unsigned field(const char* arg) {
    if (!*arg) throw std::invalid_argument("missing NV12 layout field");
    unsigned value = 0;
    for (; *arg; ++arg) {
        if (*arg < '0' || *arg > '9') throw std::invalid_argument("non-numeric NV12 layout field");
        value = value * 10 + static_cast<unsigned>(*arg - '0');
        if (value > s1::Nv12Layout::max_bytes) throw std::invalid_argument("NV12 layout field too large");
    }
    return value;
}

int usage() {
    std::fprintf(stderr, "Usage: s1_encode FRAMES --pattern|--pattern-hex|--stdin|--stdin-hex|--stdin30-hex (1..300 output frames)\n");
    std::fprintf(stderr, "       s1_encode FRAMES --nv12-layout FRAME_BYTES Y_OFFSET Y_STRIDE UV_OFFSET UV_STRIDE\n");
    return 2;
}
} // namespace

int main(int argc, char** argv) try {
    const bool explicit_layout = argc == 8 && std::strcmp(argv[2], "--nv12-layout") == 0;
    if (!explicit_layout && argc != 3) return usage();
    s1::Nv12Layout layout{frame_size, 0, width, luma_size, width};
    if (explicit_layout) {
        layout = {field(argv[3]), field(argv[4]), field(argv[5]), field(argv[6]), field(argv[7])};
        if (const auto* issue = layout.error()) throw std::invalid_argument(issue);
    }
    const bool pattern_hex = std::strcmp(argv[2], "--pattern-hex") == 0;
    const bool halve = std::strcmp(argv[2], "--stdin30-hex") == 0;
    const bool hex = pattern_hex || halve || std::strcmp(argv[2], "--stdin-hex") == 0;
    const bool generate = pattern_hex || std::strcmp(argv[2], "--pattern") == 0;
    if (!generate && !hex && !explicit_layout && std::strcmp(argv[2], "--stdin") != 0) return usage();
    unsigned frames = 0;
    for (const char* p = argv[1]; *p; ++p) {
        if (*p < '0' || *p > '9') return usage();
        frames = frames * 10 + static_cast<unsigned>(*p - '0');
        if (frames > 300) return usage();
    }
    if (!frames) return usage();
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR || signal(SIGALRM, SIG_DFL) == SIG_ERR) {
        std::perror("signal");
        return 1;
    }
    alarm(hex && !generate ? 30 + frames / 4 : 30);
    std::vector<std::uint8_t> frame(layout.bytes);
    s1::H264Encoder encoder;
    const auto start = std::chrono::steady_clock::now();
    const unsigned step = halve ? 2 : 1;
    for (unsigned input = 0; input < frames * step; ++input) {
        const unsigned i = input / step;
        const std::int64_t ms = i * 1000LL / fps;
        if (generate) {
            std::this_thread::sleep_until(start + std::chrono::milliseconds(ms));
            s1::video_pattern(frame.data(), i);
        } else {
            const auto bytes = std::fread(frame.data(), 1, frame.size(), stdin);
            if (bytes != frame.size()) {
                std::fprintf(stderr, "%s at frame %u: %zu/%zu bytes\n",
                             std::ferror(stdin) ? "NV12 input error" : "Unexpected EOF",
                             input, bytes, frame.size());
                return 1;
            }
        }
        // Drain every odd input, including the final one, before emitting END.
        if (input % step != 0) continue;
        const auto packet = encoder.encode_planes(
            {frame.data() + layout.y_offset, layout.uv_offset - layout.y_offset, layout.y_stride},
            {frame.data() + layout.uv_offset, layout.bytes - layout.uv_offset, layout.uv_stride}, ms);
        std::string line;
        const void* data = packet.data();
        std::size_t size = packet.size();
        if (hex) {
            constexpr char digits[] = "0123456789abcdef";
            line = "FRAME " + std::to_string(i) + " ";
            line.reserve(line.size() + packet.size() * 2 + 1);
            for (auto byte : packet) {
                line += digits[byte >> 4];
                line += digits[byte & 15];
            }
            line += '\n';
            data = line.data();
            size = line.size();
        }
        if ((size && std::fwrite(data, 1, size, stdout) != size) || std::fflush(stdout) != 0) {
            std::perror("H.264 output");
            return 1;
        }
    }
    if (hex && (std::printf("END %u\n", frames) < 0 || std::fflush(stdout) != 0)) {
        std::perror("H.264 output");
        return 1;
    }
    return 0;
} catch (const std::exception& error) {
    std::fprintf(stderr, "s1_encode: %s\n", error.what());
    return 1;
}
