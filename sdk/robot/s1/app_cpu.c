// Select CPUs before main so runtime worker threads inherit the placement.
#include "cpu_placement.h"
#include <stdio.h>
#include <errno.h>

__attribute__((constructor(101))) static void s1_app_cpu_init(void) {
    if (s1_place_current(S1_APP_MASK) != 0)
        fprintf(stderr,"S1 CPU: placement failed (%d), keeping inherited CPUs\n",errno);
    fprintf(stderr,"S1 CPU: policy=%d requested=0x%x actual=0x%x\n",
            sched_getscheduler(0), S1_APP_MASK, s1_current_cpus());
}
