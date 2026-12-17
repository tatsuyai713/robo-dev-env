#pragma once
#include <sched.h>
#include <sys/syscall.h>
#include <unistd.h>

#define S1_DEFAULT_APP_CPUS ((1u << 2) | (1u << 3))
// The live camera FIFO and its encoder share one isolated core. Keep the
// sensor bus off that core and leave CPU 0/1 to the stock firmware.
#define S1_MEDIA_CPU (1u << 3)
#define S1_DEFAULT_HW_CPU (1u << 4)

// Android API 16, ARMv7. Only the calling thread is changed. The original
// Scratch process and its other children retain their affinity and policy.
static inline int s1_place_current(unsigned requested) {
    struct sched_param normal = {0};
    if (sched_setscheduler(0, SCHED_OTHER, &normal) != 0) return -1;
    return (int)syscall(SYS_sched_setaffinity, 0, sizeof(requested), &requested);
}

static inline unsigned s1_current_cpus(void) {
    unsigned actual = 0;
    return syscall(SYS_sched_getaffinity, 0, sizeof(actual), &actual) > 0 ? actual : 0;
}
