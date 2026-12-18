#pragma once
#include "mecanum.hpp"
#include "subscription.hpp"
#include <condition_variable>
#include <mutex>
#include <thread>
namespace s1 {
// Active only in an explicitly enabled bench session with a stop acknowledgement.
template<class Bus> class BasicBenchDrive {
    Bus& bus;
    bool enabled;
    std::mutex mu;
    std::condition_variable cv;
    bool sdk_mode=false, quit=false, armed=false, moving=false, unstopped=false;
    using Clock=std::chrono::steady_clock;
    Clock::time_point deadline{};
    std::thread watchdog;
    int halt(){
        moving=false;
        int status=-1;
        for(int i=0;i<3 && status!=0;++i) status=bus.wheel_output({});
        armed=status==0;
        unstopped=status!=0;
        return status;
    }
    void watch(){
        std::unique_lock<std::mutex> lock(mu);
        while(!quit){
            if(moving && (Clock::now()>=deadline || !bus.esc_fresh())) halt();
            // A stop that was not acknowledged is repeated every period; it never re-arms.
            else if(unstopped && bus.wheel_output({})==0) unstopped=false;
            cv.wait_for(lock,std::chrono::milliseconds(10));
        }
    }
public:
    BasicBenchDrive(Bus& s,bool allow):bus(s),enabled(allow) {
        if(enabled) watchdog=std::thread([this]{watch();});
    }
    ~BasicBenchDrive(){
        if(!enabled) return;
        { std::lock_guard<std::mutex> l(mu); quit=true; if(moving || unstopped) halt();
          if(unstopped) std::fprintf(stderr,"bench drive stop not confirmed\n");
          if(sdk_mode) bus.chassis_sdk_mode(false); }
        cv.notify_one();
        watchdog.join();
    }
    std::string apply(const std::string& line){
        std::lock_guard<std::mutex> l(mu);
        int status=-1;
        if(enabled) {
            if(line=="INIT" && !moving && !sdk_mode) {
                armed=false;
                status=bus.chassis_sdk_mode(true);
                sdk_mode=status==0 || status==-3;
                if(status==0) {
                    std::this_thread::sleep_for(std::chrono::milliseconds(120));
                    status=halt();
                }
                if(status!=0 && sdk_mode && bus.chassis_sdk_mode(false)==0) sdk_mode=false;
            }
            else if(line=="STOP") status=halt();
            else if(armed && sdk_mode) {
                std::istringstream input(line);
                input.imbue(std::locale::classic());
                std::string op, extra;
                WheelRates v{};
                input>>op;
                bool valid=op=="DRIVE" || op=="WHEELS";
                for(int i=0;valid && i<(op=="DRIVE"?3:4);++i)
                    valid=bool(input>>v[i]) && std::isfinite(v[i]) && std::abs(v[i])<=4;
                status=-4;
                if(valid && !(input>>extra)) {
                    if(op=="DRIVE") {
                        const auto body=body_command(v[0],v[1],v[2]);
                        v=Mecanum(.05,.1,.1,drive_wheel_rad_s).inverse(body[0],body[1],body[2]);
                    }
                    deadline=Clock::now()+std::chrono::milliseconds(200);
                    status=bus.wheel_output(v);
                    moving=status==0;
                }
                if(status!=0) { halt(); armed=false; }
            }
        }
        return std::string("{\"backend\":\"stock\",\"applied\":")+(status==0?"true":"false")+
               ",\"status\":"+std::to_string(status)+",\"error\":"+
               (status==0?"null":"\"wheel command not acknowledged or rejected\"")+"}";
    }
};
using BenchDrive = BasicBenchDrive<SensorSubscription>;
}
