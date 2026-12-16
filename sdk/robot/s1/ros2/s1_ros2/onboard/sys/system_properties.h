#pragma once
// Stand-in for Android's init properties while services.hpp is compiled for the SIM.
#include <cstring>
#define PROP_VALUE_MAX 92

// The states that the S1 Launcher leaves behind. They are fixed: the SIM runs no DJI service.
inline int __system_property_get(const char* name,char* value) {
    for(const char* stopped:{"dji_camera","dji_vision","dji_hdvt_cls"})
        if(!std::strcmp(name+sizeof("init.svc.")-1,stopped)) {
            std::strcpy(value,"stopped");
            return 7;
        }
    std::strcpy(value,"running");
    return 7;
}
