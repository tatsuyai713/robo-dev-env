#pragma once
#include <unistd.h>
#include <sys/socket.h>
#include <sys/prctl.h>
#include <poll.h>
#include <cerrno>

namespace s1::guard {
// Fixed local policy. There is no service name or action supplied by a client.
template<class Init>
bool supervise(Init& init) {
    constexpr const char* targets[] = {"dji_vision", "dji_camera"};
    unsigned changed = 0;
    bool ready = true;
    for(auto name : targets) {
        if(!init.adb_ready() || !init.enabled() || !init.state(name,"running") || !init.stop(name)) {
            ready = false;
            break;
        }
        ++changed;
        if(!init.wait(name,"stopped")) {
            ready = false;
            break;
        }
    }
    ready = ready && init.adb_ready() && init.enabled() && init.state("dji_vision","stopped") &&
            init.state("dji_camera","stopped");
    if(ready) init.watch();
    bool restored = true;
    while(changed) {
        auto name = targets[--changed];
        // A stop can complete after the readiness deadline. Always request start.
        bool ok = false;
        for(int i=0; i<3 && !ok; ++i)
            ok = init.start(name) && init.wait(name,"running");
        if(!ok) restored = false;
    }
    return ready && restored;
}

#ifdef __ANDROID__
struct AndroidInit {
    pid_t parent;
    int channel;
    bool state(const char* name,const char* expected) {
        return s1::hardware::state(name,expected);
    }
    bool adb_ready() { return s1::hardware::adb_ready(); }
    bool enabled() {
        return getppid()==parent && access("/data/sdk.disabled",F_OK)!=0 &&
            state("dji_sw_uav","running") && state("dji_network","running") &&
            state("dji_hdvt_uav","running");
    }
    bool stop(const char* name) { return __system_property_set("ctl.stop",name)==0; }
    bool start(const char* name) { return __system_property_set("ctl.start",name)==0; }
    bool wait(const char* name,const char* status) {
        for(int i=0; i<50; ++i) {
            if(state(name,status)) return true;
            usleep(100000);
        }
        return false;
    }
    void watch() {
        if(send(channel,"Y",1,MSG_NOSIGNAL)!=1) return;
        // The private descriptor accepts only the two fixed power actions.
        while(getppid()==parent) {
            pollfd p{channel,POLLIN,0};
            if(poll(&p,1,250)<=0) continue;
            char op;
            if(recv(channel,&op,1,0)!=1) return;
            if((op!='R' && op!='P') || !enabled()) continue;
            sync();
            if(op=='P') execl("/system/bin/reboot","reboot","-p",nullptr);
            else execl("/system/bin/reboot","reboot",nullptr);
        }
    }
};

// Fork before dropping privileges. Wait for the TLS listener before touching init.
inline int spawn() {
    int pair[2];
    if(socketpair(AF_UNIX,SOCK_SEQPACKET,0,pair)) return -1;
    const pid_t parent=getpid(), pid=fork();
    if(pid<0) { close(pair[0]); close(pair[1]); return -1; }
    if(pid>0) { close(pair[1]); return pair[0]; }
    close(pair[0]);
    prctl(PR_SET_NAME,"s1_restore",0,0,0);
    AndroidInit init{parent,pair[1]};
    pollfd p{pair[1],POLLIN,0};
    while(getppid()==parent) {
        int result=poll(&p,1,500);
        if(result==0 || (result<0 && errno==EINTR)) continue;
        char request;
        if(result<0 || recv(pair[1],&request,1,0)!=1 || request!='Y') _exit(1);
        _exit(supervise(init) ? 0 : 1);
    }
    _exit(0);
}
inline bool activate(int fd) {
    char reply;
    pollfd p{fd,POLLIN,0};
    bool ok=send(fd,"Y",1,MSG_NOSIGNAL)==1 && poll(&p,1,12000)>0 &&
            recv(fd,&reply,1,0)==1 && reply=='Y';
    if(!ok) close(fd);
    return ok;
}
#endif
}
