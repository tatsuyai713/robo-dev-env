#pragma once
#include "bench_drive.hpp"
#include "indicators.hpp"
#include "turret.hpp"
#include <geometry_msgs/msg/twist.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>
#include <robomaster_msgs/msg/gimbal_command.hpp>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <thread>

namespace onboard {
using geometry_msgs::msg::Twist;
using std_msgs::msg::ColorRGBA;
using std_msgs::msg::Float64MultiArray;
using std_msgs::msg::String;
using robomaster_msgs::msg::GimbalCommand;
inline constexpr char lease_required[]=R"({"applied":false,"error":"bench session required"})";

// cmd_gimbal has its own thread and mutex: the mode change waits up to 65 ms for its
// acknowledgement and must not delay a wheel command. Only the newest command is kept.
class Gimbal {
    using Clock=std::chrono::steady_clock;
    s1::SensorSubscription& bus;
    std::function<void(const std::string&)> reply;
    std::mutex mutex;
    std::condition_variable wake;
    std::string next;
    bool quit=false;
    Clock::time_point until{};
    std::unique_ptr<s1::GimbalControl> control; // used by the worker only
    std::thread worker;
    bool authorized() {
        std::lock_guard<std::mutex> lock(mutex);
        return !quit && Clock::now()<until;
    }
    void apply(const std::string& line) {
        if(!authorized()) return reply(lease_required);
        if(!control) {
            if(line=="STOP") return;
            control=std::make_unique<s1::GimbalControl>(bus);
            auto state=control->apply("ENABLE");
            if(state.find("\"applied\":true")==std::string::npos) {
                control.reset();
                return reply(state);
            }
            if(!authorized()) return;
        }
        reply(control->apply(line));
    }
    void run() {
        std::unique_lock<std::mutex> lock(mutex);
        while(!quit) {
            wake.wait_for(lock,std::chrono::milliseconds(20),[this]{ return quit || !next.empty(); });
            const auto line=std::exchange(next,{});
            lock.unlock();
            // Without the lease the destructor stops the gimbal.
            if(control && !authorized()) control.reset();
            if(!line.empty()) apply(line);
            lock.lock();
        }
    }
public:
    Gimbal(s1::SensorSubscription& b,std::function<void(const std::string&)> r):
        bus(b),reply(std::move(r)),worker([this]{ run(); }) {}
    Gimbal(const Gimbal&)=delete;
    Gimbal& operator=(const Gimbal&)=delete;
    ~Gimbal() {
        {
            std::lock_guard<std::mutex> lock(mutex);
            quit=true;
        }
        wake.notify_one();
        worker.join();
    }
    void command(std::string line) {
        {
            std::lock_guard<std::mutex> lock(mutex);
            next=std::move(line);
        }
        wake.notify_one();
    }
    void authorize(Clock::time_point value) {
        std::lock_guard<std::mutex> lock(mutex);
        until=value;
    }
};

class Controls {
    using Clock=std::chrono::steady_clock;
    s1::SensorSubscription& bus;
    std::mutex mutex;
    std::unique_ptr<s1::BenchDrive> drive;
    Clock::time_point until{};
    Pub<String> ack;
    std::shared_ptr<rclcpp::Subscription<Twist>> velocity;
    std::shared_ptr<rclcpp::Subscription<ColorRGBA>> color;
    std::shared_ptr<rclcpp::Subscription<Float64MultiArray>> wheels;
    std::shared_ptr<rclcpp::Subscription<GimbalCommand>> turret;
    std::mutex ack_mutex;
    std::unique_ptr<Gimbal> gimbal; // destroyed first: its thread uses the members above
    void reply(const std::string& status) {
        String m;
        m.data=status;
        std::lock_guard<std::mutex> lock(ack_mutex);
        ack->publish(m);
    }
    void apply(const std::string& line) {
        std::lock_guard<std::mutex> lock(mutex);
        if(Clock::now()>=until) {
            drive.reset();
            reply(lease_required);
            return;
        }
        if(!drive && line=="STOP") return;
        if(!drive) {
            drive=std::make_unique<s1::BenchDrive>(bus,true);
            auto state=drive->apply("INIT");
            if(state.find("\"applied\":true")==std::string::npos) {
                drive.reset();
                reply(state);
                return;
            }
            if(Clock::now()>=until) { drive.reset(); return; }
        }
        reply(drive->apply(line));
    }
public:
    Controls(rclcpp::Node& n, s1::SensorSubscription& s):bus(s) {
        ack=n.create_publisher<String>("sdk/ack",5);
        velocity=n.create_subscription<Twist>("cmd_vel",1,[this](Twist::SharedPtr m){
            double x=m->linear.x,y=m->linear.y,w=m->angular.z;
            if(!std::isfinite(x)||!std::isfinite(y)||!std::isfinite(w)||
               m->linear.z || m->angular.x || m->angular.y || !(x||y||w)) return apply("STOP");
            double scale=std::max({1.,std::abs(x)/.15,std::abs(y)/.15,std::abs(w)/.4,
                     (std::abs(x)+std::abs(y)+.2*std::abs(w))/.19999});
            std::ostringstream out;
            out.imbue(std::locale::classic());
            out<<"DRIVE "<<x/scale<<" "<<y/scale<<" "<<w/scale;
            apply(out.str());
        });
        wheels=n.create_subscription<Float64MultiArray>("sdk/cmd_wheels",1,[this](Float64MultiArray::SharedPtr m){
            if(m->data.size()!=4) return apply("STOP");
            std::ostringstream out;
            out.imbue(std::locale::classic());
            out<<"WHEELS";
            bool nonzero=false;
            for(double rate:m->data) {
                if(!std::isfinite(rate)||std::abs(rate)>4.) return apply("STOP");
                nonzero|=rate!=0;
                out<<" "<<rate;
            }
            apply(nonzero?out.str():"STOP");
        });
        color=n.create_subscription<ColorRGBA>("leds/color",1,[this](ColorRGBA::SharedPtr m){
            for(float v:{m->r,m->g,m->b}) if(!std::isfinite(v) || v<0 || v>1) return;
            int r=std::lround(m->r*255),g=std::lround(m->g*255),b=std::lround(m->b*255);
            int status=bus.display(s1::led_payload("all",r,g,b,(r||g||b)?"on":"off",255));
            reply("{\"led_status\":"+std::to_string(status)+"}");
        });
        gimbal=std::make_unique<Gimbal>(bus,[this](const std::string& status){ reply(status); });
        turret=n.create_subscription<GimbalCommand>("cmd_gimbal",1,[this](GimbalCommand::SharedPtr m){
            // ROS rad/s about the URDF axes to the SDK's deg/s: +yaw right, +pitch up.
            const double yaw=-m->yaw_speed*180/3.141592653589793,pitch=-m->pitch_speed*180/3.141592653589793;
            if(!std::isfinite(yaw) || !std::isfinite(pitch) || !(yaw || pitch)) return gimbal->command("STOP");
            const double scale=std::max({1.,std::abs(yaw)/s1::gimbal_max_dps,std::abs(pitch)/s1::gimbal_max_dps});
            std::ostringstream out;
            out.imbue(std::locale::classic());
            out<<"SPEED "<<yaw/scale<<" "<<pitch/scale;
            gimbal->command(out.str());
        });
    }
    void authorize(bool allowed) {
        std::lock_guard<std::mutex> lock(mutex);
        until=allowed ? Clock::now()+std::chrono::milliseconds(400) : Clock::time_point{};
        gimbal->authorize(until);
        if(!allowed) drive.reset();
    }
};
}
