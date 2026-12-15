#pragma once

#include <array>
#include <chrono>
#include <string_view>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <limits>
#include <locale>
#include <mutex>
#include <optional>
#include <sstream>
#include <string>

namespace s1 {
namespace system_detail {
using Count = std::uint64_t;

inline std::optional<double> first_number(std::istream& in) {
    double v;
    if (in >> v && std::isfinite(v) && v >= 0) return v;
    return std::nullopt;
}

// Parse a single /proc field without locale or per-line stream allocation.
inline std::optional<Count> counter(std::string_view& row) {
    const auto first = row.find_first_not_of(" \t");
    if (first == row.npos) return {};
    row.remove_prefix(first);
    const auto end = row.find_first_of(" \t");
    const auto token = row.substr(0, end);
    row.remove_prefix(token.size());
    Count value = 0;
    for (char c : token) {
        if (c < '0' || c > '9') return {};
        const unsigned digit = c - '0';
        if (value > (std::numeric_limits<Count>::max() - digit) / 10) return {};
        value = value * 10 + digit;
    }
    return value;
}

struct CpuTicks {
    std::array<Count,8> counts{};
    Count total = 0;
    Count idle = 0;
};

inline std::optional<CpuTicks> parse_ticks(std::string_view row) {
    CpuTicks current;
    // user and nice already include guest time.
    for (auto& v : current.counts) {
        auto n = counter(row);
        if (!n || *n > std::numeric_limits<Count>::max()-current.total) return {};
        v = *n;
        current.total += v;
    }
    current.idle = current.counts[3] + current.counts[4];
    return current;
}

inline std::optional<double> percent(const std::optional<CpuTicks>& current,
                                     const std::optional<CpuTicks>& previous) {
    if (!current || !previous || current->total <= previous->total) return {};
    for (size_t i=0; i<current->counts.size(); ++i)
        if (current->counts[i]<previous->counts[i]) return {};
    const auto total = current->total - previous->total;
    const auto idle = current->idle - previous->idle;
    return 100.0 * (total - idle) / total;
}

// L1860 has five logical CPUs. Keep absent CPUs in their original slots.
using Snapshot = std::array<std::optional<CpuTicks>,6>;
inline Snapshot snapshot(std::istream& in) {
    Snapshot data{};
    std::string line;
    while (std::getline(in,line) && line.compare(0,3,"cpu")==0) {
        std::string_view row(line);
        row.remove_prefix(3);
        size_t slot = 0;
        if (!row.empty() && row.front()>='0' && row.front()<='4') {
            slot = 1 + row.front()-'0';
            row.remove_prefix(1);
        }
        if (!row.empty() && (row.front()==' ' || row.front()=='\t'))
            data[slot] = parse_ticks(row);
    }
    return data;
}

class Reader {
    using Clock = std::chrono::steady_clock;
    Snapshot previous{};
    std::array<std::optional<Count>,5> khz{};
    std::optional<Clock::time_point> next_frequency_read;
    std::string frequency_source;

