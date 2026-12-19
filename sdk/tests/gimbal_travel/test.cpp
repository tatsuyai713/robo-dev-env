// s1/gimbal_travel.hpp: the travel limits that s1/onboard/controls.hpp applies to every gimbal command.
#include "s1/gimbal_travel.hpp"
#include <cassert>
#include <cmath>
#include <cstdio>

static bool same(double a, double b) { return std::abs(a - b) < 1e-12; }

int main() {
    using s1::gimbal_travel;
    const double deg = 3.141592653589793 / 180;
    double yaw, pitch;
    // Inside the range: unchanged.
    yaw = .5; pitch = -.3;
    gimbal_travel(0, 0, yaw, pitch);
    assert(same(yaw, .5) && same(pitch, -.3));
    // Pan at +250 deg (left end): further left is zero, back right is kept.
    yaw = .5; pitch = .1;
    gimbal_travel(250 * deg, 0, yaw, pitch);
    assert(yaw == 0 && same(pitch, .1));
    yaw = -.5;
    gimbal_travel(249.5 * deg, 0, yaw, pitch);
    assert(same(yaw, -.5));
    // Pan at -250 deg (right end).
    yaw = -.5;
    gimbal_travel(-250 * deg, 0, yaw, pitch);
    assert(yaw == 0);
    yaw = .5;
    gimbal_travel(-250 * deg, 0, yaw, pitch);
    assert(same(yaw, .5));
    // Just outside the 1 deg margin: unchanged.
    yaw = .5;
    gimbal_travel(248.9 * deg, 0, yaw, pitch);
    assert(same(yaw, .5));
    // Tilt 20 deg down (+): further down is zero, up is kept.
    yaw = 0; pitch = .4;
    gimbal_travel(0, 20 * deg, yaw, pitch);
    assert(pitch == 0);
    pitch = -.4;
    gimbal_travel(0, 20 * deg, yaw, pitch);
    assert(same(pitch, -.4));
    // Tilt 35 deg up (-): further up is zero, down is kept.
    pitch = -.4;
    gimbal_travel(0, -35 * deg, yaw, pitch);
    assert(pitch == 0);
    pitch = .4;
    gimbal_travel(0, -34.5 * deg, yaw, pitch);
    assert(same(pitch, .4));
    // Unknown angles (not finite): unchanged, the firmware's own ends hold.
    yaw = .5; pitch = .4;
    gimbal_travel(NAN, 20 * deg, yaw, pitch);
    assert(same(yaw, .5) && same(pitch, .4));

    // GimbalAngles: only angles at most 200 ms old limit a command.
    using Clock = std::chrono::steady_clock;
    s1::GimbalAngles angles;
    const auto t0 = Clock::now();
    yaw = .5; pitch = 0;
    angles.limit(yaw, pitch, t0);  // nothing known yet
    assert(same(yaw, .5));
    angles.set(250 * deg, 0, t0);
    angles.limit(yaw, pitch, t0 + std::chrono::milliseconds(150));
    assert(yaw == 0);
    yaw = .5;
    angles.limit(yaw, pitch, t0 + std::chrono::milliseconds(250));  // stale telemetry: unchanged
    assert(same(yaw, .5));
    std::puts("OK gimbal_travel");
}
