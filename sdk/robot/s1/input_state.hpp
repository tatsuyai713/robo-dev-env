#pragma once
#include <array>
#include <mutex>
#include <utility>
#include <cerrno>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <linux/input.h>
#include <string>
#include <sys/ioctl.h>
#include <unistd.h>

namespace s1 {
namespace input_detail {
struct Fd {
    int fd;
    ~Fd() { if (fd >= 0) close(fd); }
};

inline int query(int fd, unsigned long request, void* dst) {
    int rc;
    do { rc = ioctl(fd, request, dst); } while (rc < 0 && errno == EINTR);
    return rc;
}

inline std::string result(const std::string& path, const std::string& value,
                          const std::string& reason = {}) {
    return "{\"source\":\"" + path + "\",\"value\":" + (reason.empty() ? value : "null") +
           ",\"reason\":" + (reason.empty() ? "null" : "\"" + reason + "\"") + "}";
}

// Linux evdev bitmaps, little-endian ARM32. Read only the instantaneous state,
// without dequeuing input events or changing exclusive ownership.
template<unsigned Type, unsigned Max>
inline std::string state(int fd, const std::string& path) {
    std::array<unsigned char, Max / 8 + 1> caps{}, active{};
    const int n = query(fd, EVIOCGBIT(Type, caps.size()), caps.data());
    if (n < 0) return result(path, "", "EVIOCGBIT");
    const int m = query(fd, Type == EV_KEY ? EVIOCGKEY(active.size()) : EVIOCGSW(active.size()),
                        active.data());
    if (m < 0) return result(path, "", Type == EV_KEY ? "EVIOCGKEY" : "EVIOCGSW");
    std::string json = "{";
    for (unsigned code = 0; code <= Max; ++code) {
        const unsigned byte = code / 8, mask = 1u << (code % 8);
        if (byte >= static_cast<unsigned>(n) || !(caps[byte] & mask)) continue;
        if (byte >= static_cast<unsigned>(m)) return result(path, "", "short_state");
        if (json.size() > 1) json += ',';
        json += "\"" + std::to_string(code) + "\":";
        json += (active[byte] & mask) ? "true" : "false";
    }
    if (json.size() == 1) return result(path, "", "no_supported_codes");
    return result(path, json + "}");
}

// Keep only the two validated evdev handles. Opening and closing them
// on every cycle can block on kernel driver teardown.
class Reader {
    Fd gpio{-1}, audio{-1};
    std::string gpio_path, audio_path;
    std::mutex mutex;
    template<unsigned Type, unsigned Max>
    static std::string sample(Fd& handle, const std::string& path) {
        if (handle.fd<0) return {};
        auto value = state<Type,Max>(handle.fd,path);
        if (value.find("\"value\":null") != std::string::npos)
            close(std::exchange(handle.fd,-1));
        return value;
    }
public:
    std::string snapshot() {
        std::lock_guard<std::mutex> guard(mutex);
        const std::string root = "/dev/input";
        auto keys=sample<EV_KEY,KEY_MAX>(gpio,gpio_path);
        auto headset=sample<EV_SW,SW_MAX>(audio,audio_path);
        std::string reason = "not_found";
        if (keys.empty() || headset.empty()) {
            DIR* dir = opendir(root.c_str());
            if (!dir) {
                reason = (errno == EACCES || errno == EPERM) ? "permission_denied" : "input_dir_unavailable";
            } else {
                while (keys.empty() || headset.empty()) {
                    errno = 0;
                    auto* entry = readdir(dir);
                    if (!entry) {
                        if (errno) reason = "readdir_failed";
                        break;
                    }
                    std::string basename(entry->d_name);
                    if (basename.compare(0, 5, "event") || basename.size() <= 5 ||
                        basename.find_first_not_of("0123456789", 5) != std::string::npos) continue;
                    const auto path = root + "/" + basename;
                    Fd file{open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW)};
                    if (file.fd < 0) {
                        reason = (errno == EACCES || errno == EPERM) ? "permission_denied" : "open_failed";
                        continue;
                    }
                    char name[128]{};
                    if (query(file.fd, EVIOCGNAME(sizeof(name) - 1), name) < 0) {
                        reason = "EVIOCGNAME";
                        continue;
                    }
                    if (keys.empty() && std::strcmp(name, "comip-gpio-keys") == 0) {
                        gpio_path=path;
                        gpio.fd=std::exchange(file.fd,-1);
                        keys=sample<EV_KEY,KEY_MAX>(gpio,gpio_path);
                    }
                    if (headset.empty() && std::strcmp(name, "comip_snd_soc Headset") == 0) {
                        audio_path=path;
                        audio.fd=std::exchange(file.fd,-1);
                        headset=sample<EV_SW,SW_MAX>(audio,audio_path);
                    }
                }
                closedir(dir);
            }
        }
        if (keys.empty()) keys = result(root, "", reason);
        if (headset.empty()) headset = result(root, "", reason);
        return "{\"comip-gpio-keys\":" + keys + ",\"comip_snd_soc Headset\":" + headset + "}";
    }
};
} // namespace input_detail

inline std::string input_state_json() {
    static input_detail::Reader reader;
    return reader.snapshot();
}
} // namespace s1
