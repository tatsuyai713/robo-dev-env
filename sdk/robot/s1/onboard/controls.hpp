#pragma once
#include "bench_drive.hpp"
#include "indicators.hpp"
#include <geometry_msgs/msg/twist.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>
#include <mutex>

namespace onboard {
using geometry_msgs::msg::Twist;
using std_msgs::msg::ColorRGBA;
using std_msgs::msg::Float64MultiArray;
using std_msgs::msg::String;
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
    void reply(const std::string& status) {
        String m;
        m.data=status;
        ack->publish(m);
    }
    void apply(const std::string& line) {
        std::lock_guard<std::mutex> lock(mutex);
        if(Clock::now()>=until) {
            drive.reset();
            reply(R"({"applied":false,"error":"bench session required"})");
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
    }
    void authorize(bool allowed) {
        std::lock_guard<std::mutex> lock(mutex);
        until=allowed ? Clock::now()+std::chrono::milliseconds(400) : Clock::time_point{};
        if(!allowed) drive.reset();
    }
};
}
