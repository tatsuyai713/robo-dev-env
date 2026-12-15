#pragma once
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <dirent.h>
#include <fstream>
#include <fcntl.h>
#include <unistd.h>
#include <locale>
#include <sstream>
#include <string>
#include <vector>

namespace s1 {
namespace raw_detail {
using Text = std::string;

// Sources and keys use only fixed strings and validated sysfs basenames.
// The value argument is generated JSON, never verbatim device text.
inline Text record(const Text& path, const Text& unit, const Text& value, const Text& error) {
    return "{\"source\":\"" + path + "\",\"unit\":\"" + unit + "\",\"value\":" +
           (error.empty() ? value : "null") + ",\"reason\":" +
           (error.empty() ? "null" : "\"" + error + "\"") + "}";
}

inline Text failure(int err) {
    if (err == ENOENT || err == ENOTDIR) return "missing";
    if (err == EACCES || err == EPERM) return "permission_denied";
    return "read_error";
}

inline bool integer(const Text& token, long long& value) {
    std::istringstream input(token);
    input.imbue(std::locale::classic());
    return (input >> value) && input.eof();
}

inline Text first(const Text& path, Text& line) {
    std::ifstream file(path);
    if (!file) return failure(errno);
    if (!std::getline(file, line)) return file.bad() ? "read_error" : "empty";
    return {};
}

inline Text thermal(const Text& root) {
    const Text path = "/proc/driver/comip-thermal";
    Text line;
    auto error = first(root + path, line);
    long long values[3]{};
    auto pos = Text::size_type{0};
    if (error.empty()) {
        int i = 0;
        for (const Text marker : {"record of max temperature is ", "record of min temperature is ",
                                  "last is "}) {
            pos = line.find(marker, pos);
            if (pos == Text::npos) { error = "invalid"; break; }
            pos += marker.size();
            const auto end = line.find_first_of(", \t\r", pos);
            if (!integer(line.substr(pos, end - pos), values[i++])) { error = "invalid"; break; }
        }
    }
    // comip-thermal is a vendor-specific interface, with no scale in this line.
    return record(path, "driver_raw", "{\"max\":" + std::to_string(values[0]) +
                  ",\"min\":" + std::to_string(values[1]) + ",\"last\":" +
                  std::to_string(values[2]) + "}", error);
}

inline Text cpu(const Text& root) {
    const Text path = "/proc/stat";
    Text line, token, data = "{";
    auto error = first(root + path, line);
    if (error.empty()) {
        std::istringstream input(line);
        input.imbue(std::locale::classic());
        if (!(input >> token) || token != "cpu") error = "invalid";
        int n = 0;
        for (const Text key : {"user","nice","system","idle","iowait","irq","softirq","steal",
                               "guest","guest_nice"}) {
            if (!(input >> token)) break;
            long long ticks;
            if (!integer(token, ticks) || ticks < 0) { error = "invalid"; break; }
            if (n++) data += ',';
            data += "\"" + key + "\":" + std::to_string(ticks);
        }
        if (n < 4) error = "invalid";
    }
    return record(path, "USER_HZ_ticks", data + "}", error);
}

inline Text wireless(const Text& root) {
    const Text path = "/proc/net/wireless";
    std::ifstream file(root + path);
    if (!file) return record(path, "driver_raw", "", failure(errno));
    Text line;
    while (std::getline(file, line)) {
        std::istringstream input(line);
        input.imbue(std::locale::classic());
        Text iface, status, token;
        if (!(input >> iface) || iface != "wlan0:") continue;
        if (!(input >> status) || status.size() != 4 ||
            status.find_first_not_of("0123456789abcdefABCDEF") != Text::npos)
            return record(path, "driver_raw", "", "invalid");
        Text data = "{\"status_hex\":\"" + status + "\"";
        for (const Text key : {"link","level","noise","discard_nwid","discard_crypt","discard_frag",
                               "discard_retry","discard_misc","missed_beacon"}) {
            if (!(input >> token)) return record(path, "driver_raw", "", "invalid");
            // A trailing dot is the kernel's updated flag, not a decimal fraction.
            if (token.back() == '.') token.pop_back();
            long long value;
            if (!integer(token, value)) return record(path, "driver_raw", "", "invalid");
            data += ",\"" + key + "\":" + std::to_string(value);
        }
        return record(path, "driver_raw", data + "}", "");
    }
    return record(path, "driver_raw", "", file.bad() ? "read_error" : "no_wlan0");
}

inline Text scalar(const Text& root, const Text& path, const Text& unit) {
    Text line;
    auto error = first(root + path, line);
    long long value = 0;
    if (error.empty() && !integer(line, value)) error = "invalid";
    return record(path, unit, std::to_string(value), error);
}

inline Text devices(const Text& root, bool battery) {
    const Text path = battery ? "/sys/class/power_supply" : "/sys/bus/iio/devices";
    DIR* directory = opendir((root + path).c_str());
    if (!directory) return record(path, "per_channel", "", failure(errno));
    std::vector<Text> names;
    while (auto* entry = readdir(directory)) {
        Text name(entry->d_name);
        if (name.empty() || name[0] == '.' || name.find_first_not_of(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.:-") != Text::npos) continue;
        if (battery) {
            Text type;
            if (first(root + path + "/" + name + "/type", type).empty()) {
                if (type != "Battery") continue;
            } else if (name != "battery" && name != "Battery") continue;
        } else if (name.compare(0, 10, "iio:device") != 0 || name.size() == 10 ||
                   name.find_first_not_of("0123456789", 10) != Text::npos) continue;
        names.push_back(name);
    }
    closedir(directory);
    if (names.empty()) return record(path, "per_channel", "", battery ? "no_battery" : "no_iio");
    std::sort(names.begin(), names.end());
    Text data = "{";
    for (const auto& name : names) {
        const Text base = path + "/" + name + "/";
        if (data.size() > 1) data += ',';
        data += "\"" + name + "\":{";
        auto channel = [&](const Text& key, const Text& unit) {
            if (data.back() != '{') data += ',';
            data += "\"" + key + "\":" + scalar(root, base + key, unit);
        };
        if (battery) {
            channel("voltage_now", "uV");
            channel("current_now", "uA");
            channel("charge_now", "uAh");
            channel("capacity", "percent");
        } else {
            for (const Text sensor : {"accel", "anglvel"})
                for (const char axis : {'x','y','z'}) channel("in_" + sensor + "_" + axis + "_raw", "counts");
        }
        data += '}';
    }
    return record(path, "per_channel", data + "}", "");
}

// Read kernel counters only. A second reader on ttyS3 would consume HDVT bytes.
inline Text uart3(const Text& root) {
    const Text path="/proc/tty/driver/comip-serial";
    std::ifstream input(root+path);
    if(!input) return record(path,"bytes","",failure(errno));
    Text line;
    while(std::getline(input,line)) {
        std::istringstream words(line);
        Text word;
        if(!(words>>word) || word!="3:") continue;
        long long tx=-1, rx=-1;
        while(words>>word) {
            if(word.compare(0,3,"tx:")==0 && !integer(word.substr(3),tx)) { tx=-1; break; }
            if(word.compare(0,3,"rx:")==0 && !integer(word.substr(3),rx)) { rx=-1; break; }
        }
        if(tx<0 || rx<0) return record(path,"bytes","","invalid");
        return record(path,"bytes","{\"tx\":"+std::to_string(tx)+",\"rx\":"+std::to_string(rx)+"}","");
    }
    return record(path,"bytes","","no_uart3");
}

inline Text sample(const Text& root) {
    using namespace std::chrono;
    const auto stamp = duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
    return "{\"mono_ns\":" + std::to_string(stamp) + ",\"thermal\":" + thermal(root) + R"(,"uart3":)" + uart3(root) +
           ",\"wlan0\":" + wireless(root) + ",\"cpu\":" + cpu(root) +
           ",\"battery\":" + devices(root, true) + ",\"iio\":" + devices(root, false) + "}";
}
} // namespace raw_detail

inline std::string raw_json() { return raw_detail::sample(""); }
} // namespace s1
