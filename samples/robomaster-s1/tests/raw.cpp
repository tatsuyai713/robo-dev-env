#include <s1/system.hpp>
#include <s1/raw.hpp>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <stdexcept>

int main() {
    namespace fs = std::filesystem;
    char tmp[] = "/tmp/s1-raw-XXXXXX";
    if (!mkdtemp(tmp)) return 1;
    struct Cleanup {
        fs::path root;
        ~Cleanup() { fs::remove_all(root); }
    } cleanup{tmp};
    auto put = [&](const std::string& path, const std::string& data) {
        auto file = cleanup.root / path;
        fs::create_directories(file.parent_path());
        if (!(std::ofstream(file) << data)) throw std::runtime_error(path);
    };
    auto check = [](const std::string& json, const std::string& key) {
        if (json.find(key) == std::string::npos) throw std::runtime_error("missing " + key);
    };
    s1::system_detail::Reader reader;
    auto stamp = std::chrono::steady_clock::time_point{};
    auto system_sample = [&]{ return reader.sample((cleanup.root/"proc").string(),stamp); };
    auto frequency = [&](int core,const std::string& value) {
        put("sys/devices/system/cpu/cpu"+std::to_string(core)+"/cpufreq/scaling_cur_freq",value);
    };
    frequency(0,"800000\n");
    frequency(1,"500000\n"); // offline even though the sysfs entry exists
    frequency(4,"1200000\n");
    put("proc/meminfo","MemTotal: 100 kB\nMemFree: -1 kB\nCached: 22 kB\nBuffers: 5 kB\n");
    put("proc/net/dev"," wlan0: 4294967297 2 3 4 0 0 0 0 9 10 11 12 0 0 0 0\n");
    put("proc/stat","cpu 10 0 0 10 0 0 0 0\ncpu4 2 0 0 3 0 0 0 0\ncpu0 1 0 0 1 0 0 0 0\n");
    const auto first = system_sample();
    check(first,R"("cpu_core_freq_khz":[800000,null,null,null,1200000])");
    frequency(0,"600000\n");
    frequency(4,"-1\n");
    stamp += std::chrono::milliseconds(999);
    for (auto key : {R"("cpu_busy_pct":null)",R"("mem_free_kib":null)",R"("mem_available_kib":null)",
                     R"("mem_total_kib":100)",R"("mem_cached_kib":22)",R"("mem_buffers_kib":5)",
                     R"("wlan0_rx_bytes":4294967297)",R"("wlan0_rx_dropped":4)",R"("wlan0_tx_errors":11)"})
        check(first,key);
    put("proc/stat","cpu 15 0 0 15 0 0 0 0\ncpu0 1 0 0 3 0 0 0 0\ncpu4 5 0 0 4 0 0 0 0\ncpu40 0 0 0 0 0 0 0 0\n");
    const auto second = system_sample();
    check(second,R"("cpu_busy_pct":50)");
    check(second,R"("cpu_core_freq_khz":[800000,null,null,null,1200000])");
    stamp += std::chrono::milliseconds(1);
    check(system_sample(),R"("cpu_core_freq_khz":[600000,null,null,null,null])");
    check(second,R"("cpu_core_busy_pct":[0,null,null,null,75])");
    put("proc/stat","cpu 14 0 5 16 0 0 0 0\n");
    const auto offline = system_sample();
    check(offline,R"("cpu_busy_pct":null)");
    check(offline,R"("cpu_core_freq_khz":[null,null,null,null,null])");
    put("proc/net/dev"," wlan0: -1 18446744073709551616 3 4\n");
    const auto invalid = system_sample();
    for(auto key : {R"("wlan0_rx_bytes":null)",R"("wlan0_rx_packets":null)",
                    R"("wlan0_rx_errors":3)",R"("wlan0_tx_bytes":null)"}) check(invalid,key);
    auto sample = [&]{
        const auto json = s1::raw_detail::sample(tmp);
        std::cout << json << '\n';
        return json;
    };
    check(sample(), R"("value":null,"reason":"missing")");
    put("proc/driver/comip-thermal",
        "record of max temperature is 62,\t\trecord of min temperature is 60, \t\tlast is 62 feedback enable is 0\n"
        "last is 99\n");
    put("proc/net/wireless", "header\n wlan0: 0000   70. -44. -92. 0 0 0 0 0 1\n");
    put("proc/stat", "cpu  1234567890123 2 3 4 5 6 7 8 9 10\ncpu0 0 0 0 0\n");
    put("sys/class/power_supply/BAT0/type", "Battery\n");
    put("sys/class/power_supply/BAT0/current_now", "-121000\n");
    put("sys/class/power_supply/BAT0/charge_now", "3100000\n");
    put("sys/bus/iio/devices/iio:device1/in_accel_y_raw", "-170\n");
    put("sys/bus/iio/devices/iio:device1/in_anglvel_z_raw", "535\n");
    put("proc/tty/driver/comip-serial","0: tx:1 rx:2\n3: uart:uart3 tx:3123456789 rx:987654321 RTS|DTR\n");
    check(sample(),R"("tx":3123456789,"rx":987654321)");
    put("proc/tty/driver/comip-serial","3: tx:-12 rx:13\n");
    check(sample(),R"("unit":"bytes","value":null,"reason":"invalid")");
    const auto data = sample();
    for (const auto key : {R"("mono_ns":)", R"("max":62,"min":60,"last":62)",
                           R"("level":-44)", R"("user":1234567890123)", R"("guest_nice":10)",
                           R"("unit":"uA","value":-121000)", R"("unit":"uAh","value":3100000)",
                           R"("unit":"counts","value":-170)", R"("unit":"counts","value":535)",
                           R"("unit":"uV","value":null)"}) check(data, key);
    put("proc/net/wireless", " wlan1: 0000 1 2 3\n");
    put("proc/stat", "cpu 1 -2 3 4\n");
    put("proc/driver/comip-thermal", "bad\nrecord of max temperature is 62\n");
    put("sys/class/power_supply/BAT0/type", "USB\n");
    const auto errors = sample();
    check(errors, R"("reason":"no_wlan0")");
    check(errors, R"("reason":"no_battery")");
    check(errors, R"("unit":"USER_HZ_ticks","value":null,"reason":"invalid")");
    check(errors, R"("unit":"driver_raw","value":null,"reason":"invalid")");
}
