#pragma once
#include "internal_ipc.hpp"
#include "../cpu_placement.h"
#include <s1/input_state.hpp>
#include <s1/raw.hpp>
#include <s1/services.hpp>
#include <s1/system.hpp>
#include <sys/prctl.h>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif
#include <fcntl.h>
#include <cstring>
#include <fstream>

namespace s1::hardware {
#ifdef __ANDROID__
// Observe init only. Never take ownership of DJI services.
inline bool state(const char* name,const char* expected) {
    char value[PROP_VALUE_MAX]{};
    auto key=std::string("init.svc.")+name;
    return __system_property_get(key.c_str(),value)>0 && !strcmp(value,expected);
}
inline bool adb_ready() {
    if (!state("adbd","running")) return false;
    std::ifstream functions("/sys/class/android_usb/android0/functions");
    std::string value;
    return (functions >> value) && ("," + value + ",").find(",adb,") != std::string::npos;
}
inline bool prepare() {
    if (!adb_ready()) return false;
    for(int attempt=0;attempt<25;++attempt) {
        if(access("/data/sdk.disabled",F_OK)==0) return false;
        if(state("dji_camera","running") &&
           state("dji_vision","running") && state("dji_sw_uav","running") &&
           state("dji_hdvt_uav","running") && state("dji_sys","running") &&
           state("dji_monitor","running") && state("dji_network","running"))
            return true;
        sleep(1);
    }
    return false;
}

#endif
inline std::string read_only(Query op) {
    switch(op) {
    case Query::Identity:
        return "{\"version\":1,\"service\":\"s1_hw\",\"mask\":"+std::to_string(s1_current_cpus())+
               ",\"policy\":"+std::to_string(sched_getscheduler(0))+",\"uid\":"+std::to_string(geteuid())+"}";
    case Query::Services: return services_json();
    case Query::Inputs: return input_state_json();
    case Query::Raw: return raw_json();
    case Query::System: return system_json();
    default: return {};
    }
}
inline int channel=-1;
inline std::string request(Query op) {
    static std::mutex guard;
    std::lock_guard<std::mutex> lock(guard);
    return ipc::query(channel,op);
}
inline bool start(int camera,int mic) {
    int pair[2];
    if(socketpair(AF_UNIX,SOCK_SEQPACKET,0,pair)) return false;
    pid_t pid=fork();
    if(!pid) {
        close(pair[0]); close(camera); close(mic);
        prctl(PR_SET_NAME,"s1_hw_query",0,0,0);
#ifdef S1_HW_CPU4
        // Optional placement of the read-only telemetry helper only.
        s1_place_current(S1_DEFAULT_HW_CPU);
#endif
        ipc::dispatch(pair[1],read_only);
        _exit(0);
    }
    close(pair[1]);
    if(pid<0) { close(pair[0]); return false; }
    channel=pair[0];
    return fcntl(channel,F_SETFD,FD_CLOEXEC)==0;
}
}
