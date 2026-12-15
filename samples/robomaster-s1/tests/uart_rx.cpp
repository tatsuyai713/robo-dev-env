#include <s1/uart_rx.hpp>
#include <cstdlib>
#include <vector>

static void check(bool ok) { if (!ok) std::abort(); }

int main() {
    // Synthetic golden frames encoded independently using the Python CRC.
    const std::uint8_t packet[] = {
        85, 164, 4, 111, 9, 201, 42, 255, 0, 72, 8, 8, 10, 255, 255, 12,
        0, 0, 128, 255, 127, 1, 0, 2, 0, 128, 13, 0, 125, 1, 0, 0,
        0, 12, 0, 0, 0, 255, 0, 0, 0, 1, 0, 0, 240, 101, 102, 103,
        104, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 128, 63, 0, 0, 0, 192, 0, 0, 64,
        64, 0, 0, 128, 192, 0, 0, 160, 64, 0, 0, 192, 192, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 57, 48, 236, 255, 192, 29, 254, 255,
        91, 3, 36, 150,
    };
    static_assert(sizeof(packet) == 164);
    // First CRC-verified UART3 motion packet recorded on the L1860.
    const std::uint8_t chassis_packet[] = {
        85, 176, 4, 184, 3, 9, 18, 219, 32, 72, 8, 0, 0, 228, 135, 17,
        0, 223, 211, 122, 68, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        0, 0, 0, 48, 175, 103, 186, 215, 54, 205, 186, 0, 0, 0, 0, 91,
        123, 106, 186, 23, 107, 204, 186, 0, 0, 0, 0, 255, 255, 0, 0, 2,
        0, 3, 0, 144, 76, 242, 67, 237, 112, 22, 31, 188, 132, 10, 0, 183,
        132, 10, 0, 185, 132, 10, 0, 186, 132, 10, 0, 0, 0, 0, 0, 59,
        47, 41, 1, 130, 252, 255, 255, 87, 0, 133, 130, 152, 62, 197, 48, 134,
        189, 0, 0, 0, 0, 97, 90, 97, 59, 36, 24, 193, 59, 151, 202, 127,
        191, 205, 207, 34, 59, 150, 79, 79, 59, 88, 9, 254, 186, 1, 0, 0,
        0, 130, 87, 200, 62, 184, 188, 139, 190, 42, 172, 200, 190, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 113, 51,
    };
    static_assert(sizeof(chassis_packet) == 176);
    for (std::size_t n = 0; n < sizeof(chassis_packet); ++n) {
        s1::UartRx parser;
        const auto inspect = [](s1::UartFrame f) {
            auto m = f.motion();
            check(m && m->chassis_valid && m->chassis_time_raw == 1148900);
            check(m->chassis_time_us_raw == 1148900319);
            check(m->speed_raw[0] == -1 && m->angle_raw[2] == 28909);
            check(m->time_raw[0] == 689340 && m->time_raw[3] == 689338);
            check(m->status_raw[2] == 0 && m->chassis_status_raw == 1);
            check(m->accel_raw[2] && std::abs(*m->accel_raw[2] + .999185f) < 1e-6f);
            check(m->gyro_raw[0] && std::abs(*m->gyro_raw[0] - .0024843f) < 1e-6f);
            check(m->position_raw[0] && std::abs(*m->position_raw[0] - .297871f) < 1e-6f);
            check(m->velocity_raw[1] && std::abs(*m->velocity_raw[1] + .0015657f) < 1e-6f);
            check(m->yaw_pitch_roll_raw[0] && std::abs(*m->yaw_pitch_roll_raw[0] - .391293f) < 1e-6f);
            check(m->voltage_raw == 12091 && m->temp_raw == 297 && m->current_raw == -894);
            check(m->percent == 87 && m->battery_status == 0);
            std::vector<std::uint8_t> changed(f.payload,f.payload+f.payload_size);
            f.payload=changed.data();
            changed[1]=1;
            check(f.motion() && f.motion()->msg_id==1);
            changed[0]=2;
            check(!f.motion());
            changed[0]=0;
            f.receiver = 0xc9;
            check(!f.motion());
            f.receiver = 9;
            f.payload_size = 43;
            check(!f.motion());
        };
        parser.feed(chassis_packet, n, inspect);
        parser.feed(chassis_packet + n, sizeof(chassis_packet) - n, inspect);
        check(parser.valid() == 1 && !parser.pending());
    }
    // First measurement from a second L1860 capture, battery first.
    std::uint8_t live[] = {
        0, 1, 230, 38, 24, 0, 237, 245, 87, 94, 0, 0, 0, 0, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 183, 227, 123, 57, 29, 79, 83, 58,
        0, 0, 0, 0, 0, 11, 129, 57, 88, 215, 82, 58, 0, 0, 0, 0,
        172, 46, 44, 1, 124, 252, 255, 255, 82, 0, 251, 255, 1, 0, 250, 255,
        1, 0, 210, 76, 242, 67, 238, 112, 21, 31, 189, 125, 14, 0, 185, 125,
        14, 0, 186, 125, 14, 0, 188, 125, 14, 0, 0, 0, 0, 0, 176, 131,
        152, 62, 25, 30, 132, 189, 0, 0, 0, 0, 23, 243, 135, 59, 206, 240,
        194, 59, 62, 27, 128, 191, 70, 154, 175, 186, 97, 80, 158, 59, 158, 183,
        115, 187, 1, 0, 0, 0, 196, 75, 215, 62, 113, 134, 54, 190, 169, 252,
        254, 190, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        0, 0, 0,
    };
    static_assert(sizeof(live) == 163);
    s1::UartFrame direct{3,9,35848,0x20,0x48,8,live,sizeof(live)};
    for (std::uint8_t id : {0, 1, 42}) {
        live[1] = id;
        auto m = direct.motion();
        check(m && m->msg_id == id && m->temp_raw == 300 && m->percent == 82);
        check(m->voltage_raw == 11948 && m->current_raw == -900);
        check(m->speed_raw[0] == -5 && m->angle_raw[0] == 19666);
        check(m->time_raw[0] == 949693 && m->time_raw[3] == 949692);
    }
    auto put = [&](unsigned off, std::uint32_t v, unsigned n = 2) {
        for (unsigned i = 0; i < n; ++i) live[off + i] = (v >> (8 * i)) & 255;
    };
    put(74, 0xffffffffu, 4);
    put(78, 0, 4);
    put(82, 50, 4);
    put(86, 99, 4);
    check(direct.motion().has_value());
    put(86, 100, 4); // 101 from 0xffffffff
    check(!direct.motion());
    put(86, 99, 4);
    for (auto bad : {6999, 16001}) {
        put(48, bad);
        check(!direct.motion());
    }
    put(48, 7000);
    for (auto bad : {-501, 1201}) {
        put(50, bad);
        check(!direct.motion());
    }
    put(50, -500);
    live[56] = 101;
    check(!direct.motion());
    live[56] = 100;
    check(direct.motion().has_value());
    // Both interpretations satisfy all checks. Never guess based on ID.
    std::fill(live + 48, live + 94, 0);
    put(48, 12000);
    // High halves of the second layout's clocks are low halves in the first.
    for (int offset = 64; offset <= 88; offset += 4) put(offset, 12000);
    check(s1::uart_detail::plausible(live + 48, live + 84));
    check(s1::uart_detail::plausible(live + 58, live + 48));
    check(!direct.motion());
    const auto verify = [](const s1::UartFrame& f) {
        check(f.sender == 9 && f.receiver == 201 && f.wire_seq == 0xff2a);
        auto m = f.motion();
        check(m && m->chassis_valid && m->mode == 8 && m->msg_id == 10);
        check(m->speed_raw[2] == -32768 && m->angle_raw[3] == 32000);
        check(m->time_raw[3] == 0xf0000001u && m->status_raw[1] == 102);
        check(m->accel_raw[1] == -2.f && m->gyro_raw[2] == -6.f);
        check(m->voltage_raw == 12345 && m->temp_raw == -20 && m->current_raw == -123456);
        check(m->percent == 91 && m->battery_status == 3);
    };
    for (std::size_t n = 0; n < sizeof(packet); ++n) {
        s1::UartRx rx;
        rx.feed(packet, n, verify);
        check(rx.valid() == 0 && rx.pending() == n);
        rx.feed(packet + n, sizeof(packet) - n, verify);
        check(rx.valid() == 1 && !rx.pending());
    }
    s1::UartRx rx;
    std::vector<std::uint8_t> bytes(8192, 0x55);
    bytes.insert(bytes.end(), packet, packet + sizeof(packet));
    bytes.back() ^= 1;
    for (unsigned i = 0; i < 500; ++i)
        bytes.insert(bytes.end(), packet, packet + sizeof(packet));
    rx.feed(bytes.data(), bytes.size(), verify);
    check(rx.corrupt() == 1 && rx.valid() == 500 && !rx.pending());
    rx.reset();
    const std::uint8_t empty[] = {0x55,13,4,0x33,9,201,42,255,0,72,8,0xde,0x4a};
    for (auto byte : empty)
        rx.feed(&byte, 1, [](const s1::UartFrame& frame) { check(!frame.motion()); });
    check(rx.valid() == 1 && !rx.corrupt() && !rx.pending());
    // A maximum-length frame immediately followed by another frame may
    // require multiple internal buffer refills within one feed call.
    std::vector<std::uint8_t> largest(1023, 0);
    largest[0] = 0x55;
    largest[1] = 0xff;
    largest[2] = 7;
    largest[3] = 0xd9;
    largest[1021] = 0xb5;
    largest[1022] = 0xdd;
    largest.insert(largest.end(), packet, packet + sizeof(packet));
    rx.feed(largest.data(), largest.size(), [&](const s1::UartFrame& f) {
        if (f.payload_size == 1010) check(!f.motion());
        else verify(f);
    });
    check(rx.valid() == 3 && !rx.pending());
    std::uint8_t blank[151]{};
    blank[114] = 9;
    s1::UartFrame frame{9,201,0,0,72,8,blank,151};
    check(!frame.motion()->chassis_valid);
    blank[77] = 0x7f;
    blank[76] = 0x80;
    check(!frame.motion()->accel_raw[0]);
    for (auto flag : {1, 128}) {
        frame.flags = flag;
        check(!frame.motion());
    }
}
