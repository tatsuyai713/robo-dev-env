#include <microduck/dynamixel.hpp>
using namespace microduck::io;
int main() {
    require(packet(1, {1}) == Bytes{255, 255, 253, 0, 1, 3, 0, 1, 0x19, 0x4e}, "ping CRC");
    Sample s;
    Block b{0, 0, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0, 8, 0, 0};
    servo(s, 0, b);
    require(s.q[0] == 0 && s.ma[0] == 1 && s.dq[0] < 0, "servo");
    require(half(0x3c00) == 1 && half(0xbc00) == -1, "binary16");
    Imu imu(false);
    b = {0, 0, 0, 0, 100, 0, 0, 0, 0xa8, 0x39, 0, 0};
    for (int i = 0; i < 25; i++)
        imu.decode(s, b);
    require(s.ready && s.gravity[2] < -.99 && s.gyro[0] > .03, "mount");
    try {
        imu.decode(s, b);
        return 1;
    } catch (const std::runtime_error &) {
    }
    Mock mock;
    s = mock.read();
    check_sensors(s);
    s.voltage[4] = 5;
    try {
        check_sensors(s);
        return 1;
    } catch (const std::runtime_error &) {
    }
    s = mock.read();
    s.q[9] = 1;
    try {
        validate(s.q);
        return 1;
    } catch (const std::runtime_error &) {
    }
}
