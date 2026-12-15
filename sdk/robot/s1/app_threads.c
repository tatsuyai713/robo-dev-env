// The isolated CPUs on L1860 do not automatically balance workers.
// Wrap only calls linked into this executable, never the Android runtime.
#include "cpu_placement.h"
#include <pthread.h>
#include <stdlib.h>
#include <errno.h>

typedef void *(*s1_entry)(void *);
struct s1_work {
    s1_entry entry;
    void *argument;
    unsigned bit;
};

static unsigned s1_worker_index;

static void *s1_worker_start(void *arg) {
    const struct s1_work job = *(struct s1_work *)arg;
    free(arg);
    // The thread inherits its parent's scheduling policy. Do not elevate it.
    syscall(SYS_sched_setaffinity, 0, sizeof(job.bit), &job.bit);
    return job.entry(job.argument);
}

#ifdef __cplusplus
extern "C" {
#endif
int __real_pthread_create(pthread_t *, const pthread_attr_t *, s1_entry, void *);
int __wrap_pthread_create(pthread_t *thread, const pthread_attr_t *attr, s1_entry entry, void *arg) {
    unsigned mask = s1_current_cpus();
    // Preserve custom affinities and system fallbacks.
    if (mask != S1_APP_MASK || !(mask & (mask-1)))
        return __real_pthread_create(thread,attr,entry,arg);
    struct s1_work *job = (struct s1_work *)malloc(sizeof(*job));
    if (!job) return ENOMEM;
    // Start on the second core so the first worker can run alongside main.
    unsigned index = __atomic_add_fetch(&s1_worker_index,1,__ATOMIC_RELAXED) % __builtin_popcount(mask);
    while (index--) mask &= mask-1;
    job->bit = mask & (0u-mask);
    job->entry = entry;
    job->argument = arg;
    int rc = __real_pthread_create(thread,attr,s1_worker_start,job);
    if (rc) free(job);
    return rc;
}
#ifdef __cplusplus
}
#endif
