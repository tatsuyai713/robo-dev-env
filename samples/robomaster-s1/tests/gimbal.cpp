#include <s1/gimbal.hpp>
#include <s1/subscription.hpp>
#include <algorithm>
#include <array>
#include <cstdlib>

static void check(bool ok) { if (!ok) std::abort(); }

int main() {
    s1::SensorSubscription idle;
    check(!idle.camera_attitude());
    std::array<std::uint8_t, 11> small{0,10,0,128,133,255,200,1,255,127,254};
    const auto a = s1::camera_attitude(small.data(),small.size());
    check(a && a->raw[0]==-32768 && a->raw[3]==32767 && a->flags==254);
    check(a->pitch_deg==-12.3 && a->yaw_deg==45.6 && a->mono_ns==0);
    std::array<std::uint8_t, 151> frame{};
    std::copy(small.begin()+2,small.end(),frame.begin()+114);
    frame[123]=77;
    const auto b=s1::camera_attitude(frame.data(),frame.size(),12345678901LL);
    check(b && b->raw==a->raw && b->flags==a->flags && b->mono_ns==12345678901LL);
    small[1]=9;
    check(!s1::camera_attitude(small.data(),small.size()));
    check(!s1::camera_attitude(nullptr,151));
    check(!s1::camera_attitude(frame.data(),150));
    check(!s1::camera_attitude(frame.data(),0));
    std::array<std::uint8_t,163> uart{};
    check(!s1::camera_attitude(uart.data(),uart.size()));
}
