#include <thread>
#include <fstream>
#include <string>
#include <dirent.h>
#include <cstdlib>
#include <cmath>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <cerrno>
#include <sched.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <sys/resource.h>
#include <ctime>
#include <arm_neon.h>

void lines(const char* path,const char *prefix=""){
    auto f=fopen(path,"r");
    if(!f){printf("%s errno=%d\n",path,errno);return;}
    char buf[512];
    while(fgets(buf,sizeof(buf),f))
        if(!strncmp(buf,prefix,strlen(prefix))) printf("%s %s",path,buf);
    fclose(f);
}
unsigned mask(){
    unsigned m=0;
    return syscall(SYS_sched_getaffinity,0,sizeof(m),&m)>0?m:0;
}
static double now(){
    timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return t.tv_sec+t.tv_nsec*1e-9;
}

// Four independent vector MAC chains, kept in registers.
__attribute__((noinline)) static float run(float seed) {
    auto a=vdupq_n_f32(seed), b=vdupq_n_f32(seed+1);
    auto c=vdupq_n_f32(seed+2),d=vdupq_n_f32(seed+3);
    auto scale=vdupq_n_f32(.999f);
    for(int i=0;i<50000;i++) {
        a=vmlaq_f32(vdupq_n_f32(.1f),a,scale);
        b=vmlaq_f32(vdupq_n_f32(.2f),b,scale);
        c=vmlaq_f32(vdupq_n_f32(.3f),c,scale);
        d=vmlaq_f32(vdupq_n_f32(.4f),d,scale);
    }
    return vgetq_lane_f32(vaddq_f32(vaddq_f32(a,b),vaddq_f32(c,d)),0);
}
struct Sample { int count=0; unsigned cpu=999; double ms=0; float result=0; };
static bool measure(unsigned group){
    Sample stats[5];
    std::thread workers[5];
    double begin=now()+.08;
    for(unsigned i=0;i<5;i++) if(group&(1u<<i)){
        workers[i]=std::thread([&,i]{
            unsigned bit=1u<<i;
            if(syscall(SYS_sched_setaffinity,0,sizeof(bit),&bit)||mask()!=bit)return;
            auto &s=stats[i];
            syscall(SYS_getcpu,&s.cpu,nullptr,nullptr);
            double wait=begin-now();
            if(wait>0) usleep(unsigned(1e6*wait));
            while(now()<begin+.4){
                s.result=run(s.count++);
            }
            s.ms=1000*(now()-begin);
        });
    }
    for(auto& t:workers)if(t.joinable())t.join();
    bool ok=true;
    for(int i=0;i<5;i++) if(group&(1u<<i)){
        auto &s=stats[i];
        printf("perf mask=%02x id=%d actual=%u count=%d ms=%.3f result=%.4f\n",
                group,i,s.cpu,s.count,s.ms,s.result);
        if(!s.count||s.cpu!=unsigned(i)||!(fabs(s.result-1000)<.1))ok=false;
    }
    usleep(150000);
    return ok;
}

// Report only CPU placement options and known service scheduling fields.
static void topology(){
    std::ifstream cmd("/proc/cmdline");
    std::string word;
    printf("cmdline_readable=%d\n",int(cmd.good()));
    while(cmd>>word)
        for(auto key:{"isolcpus=","nohz_full=","rcu_nocbs=","maxcpus=","irqaffinity="})
            if(word.rfind(key,0)==0) printf("boot %s\n",word.c_str());
    std::ifstream sched("/proc/schedstat");
    while(getline(sched,word))
        if(word.rfind("domain",0)==0) printf("scheduler %s\n",word.substr(0,word.find(' ',word.find(' ')+1)).c_str());
    lines("/proc/cpuinfo","BogoMIPS");
    DIR *dir=opendir("/proc");
    if(!dir)return;
    while(auto entry=readdir(dir)){
        int pid=atoi(entry->d_name);
        if(pid<=0)continue;
        std::ifstream proc(std::string("/proc/")+entry->d_name+"/comm");
        if(!getline(proc,word)) continue;
        for(auto name:{"init","dji_hdvt_uav","dji_sys","dji_monitor","dji_scratch","s1_wifi","s1_hw","s1_camera","s1_mic","zygote","system_server"}){
            if(word!=name)continue;
            unsigned cpus=0;
            if(syscall(SYS_sched_getaffinity,pid,sizeof(cpus),&cpus)>0)
                printf("service %s mask=%x policy=%d\n",name,cpus,sched_getscheduler(pid));
        }
    }
    closedir(dir);
}

int main(){
    setvbuf(stdout,nullptr,_IONBF,0);
    sched_param p{};
    sched_getparam(0,&p);
    unsigned original=mask();
    printf("uid=%d policy=%d priority=%d mask=%x\n",getuid(),sched_getscheduler(0),p.sched_priority,original);
    topology();
    lines("/proc/self/cgroup");
    lines("/proc/self/status","Cpus_allowed");
    lines("/proc/self/status","CapEff");
    lines("/sys/devices/system/cpu/online");
    lines("/sys/devices/system/cpu/isolated");
    lines("/dev/cpuset/cpus");
    lines("/proc/stat","cpu");
    if(!original) return 1;
    p.sched_priority=0;
    if(sched_setscheduler(0,SCHED_OTHER,&p)) {perror("sched_setscheduler");return 2;}
    // Find out whether threads sharing an allowed mask actually run in parallel.
    std::thread shared[2];
    Sample automatic[2];
    double begin=now()+.05;
    for(int i=0;i<2;i++) shared[i]=std::thread([&,i]{
        double wait=begin-now();
        if(wait>0) usleep(unsigned(1e6*wait));
        auto &s=automatic[i];
        while(now()<begin+.4) s.result=run(s.count++);
        syscall(SYS_getcpu,&s.cpu,nullptr,nullptr);
        s.ms=1000*(now()-begin);
    });
    for(auto &t:shared)t.join();
    for(auto &s:automatic) printf("shared mask=%x end_cpu=%u count=%d ms=%.3f result=%.4f\n",
                                  original,s.cpu,s.count,s.ms,s.result);
    for(unsigned group:{1,2,4,8,16,3,12,28,31}) {
        if(!measure(group)) return 4;
        lines("/proc/stat","cpu");
    }
}
