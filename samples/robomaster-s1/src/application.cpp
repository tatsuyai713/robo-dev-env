#include "application.hpp"

// Replace with your application. The default metric is elapsed program time (s).
void update(s1::Sample& frame, double elapsed) {
    frame.value = elapsed;
}
