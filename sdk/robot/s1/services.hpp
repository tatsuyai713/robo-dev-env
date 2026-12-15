#pragma once
#include <string>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

namespace s1 {
// Snapshot of the init.svc properties observed on the L1860. An absent
// property is omitted, so it cannot be mistaken for a stopped service.
inline std::string services_json() {
    std::string json = "{";
#ifdef __ANDROID__
    constexpr const char* names[] = {
        "dji_blackbox", "dji_camera", "dji_hdvt_cls", "dji_hdvt_uav",
        "dji_monitor", "dji_network", "dji_scratch", "dji_sw_uav",
        "dji_sys", "dji_vision"
    };
    for (const auto* name : names) {
        char value[PROP_VALUE_MAX]{};
        const auto key = std::string("init.svc.") + name;
        if (__system_property_get(key.c_str(), value) <= 0) continue;
        std::string state(value);
        if (state != "running" && state != "stopped" &&
            state != "stopping" && state != "restarting") state = "unknown";
        if (json.size() > 1) json += ',';
        json += '"';
        json += name;
        json += "\":\"";
        json += state;
        json += '"';
    }
#endif
    json += '}';
    return json;
}
} // namespace s1
