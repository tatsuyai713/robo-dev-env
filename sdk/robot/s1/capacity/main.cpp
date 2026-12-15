// Single-thread FP32 matrix-vector product, batch 1. No hardware commands.
#include <arm_neon.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <unistd.h>
#include <vector>

static double now() {
    timespec t{};
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

static void report(const char *path, const char *prefix="") {
    FILE *f = fopen(path, "r");
    if (!f) return;
    char line[512];
    while (fgets(line,sizeof(line),f)) {
        if (strncmp(line,prefix,strlen(prefix))==0) printf("%s %s",path,line);
    }
    fclose(f);
}

static volatile float checksum;
template<bool neon>
__attribute__((noinline)) static void dense(const float *w,const float *x,float *y,int n) {
    for(int i=0;i<n;++i,w+=n) {
        float v=0;
        if constexpr(neon) {
            auto a=vdupq_n_f32(0), b=a, c=a, d=a;
            for(int j=0;j<n;j+=16) {
                a=vmlaq_f32(a,vld1q_f32(w+j),vld1q_f32(x+j));
                b=vmlaq_f32(b,vld1q_f32(w+j+4),vld1q_f32(x+j+4));
                c=vmlaq_f32(c,vld1q_f32(w+j+8),vld1q_f32(x+j+8));
                d=vmlaq_f32(d,vld1q_f32(w+j+12),vld1q_f32(x+j+12));
            }
            auto s=vaddq_f32(vaddq_f32(a,b),vaddq_f32(c,d));
            auto p=vadd_f32(vget_low_f32(s),vget_high_f32(s));
            v=vget_lane_f32(vpadd_f32(p,p),0);
        } else {
            for(int j=0;j<n;++j) v+=w[j]*x[j];
        }
        y[i]=v;
    }
}

int main() {
    setvbuf(stdout,nullptr,_IONBF,0);
    printf("uid=%d cores=%ld ticks=%ld\n",getuid(),sysconf(_SC_NPROCESSORS_ONLN),sysconf(_SC_CLK_TCK));
    report("/proc/self/status","Cpus_allowed_list");
    report("/proc/self/status","Cpus_allowed:");
    report("/proc/cpuinfo","Processor");
    report("/proc/cpuinfo","Features");
    report("/proc/cpuinfo","CPU part");
    report("/proc/meminfo");
    report("/proc/self/status","VmRSS");
    report("/sys/devices/system/cpu/online");
    report("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq");
    report("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq");
    report("/proc/stat","cpu");
    // Same session, telemetry active and the user thread sleeping.
    sleep(6);
    report("/proc/stat","cpu");
    for(int n:{64,128,256,512,1024}) {
        std::vector<float> w(n*n),x(n),y(n),ref(n);
        for(int i=0;i<n*n;i++) w[i]=float(i%37-18)/37;
        for(int i=0;i<n;i++) x[i]=float(i%19-9)/19;
        dense<false>(w.data(),x.data(),ref.data(),n);
        dense<true>(w.data(),x.data(),y.data(),n);
        float error=0;
        for(int i=0;i<n;i++) error=std::max(error,std::abs(y[i]-ref[i]));
        if(!(error<.001f)) return 2;
        for(int mode=0;mode<2;mode++) {
            auto kernel=mode?dense<true>:dense<false>;
            const int repeat=std::max(1,65536/(n*n));
            for(int i=0;i<4;i++) kernel(w.data(),x.data(),y.data(),n);
            for(int i=0;i<100;i++) {
                double t=now();
                for(int r=0;r<repeat;r++) {
                    kernel(w.data(),x.data(),y.data(),n);
                    checksum=y[(i+r)%n];
                }
                double us=(now()-t)*1e6/repeat;
                printf("dense %d %d %d %.3f %.7f\n",n,mode,repeat,us,error);
                usleep(2000);
            }
        }
        report("/proc/self/status","VmRSS");
    }
    report("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq");
    report("/proc/stat","cpu");
    // Four separate FP32 weight matrices and ReLU, one sample per 20 ms.
    constexpr int n=512, layers=4;
    std::vector<float> w(layers*n*n),x(n),y(n);
    unsigned seed=47;
    for(float &v:w) {
        seed=1664525u*seed+1013904223u;
        v=(int(seed>>16)-32768)*0.000003f;
    }
    report("/proc/self/status","VmRSS");
    double due=now()+.02;
    for(int i=0;i<400;i++,due+=.02) {
        const double delay=due-now();
        if(delay>0) usleep(unsigned(delay*1e6));
        double start=now();
        for(int k=0;k<n;k++) x[k]=float((k+i)%31-15)/16;
        for(int l=0;l<layers;l++){
            dense<true>(w.data()+l*n*n,x.data(),y.data(),n);
            for(int k=0;k<n;k++) x[k]=std::max(0.f,y[k]);
        }
        checksum=x[i%n];
        double end=now();
        printf("loop %d %.3f %.3f\n",i,(end-start)*1e6,(end-due)*1e6);
        if(end-due>.1) break;
    }
    report("/proc/stat","cpu");
    report("/proc/meminfo","MemFree:");
}
