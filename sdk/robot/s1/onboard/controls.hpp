#pragma once
#include "bench_drive.hpp"
#include "indicators.hpp"
#include "turret.hpp"
#include "follow_rates.hpp"  // /sdk/robot/s1
#include "gimbal_travel.hpp"  // /sdk/robot/s1
#include "motion_source.hpp"  // /sdk/robot/s1
#include <geometry_msgs/msg/twist.hpp>
#include <geometry_msgs/msg/twist_stamped.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>
#include <robomaster_msgs/msg/gimbal_command.hpp>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <thread>

namespace onboard {
using geometry_msgs::msg::Twist;
using geometry_msgs::msg::TwistStamped;
using std_msgs::msg::ColorRGBA;
using std_msgs::msg::Float64MultiArray;
using std_msgs::msg::String;
using robomaster_msgs::msg::GimbalCommand;
inline constexpr char lease_required[]=R"({"applied":false,"error":"bench session required"})";
inline constexpr char resident_refused[]=
    R"({"applied":false,"error":"resident app: motion stopped or another session is driving"})";

// cmd_gimbal has its own thread and mutex: the mode change waits up to 65 ms for its
// acknowledgement and must not delay a wheel command. Only the newest command is kept.
class Gimbal {
    using Clock=std::chrono::steady_clock;
    s1::SensorSubscription& bus;
    std::function<void(const std::string&)> reply;
    std::mutex mutex;
    std::condition_variable wake;
    std::string next;
    bool quit=false,restart=false;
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
            const bool release=std::exchange(restart,false);
            lock.unlock();
            // The destructor stops the gimbal.
            if(control && (release || !authorized())) control.reset();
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
    // release: give the gimbal back, nothing stays queued or moving (another source may drive now, or none does).
    void authorize(Clock::time_point value,bool release) {
        std::lock_guard<std::mutex> lock(mutex);
        until=value;
        if(release) { next.clear(); restart=true; }
    }
};

class Controls {
    using Clock=std::chrono::steady_clock;
    s1::SensorSubscription& bus;
    const s1::GimbalAngles& angles;  // newest gimbal angles, from the telemetry (sensors.hpp)
    std::mutex mutex;
    std::unique_ptr<s1::BenchDrive> drive;
    s1::Motion motion=s1::Motion::None;  // who may drive until `until`
    Clock::time_point until{};
    Clock::time_point resident_last{};   // newest motion command taken from a resident app
    Pub<String> ack;
    std::shared_ptr<rclcpp::Subscription<Twist>> velocity;
    std::shared_ptr<rclcpp::Subscription<TwistStamped>> follow;
    int64_t follow_stamp=0;  // newest accepted local/follow_rates
    s1::FollowRejectLog follow_refused;
    int follow_stops=0;
    std::shared_ptr<rclcpp::Subscription<ColorRGBA>> color;
    std::shared_ptr<rclcpp::Subscription<Float64MultiArray>> wheels;
    std::shared_ptr<rclcpp::Subscription<GimbalCommand>> turret;
    std::mutex ack_mutex;
    std::mutex resident_mutex;
    Clock::time_point resident_next{};
    std::unique_ptr<Gimbal> gimbal; // destroyed first: its thread uses the members above
    // Whether the sender may not drive now (motion_source.hpp). Its command is dropped and is not a stop
    // either: that would let it interrupt the source that may drive. A resident app is told at most 1/s.
    bool refused(const rclcpp::MessageInfo& info) {
        const auto now=Clock::now();
        const bool resident=s1::resident_publisher(info);
        {
            std::lock_guard<std::mutex> lock(mutex);
            const auto allowed=now<until ? motion : s1::Motion::None;
            if(allowed==(resident ? s1::Motion::Resident : s1::Motion::Session)) {
                if(resident) resident_last=now;
                return false;
            }
        }
        if(!resident) {
            reply(lease_required);
            return true;
        }
        {
            std::lock_guard<std::mutex> lock(resident_mutex);
            if(now<resident_next) return true;
            resident_next=now+std::chrono::seconds(1);
        }
        std::fprintf(stderr,"s1_telemetry: motion command of a resident app ignored (stopped, or a session is driving)\n");
        reply(resident_refused);
        return true;
    }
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
    Controls(rclcpp::Node& n, s1::SensorSubscription& s, const s1::GimbalAngles& a):bus(s),angles(a) {
        ack=n.create_publisher<String>("sdk/ack",5);
        velocity=n.create_subscription<Twist>("cmd_vel",1,[this](Twist::SharedPtr m,const rclcpp::MessageInfo& info){
            if(refused(info)) return;
            double x=m->linear.x,y=m->linear.y,w=m->angular.z;
            if(!std::isfinite(x)||!std::isfinite(y)||!std::isfinite(w)||
               m->linear.z || m->angular.x || m->angular.y) return apply("STOP");
            body(x,y,w);
        });
        // The timestamped command of an app, the same on every backend. A Native app's relay
        // turns it into cmd_vel and cmd_gimbal; a Zenoh app's arrives here. One check for both.
        follow=n.create_subscription<TwistStamped>("local/follow_rates",1,[this](TwistStamped::SharedPtr m,
                                                                               const rclcpp::MessageInfo& info){
            if(refused(info)) return;
            const auto now=std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::system_clock::now().time_since_epoch()).count();
            const auto rates=s1::follow_rates(*m,now,follow_stamp);
            follow_refused(rates,"s1_telemetry");  // still a stop, but say why (throttled)
            body(rates.vx,rates.vy,rates.wz);
            // As the relay does: a stopped head gets three stops, then silence.
            if(rates.yaw || rates.pitch) follow_stops=0;
            if(follow_stops<3) turn(rates.yaw,rates.pitch);
            if(!rates.yaw && !rates.pitch && follow_stops<3) ++follow_stops;
        });
        wheels=n.create_subscription<Float64MultiArray>("sdk/cmd_wheels",1,[this](Float64MultiArray::SharedPtr m,
                                                                            const rclcpp::MessageInfo& info){
            if(refused(info)) return;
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
        turret=n.create_subscription<GimbalCommand>("cmd_gimbal",1,[this](GimbalCommand::SharedPtr m,
                                                                     const rclcpp::MessageInfo& info){
            if(refused(info)) return;
            turn(m->yaw_speed,m->pitch_speed);
        });
    }
    // Chassis velocity in the body frame, m/s and rad/s. All zero stops.
    void body(double x,double y,double w) {
        if(!(x||y||w)) return apply("STOP");
        auto velocity=s1::body_command(x,y,w);
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out<<"DRIVE "<<velocity[0]<<" "<<velocity[1]<<" "<<velocity[2];
        apply(out.str());
    }
    // Gimbal rates in ROS rad/s about the URDF axes. Both zero, or not finite, stops.
    // Every gimbal command of an app passes here (cmd_gimbal, and follow_rates directly or through the relay
    // of a Native app as cmd_gimbal): near an end of the travel, the part that would go further out is zero.
    void turn(double yaw_speed,double pitch_speed) {
        angles.limit(yaw_speed,pitch_speed);
        // To the SDK's deg/s: +yaw right, +pitch up.
        const double yaw=-yaw_speed*180/3.141592653589793,pitch=-pitch_speed*180/3.141592653589793;
        if(!std::isfinite(yaw) || !std::isfinite(pitch) || !(yaw || pitch)) return gimbal->command("STOP");
        const double scale=std::max({1.,std::abs(yaw)/s1::gimbal_max_dps,std::abs(pitch)/s1::gimbal_max_dps});
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out<<"SPEED "<<yaw/scale<<" "<<pitch/scale;
        gimbal->command(out.str());
    }
    void authorize(s1::Motion value) {
        std::lock_guard<std::mutex> lock(mutex);
        const auto now=Clock::now();
        // A session ends with its lease. The permission of the resident apps does not, so the SDK mode of the
        // chassis and the gimbal is given back once they have sent no motion for a second.
        const bool idle=value==s1::Motion::Resident && now-resident_last>=std::chrono::seconds(1);
        const bool release=value!=motion || value==s1::Motion::None || idle;
        motion=value;
        until=value!=s1::Motion::None ? now+std::chrono::milliseconds(400) : Clock::time_point{};
        gimbal->authorize(until,release);
        if(release) drive.reset();  // stops the wheels
    }
    // A session is open, or a resident app has sent motion within the last second: poll fast.
    bool busy() {
        std::lock_guard<std::mutex> lock(mutex);
        return motion==s1::Motion::Session ||
            (motion==s1::Motion::Resident && Clock::now()-resident_last<std::chrono::seconds(1));
    }
};
}
