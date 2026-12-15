#include <s1/ros2_command.hpp>
#include <cstdlib>
#include <iostream>

struct Bus {
    std::vector<std::uint8_t> led;
    int result=0;
    int display(const std::vector<std::uint8_t>& data) { led=data; return result; }
};
struct Drive {
    std::string last;
    std::string apply(const std::string& command) { return last=command; }
};
void check(bool value, int line) {
    if (!value) {
        std::cerr << "failure at line " << line << '\n';
        std::abort();
    }
}
#define CHECK(expr) check((expr),__LINE__)
int main() {
    Bus bus;
    Drive drive;
    s1::WheelPreview calc;
    auto run = [&](const std::string& request) {
        return s1::ros2_command("ROS2 "+request,calc,drive,bus);
    };
    // Captured using rclpy.serialization.serialize_message, Jazzy/rmw_zenoh_cpp.
    const std::string vel = "CMD_VEL 000100009a9999999999b93f"+std::string(80,'0');
    const std::string wheels = "CMD_WHEELS 000100000000803e0000003e000080be000000be";
    const std::string color = "LED_COLOR 000100000000803f0000003fcdcccc3d00000000";
    CHECK(run("PREVIEW "+vel).find("\"rad_s\":[2,2,2,2]")!=std::string::npos);
    CHECK(run("PREVIEW "+wheels).find("\"rad_s\":[4,2,-4,-2]")!=std::string::npos);
    CHECK(run("PREVIEW "+color).find("\"applied\":false")!=std::string::npos);
    CHECK(drive.last.empty() && bus.led.empty());
    CHECK(run("OUTPUT "+vel).find("DRIVE 0.1")==0);
    CHECK(run("OUTPUT "+wheels)=="WHEELS 4 2 -4 -2");
    CHECK(run("OUTPUT CMD_WHEELS 000000003e8000003e000000be800000be000000")=="WHEELS 4 2 -4 -2");
    CHECK(run("OUTPUT CMD_VEL 00010000"+std::string(96,'0'))=="STOP");
    CHECK(run("OUTPUT CMD_WHEELS 00010000"+std::string(32,'0'))=="STOP");
    CHECK(run("OUTPUT "+color).find("\"rgb\":[255,128,26]")!=std::string::npos);
    CHECK(bus.led==s1::led_payload("all",255,128,26,"on",255));
    CHECK(bus.led.at(0)==0x3f && bus.led.at(4)==0xff);
    CHECK(run("OUTPUT LED_COLOR 00010000"+std::string(32,'0')).find("\"zone\":\"all\"")!=std::string::npos);
    CHECK(bus.led==s1::led_payload("all",0,0,0,"off",255));
    bus.result=-4;
    CHECK(run("OUTPUT "+color).find("\"applied\":false")!=std::string::npos);
    for (const auto& invalid : {vel+"00",vel+" extra",wheels.substr(0,wheels.size()-1),
              std::string("CMD_WHEELS 000100000000c07f0000003e000080be000000be"),
              std::string("CMD_WHEELS 000100000000z07f0000003e000080be000000be"),
              std::string("CMD_WHEELS 000300000000803e0000003e000080be000000be")}) {
        drive.last.clear();
        CHECK(run("OUTPUT "+invalid).find("invalid ROS")!=std::string::npos);
        CHECK(drive.last=="STOP");
    }
}
