#include <s1/microphone.hpp>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <string>
#include <unistd.h>

namespace {
unsigned parse(const char* text, unsigned maximum) {
    unsigned n = 0;
    for (; *text; ++text) {
        if (*text < '0' || *text > '9') return 0;
        n = n * 10 + unsigned(*text - '0');
        if (n > maximum) return 0;
    }
    return n;
}
} // namespace

int main(int argc, char** argv) try {
    if (argc < 2 || argc > 3) return 2;
    const bool stream = !std::strcmp(argv[1], "--stream");
    const bool hex = stream || argc == 3;
    if (!stream && hex && std::strcmp(argv[2], "--hex")) return 2;
    constexpr unsigned blocks_per_second = 100; // 480 samples/channel at 48 kHz
    const unsigned blocks = stream
        ? blocks_per_second * (argc == 3 ? parse(argv[2], 600) : 2)
        : parse(argv[1], 1000);
    if (!blocks) return 2;
    alarm(stream ? blocks / blocks_per_second + 10 : 15);
    std::signal(SIGPIPE, SIG_IGN);
    s1::Microphone mic;
    s1::Microphone::Block block{};
    static_assert(sizeof(block) == 1920);
    std::string line;
    line.reserve(2 * sizeof(block) + 16);
    for (unsigned i = 0; i < blocks; ++i) {
        // The host can request shutdown in the unique session directory.
        if (stream && access("cancel", F_OK) == 0) return 1;
        mic.read(block);
        if (hex) {
            const auto* data = reinterpret_cast<const unsigned char*>(block.data());
            constexpr char digits[] = "0123456789abcdef";
            line = "PCM " + std::to_string(i) + " ";
            for (size_t j = 0; j < sizeof(block); ++j) {
                line += digits[data[j] >> 4];
                line += digits[data[j] & 15];
            }
            if (std::puts(line.c_str()) < 0 || std::fflush(stdout)) return 1;
        } else if (std::fwrite(block.data(), 1, sizeof(block), stdout) != sizeof(block)) {
            return 1;
        }
    }
    return std::fflush(stdout) != 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "%s\n", e.what());
    return 1;
}
