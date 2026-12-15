#include "application.hpp"
#include <s1/health.hpp>

// This variant publishes physical free memory in KiB through the value field.
void update(s1::Sample& sample, double) {
    sample.value = s1::free_memory_kib();
}