    // /proc/stat omits offline cores. Expire them immediately, even between
    // sysfs refreshes, so a hotplug never resurrects a stale frequency.
    void update_frequencies(const std::string& proc, const Snapshot& current, Clock::time_point now) {
        const bool refresh = !next_frequency_read || now>=*next_frequency_read ||
                             frequency_source!=proc;
        if (refresh) {
            next_frequency_read = now + std::chrono::seconds(1);
            frequency_source = proc;
        }
        for (size_t i=0;i<khz.size();++i) {
            if (!current[i+1]) { khz[i].reset(); continue; }
            if (!refresh) continue;
            khz[i].reset();
            std::ifstream file(proc + "/../sys/devices/system/cpu/cpu" +
                               std::to_string(i) + "/cpufreq/scaling_cur_freq");
            std::string line;
            if (!std::getline(file,line)) continue;
            std::string_view row(line);
            const auto value = counter(row);
            if (value && *value && row.find_first_not_of(" \t")==row.npos) khz[i]=value;
        }
    }
    std::mutex lock;
public:
    std::string sample(const std::string& proc, Clock::time_point now=Clock::now()) {
        std::lock_guard<std::mutex> guard(lock);
        std::ifstream mem(proc + "/meminfo"), uptime(proc + "/uptime"), load(proc + "/loadavg"),
                      cpu(proc + "/stat"), net(proc + "/net/dev");
        uptime.imbue(std::locale::classic());
        load.imbue(std::locale::classic());
        std::optional<Count> free, available, total_mem, buffers, cached;
        std::array<std::optional<Count>,12> wifi{};
        std::string line;
        while (std::getline(mem,line)) {
            std::string_view row(line);
            const auto colon = row.find(':');
            if (colon == row.npos) continue;
            const auto key = row.substr(0,colon);
            auto dest = key=="MemFree" ? &free : key=="MemAvailable" ? &available :
                        key=="MemTotal" ? &total_mem : key=="Buffers" ? &buffers :
                        key=="Cached" ? &cached : nullptr;
            if (!dest) continue;
            row.remove_prefix(colon+1);
            auto value = counter(row);
            const auto unit = row.find_first_not_of(" \t");
            if (unit!=row.npos && row.substr(unit)=="kB") *dest = value;
            if (free && available && total_mem && buffers && cached) break;
        }
        while (std::getline(net,line)) {
            const auto start = line.find_first_not_of(" \t");
            if (start==line.npos || line.compare(start,6,"wlan0:")) continue;
            std::string_view row(line);
            row.remove_prefix(start+6);
            for (auto& v : wifi) v = counter(row);
            break;
        }
        const auto current = snapshot(cpu);
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out << std::setprecision(12);
        const auto field = [&](const char* key, const auto& value) {
            out << '"' << key << "\":";
            if (value) out << *value;
            else out << "null";
        };
        out << '{';
        field("uptime_s", first_number(uptime));
        out << ','; field("mem_available_kib", available);
        out << ','; field("mem_free_kib", free);
        out << ','; field("load_1m", first_number(load));
        out << ','; field("cpu_busy_pct", percent(current[0],previous[0]));
        out << R"(,"cpu_core_busy_pct":[)";
        for (size_t i=1; i<current.size(); ++i) {
            if (i>1) out << ',';
            const auto busy = percent(current[i],previous[i]);
            if (busy) out << *busy;
            else out << "null";
        }
        out << ']';
        update_frequencies(proc,current,now);
        out << R"(,"cpu_core_freq_khz":[)";
        for (size_t i=0; i<khz.size(); ++i) {
            if (i) out << ',';
            if (khz[i]) out << *khz[i];
            else out << "null";
        }
        out << ']';
        previous = current;
        out << ','; field("wlan0_rx_bytes", wifi[0]);
        out << ','; field("wlan0_tx_bytes", wifi[8]);
        out << ','; field("mem_total_kib", total_mem);
        out << ','; field("mem_buffers_kib", buffers);
        out << ','; field("mem_cached_kib", cached);
        out << ','; field("wlan0_rx_packets", wifi[1]);
        out << ','; field("wlan0_rx_errors", wifi[2]);
        out << ','; field("wlan0_rx_dropped", wifi[3]);
        out << ','; field("wlan0_tx_packets", wifi[9]);
        out << ','; field("wlan0_tx_errors", wifi[10]);
        out << ','; field("wlan0_tx_dropped", wifi[11]);
        out << '}';
        return out.str();
    }
};
} // namespace system_detail

// Busy percentage spans consecutive calls. First sample, unavailable counters
// and reset intervals are null; load_1m is the kernel's unnormalized load.
inline std::string system_json() {
    static system_detail::Reader reader;
    return reader.sample("/proc");
}
} // namespace s1
