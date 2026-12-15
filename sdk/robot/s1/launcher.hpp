#pragma once
#ifdef __ANDROID__
#include "cpu_placement.h"
#endif
#include <cerrno>
#include <csignal>
#include <fcntl.h>
#include <string>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <unistd.h>

namespace s1 {
// Session-owned child. Only an explicitly staged ./user can be executed.
// A slow consumer drops complete samples rather than blocking the SDK.
class Launcher {
    pid_t pid_ = -1;
    int output_ = -1, result_ = -1;
    bool started_ = false;
    void reap() {
        if (pid_ <= 0) return;
        int status;
        if (waitpid(pid_, &status, WNOHANG) == pid_) {
            result_ = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
            kill(-pid_, SIGKILL);
            pid_ = -1;
        }
    }
public:
    Launcher() = default;
    Launcher(const Launcher&) = delete;
    Launcher& operator=(const Launcher&) = delete;
    ~Launcher() {
        if (output_ >= 0) close(output_);
        if (pid_ <= 0) return;
        kill(-pid_, SIGTERM);
        for (int i=0; i<30 && pid_>0; ++i) { usleep(10000); reap(); }
        if (pid_ > 0) {
            kill(-pid_, SIGKILL);
            kill(pid_, SIGKILL);
            while (waitpid(pid_, nullptr, 0)<0 && errno==EINTR) {}
        }
    }
    bool start(const std::string& endpoint, unsigned domain) {
        if (geteuid()==0 || started_ || endpoint.empty() || domain>232 || access("./user",X_OK)) return false;
        std::string connect="ZENOH_CONNECT="+endpoint;
        std::string domain_env="ROS_DOMAIN_ID="+std::to_string(domain);
        int out[2];
        if(pipe(out)) return false;
        int nullfd=open("/dev/null",O_RDONLY);
        if(nullfd<0) { close(out[0]); close(out[1]); return false; }
        const pid_t parent = getpid();
        pid_ = fork();
        if (pid_ == 0) {
            if (setpgid(0,0) || prctl(PR_SET_PDEATHSIG,SIGKILL) || getppid()!=parent ||
                dup2(nullfd,0)<0 || dup2(out[1],1)<0 || dup2(out[1],2)<0) _exit(126);
            for (int i=3;i<1024;++i) close(i);
#ifdef __ANDROID__
            // Old user images lack the SDK startup constructor. This is after
            // dropping privileges, and never affects the SDK session thread.
            s1_place_current(S1_DEFAULT_APP_CPUS);
#endif
            char path[] = "./user";
            char *args[] = {path, nullptr};
            char path_env[] = "PATH=/system/bin:/system/xbin";
            char root_env[] = "ANDROID_ROOT=/system";
            char data_env[] = "ANDROID_DATA=/data";
            char *env[] = {path_env,root_env,data_env,connect.data(),domain_env.data(),nullptr};
            execve(path,args,env);
            _exit(127);
        }
        close(nullfd);
        close(out[1]);
        output_=out[0];
        if(pid_<0 || fcntl(output_,F_SETFL,O_NONBLOCK)<0) return false;
        setpgid(pid_,pid_);
        return started_=true;
    }
    std::string tick() {
        if(!started_) return "ERROR";
        reap();
        char buffer[2048];
        const ssize_t count = read(output_,buffer,sizeof(buffer));
        static const char digits[] = "0123456789abcdef";
        std::string text;
        for (ssize_t i=0;i<count;++i) {
            unsigned char b=buffer[i];
            text += digits[b>>4]; text += digits[b&15];
        }
        return std::to_string(count>0 ? -1 : result_)+":"+text;
    }
};
}
