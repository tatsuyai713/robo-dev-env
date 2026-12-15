#pragma once
#include <cstdio>
#include <stdexcept>
namespace s1 {
// Kernel MemFree (not MemAvailable). No device files or vendor APIs required.
inline double free_memory_kib() {
    auto* in = std::fopen("/proc/meminfo", "r");
    if (!in) throw std::runtime_error("meminfo unavailable");
    char line[160];
    unsigned long kib = 0;
    while (std::fgets(line, sizeof(line), in)) {
        if (std::sscanf(line, "MemFree: %lu kB", &kib) == 1) {
            std::fclose(in);
            return static_cast<double>(kib);
        }
    }
    std::fclose(in);
    throw std::runtime_error("missing MemFree");
}
} // namespace s1
