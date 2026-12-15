#include <s1/bench_drive.hpp>
#include <atomic>
#include <cstdlib>
struct Bus {
    bool active=false;
    std::atomic<bool> moving{false};
    int error=0;
    bool esc_fresh() const { return true; }
    int chassis_sdk_mode(bool on) { active=on; return 0; }
    int wheel_output(const s1::WheelRates& v) {
        moving=v!=s1::WheelRates{};
        return error;
    }
};
void check(bool ok) { if(!ok) std::abort(); }
int main(){
    Bus b;
    {
        s1::BasicBenchDrive<Bus> d(b,true);
        d.apply("STOP");
        d.apply("WHEELS 1 0 0 0");
        check(!b.moving);
        b.error=3;
        d.apply("INIT");
        check(!b.active && !b.moving);
        b.error=0;
        d.apply("INIT");
        check(b.active && !b.moving);
        d.apply("DRIVE 0.09 0 0");
        check(b.moving);
        for(int i=0;i<100 && b.moving;i++) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(!b.moving);
        d.apply("WHEELS 1 0 0 0");
        check(b.moving);
    }
    check(!b.active && !b.moving);
}
