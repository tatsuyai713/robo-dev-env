#pragma once
#include "joint_io.hpp"
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>
#include <vector>

namespace microduck::io {
using Bytes = std::vector<uint8_t>;
// Protocol 2.0, regular Sync Read (one status per ID). Length includes CRC.
inline uint16_t crc(const Bytes &data) {
    uint16_t c = 0;
    for (auto v : data) {
        c ^= uint16_t(v) << 8;
        for (int i = 0; i < 8; i++)
            c = uint16_t((c << 1) ^ ((c & 0x8000) ? 0x8005 : 0));
    }
    return c;
}
inline Bytes packet(uint8_t id, const Bytes &body) {
    Bytes p{0xff, 0xff, 0xfd, 0, id, 0, 0};
    for (auto v : body) {
        p.push_back(v);
        if (p.size() >= 10 && v == 0xfd && p[p.size() - 2] == 255 && p[p.size() - 3] == 255)
            p.push_back(0xfd);
    }
    size_t len = p.size() - 5;
    p[5] = len & 255;
    p[6] = len >> 8;
    auto c = crc(p);
    p.push_back(c & 255);
    p.push_back(c >> 8);
    return p;
}
class Serial {
    int fd;
    void transfer(uint8_t *p, size_t n, bool tx, int64_t end) {
        while (n) {
            const auto left = end - now();
            require(left > 0, "UART deadline");
            pollfd f{fd, short(tx ? POLLOUT : POLLIN), 0};
            int rc = poll(&f, 1, int((left + 999999) / 1000000));
            if (rc < 0 && errno == EINTR)
                continue;
            require(rc > 0 && (f.revents & f.events), "UART timeout or disconnect");
            ssize_t count = tx ? ::write(fd, p, n) : ::read(fd, p, n);
            if (count < 0 && (errno == EAGAIN || errno == EINTR))
                continue;
            require(count > 0, "UART transfer failed");
            n -= count;
            p += count;
        }
    }

  public:
    explicit Serial(const std::string &path) {
        fd = open(path.c_str(), O_RDWR | O_NOCTTY | O_CLOEXEC | O_NONBLOCK);
        require(fd >= 0, "open " + path + ": " + std::strerror(errno));
        try {
            require(flock(fd, LOCK_EX | LOCK_NB) == 0 && ioctl(fd, TIOCEXCL) == 0, "UART not exclusive");
            termios t{};
            require(tcgetattr(fd, &t) == 0, "not a tty");
            cfmakeraw(&t);
            t.c_cflag |= CLOCAL | CREAD;
            t.c_cflag &= ~(CSTOPB | CRTSCTS);
            require(cfsetspeed(&t, B1000000) == 0 && tcsetattr(fd, TCSANOW, &t) == 0, "UART setup");
            tcflush(fd, TCIFLUSH);
        } catch (...) {
            close(fd);
            throw;
        }
    }
    Serial(const Serial &) = delete;
    ~Serial() { close(fd); }
    void send(const Bytes &body) {
        auto p = packet(254, body);
        transfer(p.data(), p.size(), true, now() + 5000000);
    }
    Block reply(uint8_t id, int width, int64_t end) {
        Bytes p(7);
        transfer(p.data(), 7, false, end);
        require(p[0] == 255 && p[1] == 255 && p[2] == 253 && !p[3] && p[4] == id, "bad status header/ID");
        auto n = le16(&p[5]);
        require(n >= 4 && n <= 24, "bad status length");
        p.resize(n + 7);
        transfer(p.data() + 7, n, false, end);
        auto expected = le16(&p[p.size() - 2]);
        p.resize(p.size() - 2);
        require(crc(p) == expected, "status CRC");
        require(p[7] == 0x55 && p[8] == 0, "device fault ID " + std::to_string(id));
        Block out{};
        int count = 0;
        for (size_t j = 9; j < p.size(); j++) {
            require(count < width, "long status");
            out[count++] = p[j];
            if (p[j] == 253 && p[j - 1] == 255 && p[j - 2] == 255)
                require(++j < p.size() && p[j] == 253, "bad byte stuffing");
        }
        require(count == width, "short status");
        return out;
    }
};
class Dynamixel final : public JointIO {
    Serial serial;
    Imu imu;
    Sample s;
    bool permit, active = false;
    unsigned tick = 0;
    Joints origin{}, last{};
    std::array<Block, 15> read_all(uint8_t addr, uint8_t width, Block *inertial = nullptr) {
        Bytes req{0x82, addr, 0, width, 0};
        if (inertial)
            req.push_back(200);
        req.insert(req.end(), ids.begin(), ids.end());
        serial.send(req);
        auto end = now() + 12000000;
        if (inertial)
            *inertial = serial.reply(200, width, end);
        std::array<Block, 15> result{};
        for (int i = 0; i < 15; i++)
            result[i] = serial.reply(ids[i], width, end);
        return result;
    }
    void set_all(uint8_t addr, uint8_t value) {
        Bytes b{0x83, addr, 0, 1, 0};
        for (auto id : ids)
            b.insert(b.end(), {id, value});
        serial.send(b);
    }
    void positions(const Joints &q) {
        Bytes b{0x83, 116, 0, 4, 0};
        for (int i = 0; i < 15; i++) {
            uint32_t v = std::lround((q[i] + pi) * 4096 / (2 * pi));
            b.push_back(ids[i]);
            for (int k = 0; k < 4; k++)
                b.push_back((v >> (8 * k)) & 255);
        }
        serial.send(b);
        last = q;
    }

  public:
    Dynamixel(const std::string &port, bool beta, bool bench) : serial(port), imu(beta), permit(bench) {
        if (permit) {
            for (auto b : read_all(11, 1))
                require(b[0] == 3, "expected position mode");
            for (auto b : read_all(64, 1))
                require(b[0] == 0, "torque already on");
            for (auto b : read_all(70, 1))
                require(!b[0], "hardware error");
        }
    }
    Sample read() override {
        if (tick++ % 25 == 0) {
            auto slow = read_all(144, 3);
            for (int i = 0; i < 15; i++) {
                s.voltage[i] = le16(slow[i].data()) * .1;
                s.temperature[i] = slow[i][2];
            }
        }
        Block b{};
        auto blocks = read_all(124, 12, &b);
        imu.decode(s, b);
        for (int i = 0; i < 15; i++)
            servo(s, i, blocks[i]);
        if (active)
            check_sensors(s);
        return s;
    }
    void write(const Joints &q) override {
        require(permit, "read-only bus");
        check_sensors(s);
        validate(q);
        if (!active)
            origin = last = s.q;
        for (int i = 0; i < 15; i++) {
            require(std::abs(q[i] - origin[i]) <= .10 && std::abs(q[i] - last[i]) <= .025 &&
                        std::abs(q[i] - s.q[i]) <= .08,
                    "bench movement limit");
        }
        if (!active) {
            positions(s.q);
            active = true;
            set_all(64, 1);
            for (auto b : read_all(64, 1))
                require(b[0] == 1, "torque enable not confirmed");
        }
        positions(q);
    }
    void stop() override {
        if (active) {
            set_all(64, 0);
            for (auto b : read_all(64, 1))
                require(b[0] == 0, "torque release not confirmed");
            active = false;
        }
        permit = false;
    }
    ~Dynamixel() override {
        try {
            stop();
        } catch (const std::exception &err) {
            std::fprintf(stderr, "torque release failed: %s\n", err.what());
        } catch (...) {
        }
    }
};
} // namespace microduck::io
