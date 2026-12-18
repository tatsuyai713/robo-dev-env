#pragma once
#include <algorithm>
#include <cstdio>
#include <ctime>
#include <cstdint>

struct Timing {
    struct Samples {
        int values[2048]{}, n=0;
        int64_t total=0;
        void add(int v) { values[total++%2048]=v; if(n<2048) ++n; }
        void report(const char* label) {
            if(!n) return;
            std::sort(values,values+n);
            std::fprintf(stderr,"%s_us p50=%d p95=%d max=%d n=%d\n",
                         label,values[n/2],values[(95*n-1)/100],values[n-1],n);
        }
    } age,compute,period,decision,arrival,inference,policy;
    static int64_t us(clockid_t clock=CLOCK_MONOTONIC) {
        timespec t{};
        clock_gettime(clock,&t);
        return int64_t(t.tv_sec)*1000000+t.tv_nsec/1000;
    }
    int64_t first=0,cpu=0,last=0;
    int frames=0,detected=0,lit=0,sent=0;
    void tick() {
        auto t=us();
        if(!first) { first=t; cpu=us(CLOCK_PROCESS_CPUTIME_ID); }
        else period.add(t-last);
        last=t;
    }
    void report() {
        if(!first) return;
        double span=std::max<int64_t>(1,last-first);
        std::fprintf(stderr,"perf control_hz=%.2f image_hz=%.2f app_cpu_pct=%.2f frames=%d detected=%d led_on=%d led_sent=%d\n",
            period.total*1e6/span,frames*1e6/span,(us(CLOCK_PROCESS_CPUTIME_ID)-cpu)*100./span,frames,detected,lit,sent);
        arrival.report("fifo_to_callback"); inference.report("detect_policy"); policy.report("fifo_to_policy");
        period.report("period"); age.report("fifo_to_control");
        compute.report("detect_policy_guard"); decision.report("fifo_to_decision");
    }
};
