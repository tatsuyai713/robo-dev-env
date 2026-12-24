#pragma once
#include "stop_latch.hpp"
#include "hardware.hpp"
#include <sys/wait.h>
#include <thread>
#include <atomic>

namespace s1::onboard {
// Only a paired TLS client can renew the short bench lease (BENCH). Without one, the resident apps
// started with s1 project start may drive (RESIDENT) unless the software stop is latched,
// or was and no app has been started since (IDLE). The independent
// wheel watchdog still requires fresh telemetry and continuous commands.
inline long long milliseconds() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}
// Start the isolated system interpreter before reading the TLS key. Android's
// stdlib directories are not listable by the app UID. Import system modules
// only, then drop privileges before opening the SDK manager or any user data.
struct Manager { int fd; pid_t pid; };
inline Manager prepare(int preview, int projects) {
    int pair[2];
    if (socketpair(AF_UNIX,SOCK_STREAM,0,pair)) return {-1,-1};
    const long limit = sysconf(_SC_OPEN_MAX);
    auto pid = fork();
    if (!pid) {
        if (dup2(pair[1],STDIN_FILENO)<0 || chdir("/")) _exit(126);
        for (int fd=3;fd<limit;++fd) if(fd!=preview && fd!=projects) close(fd);
        if(fcntl(preview,F_SETFD,0) || fcntl(projects,F_SETFD,0)) _exit(126);
        setenv("S1_PROJECT_FD",std::to_string(projects).c_str(),1);
        setenv("S1_PREVIEW_FD",std::to_string(preview).c_str(),1);
        constexpr auto script = R"PY(import os, sys, fcntl, io, re, socket, json, shutil, signal, subprocess, tempfile, time
# Only the dedicated microphone process gets Android audio access.
if os.read(0,1)!=b'1': sys.exit(126)
projects = int(os.environ.pop('S1_PROJECT_FD'))
mic = os.fork() == 0
os.setgroups([3003,1005] if mic else [3003])
if mic:
    os.close(projects)
    os.environ['S1_MIC_ONLY']='1'
    os.close(int(os.environ.pop('S1_PREVIEW_FD')))
else:
    import hashlib
os.setgid(29051)
os.setuid(29051)
if os.getuid()!=29051 or os.geteuid()!=29051:
    sys.exit(126)
if not mic:
    if os.fork() == 0:
        os.close(int(os.environ.pop('S1_PREVIEW_FD')))
        os.close(0)
        os.open('/dev/null',os.O_RDONLY)
        sys.argv[1:]=['wifi', str(projects)]
    else:
        os.close(projects)
path='/data/s1-launcher/units.py'
exec(compile(open(path,'rb').read(),path,'exec'))
)PY";
        execl("/data/python_files/bin/python","/data/python_files/bin/python","-I","-S","-B",
              "-c",script,"boot","all",nullptr);
        _exit(127);
    }
    close(pair[1]);
    if (pid<0) {close(pair[0]); return {-1,-1};}
    return {pair[0],pid};
}
inline void boot(Manager manager) {
    auto pid=manager.pid;
    if (manager.fd<0) return;
    if (getuid()!=29051 || geteuid()!=29051 || send(manager.fd,"1",1,MSG_NOSIGNAL)!=1) {
        close(manager.fd);
        waitpid(pid,nullptr,0);
        return;
    }
    std::thread([fd=manager.fd,pid]() mutable {
        std::string pending;
        for (;;) {
            if(pid>0 && waitpid(pid,nullptr,WNOHANG)==pid) pid=-1;
            try {
                if (pending.empty()) {
                    pending = bench_until.load()>milliseconds() ? "BENCH\n" :
                        stop_latch.resident() ? "RESIDENT\n" : "IDLE\n";
                }
                auto n = send(fd,pending.data(),pending.size(),MSG_NOSIGNAL|MSG_DONTWAIT);
                if (n>0) pending.erase(0,n);
                else if (n==0 || (errno!=EAGAIN && errno!=EINTR)) break;
            } catch (...) { break; }
            usleep(100000);
        }
        close(fd);
        if(pid>0) waitpid(pid,nullptr,0);
    }).detach();
}
}
