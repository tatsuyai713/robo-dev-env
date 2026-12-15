// Bounded 1280x720 NV12 capture to 640x360 Annex B on stdout.
#include <s1/capture_h264.hpp>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <unistd.h>
#include <vector>

namespace {
void emit(const std::vector<std::uint8_t>& unit, bool hex) {
    if (hex) {
        constexpr char digits[] = "0123456789abcdef";
        char line[5 + 2 * 1024 + 1] = "H264 ";
        unsigned used = 5;
        auto flush_line = [&] {
            line[used++] = '\n';
            if (std::fwrite(line, 1, used, stdout) != used)
                throw std::runtime_error("H.264 hex write failed");
            used = 5;
        };
        for (const auto b : unit) {
            line[used++] = digits[b >> 4];
            line[used++] = digits[b & 15];
            if (used == sizeof(line) - 1) flush_line();
        }
        if (used > 5) flush_line();
    } else if (std::fwrite(unit.data(), 1, unit.size(), stdout) != unit.size()) {
        throw std::runtime_error("H.264 write failed");
    }
    if (std::fflush(stdout)) throw std::runtime_error("incomplete H.264 frame");
}
} // namespace

int main(int argc, char** argv) try {
    unsigned frames = 0;
    const bool hex = argc == 3 && std::strcmp(argv[2], "--hex") == 0;
    if (argc == 2 || hex) {
        for (const char* p = argv[1]; *p; ++p) {
            if (*p < '0' || *p > '9') { frames = 0; break; }
            frames = frames * 10 + unsigned(*p - '0');
            if (frames > 300) break;
        }
    }
    if (frames < 1 || frames > 300) {
        std::fprintf(stderr, "usage: %s FRAMES [--hex] (1..300)\n", argv[0]);
        return 2;
    }
    alarm(25);
    std::signal(SIGPIPE, SIG_IGN);
    s1::capture_h264(frames, [hex](const std::vector<std::uint8_t>& unit) {
        emit(unit, hex);
    });
    return 0;
} catch (const std::exception& error) {
    std::fprintf(stderr, "H.264: %s\n", error.what());
    return 1;
}
