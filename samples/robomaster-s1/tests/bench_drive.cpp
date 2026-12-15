#include <s1/bench_drive.hpp>
#include <atomic>
#include <cstdlib>
struct Bus {
    bool active=false;
    std::atomic<bool> moving{false};
    int error=0;
    std::atomic<int> stop_error{0}, stops{0};
    std::thread::id stopper;
    bool esc_fresh() const { return true; }
    int chassis_sdk_mode(bool on) { active=on; return 0; }
    int wheel_output(const s1::WheelRates& v) {
        if(v==s1::WheelRates{}) {
            ++stops;
            stopper=std::this_thread::get_id();
            if(stop_error) return stop_error;
        }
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
    // A stop that is not acknowledged is repeated until it is, and never re-arms.
    {
        s1::BasicBenchDrive<Bus> d(b,true);
        d.apply("INIT");
        d.apply("WHEELS 1 0 0 0");
        check(b.moving);
        b.stop_error=-3;
        int n=b.stops;
        for(int i=0;i<200 && b.stops<n+6;i++) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(b.moving && b.stops>=n+6);
        b.stop_error=0;
        for(int i=0;i<100 && b.moving;i++) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(!b.moving);
        n=b.stops;
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        check(b.stops==n);
        d.apply("WHEELS 1 0 0 0");
        check(!b.moving);
        d.apply("STOP");
        d.apply("WHEELS 1 0 0 0");
        check(b.moving);
        // The destructor still tries when the watchdog stop already failed.
        b.stop_error=-3;
        n=b.stops;
        for(int i=0;i<200 && b.stops<n+6;i++) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        check(b.stops>=n+6);
    }
    check(b.stopper==std::this_thread::get_id() && !b.active);
}
