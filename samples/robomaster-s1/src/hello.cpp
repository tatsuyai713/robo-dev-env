#include <cstdio>

int main() {
#if defined(__aarch64__)
    constexpr auto abi = "arm64-v8a";
#elif defined(__arm__) && __ARM_ARCH >= 7
    constexpr auto abi = "armeabi-v7a";
#else
    constexpr auto abi = "host";
#endif
    if (std::printf("Hello World!\nABI=%s pointer_bits=%zu\n", abi, 8 * sizeof(void*)) < 0)
        return 1;
    return std::fflush(stdout) == 0 ? 0 : 1;
}
