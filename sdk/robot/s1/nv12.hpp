#pragma once
#include "nv12_layout.hpp"
#include <cerrno>
#include <cstdio>
#include <chrono>
#include <cstdint>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdexcept>
#include <system_error>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <vector>

namespace s1 {
namespace nv12_detail {
struct Device {
    int fd = open("/dev/video0", O_RDWR | O_NONBLOCK | O_CLOEXEC);
    v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    bool streaming = false;

    Device() {
        if (fd < 0) throw std::system_error(errno, std::generic_category(), "open video0");
    }
    Device(const Device&) = delete;
    Device& operator=(const Device&) = delete;
    int request(unsigned long op, void* arg) {
        int rc;
        do { rc = ioctl(fd, op, arg); } while (rc < 0 && errno == EINTR);
        return rc;
    }
    void checked(unsigned long op, void* arg, const char* name) {
        if (request(op, arg) < 0) throw std::system_error(errno, std::generic_category(), name);
    }
    ~Device() {
        if (streaming) request(VIDIOC_STREAMOFF, &type);
        close(fd);
    }
};

struct Mapping {
    void* addr = MAP_FAILED;
    std::size_t length = 0;
    Mapping() = default;
    Mapping(const Mapping&) = delete;
    Mapping& operator=(const Mapping&) = delete;
    ~Mapping() { if (addr != MAP_FAILED) munmap(addr, length); }
};
} // namespace nv12_detail

// A frame is borrowed only until the callback returns. UV begins at stride * 720.
// The caller owns the service pause/restore and must bound callback execution time.
template<class Callback>
void capture_nv12(unsigned frames, Callback&& callback) {
    using namespace nv12_detail;
    using namespace std::chrono;
    if (!frames || frames > 1800) throw std::invalid_argument("expected 1..1800 frames");
    // Close the stream first on exceptions, then release all mappings.
    std::vector<Mapping> maps(8);
    Device video;
    v4l2_capability cap{};
    video.checked(VIDIOC_QUERYCAP, &cap, "QUERYCAP");
    const auto caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS) ? cap.device_caps : cap.capabilities;
    if (!(caps & V4L2_CAP_VIDEO_CAPTURE) || !(caps & V4L2_CAP_STREAMING))
        throw std::runtime_error("requires single-plane streaming capture");
    v4l2_format fmt{};
    fmt.type = video.type;
    video.checked(VIDIOC_G_FMT, &fmt, "G_FMT");
    const auto& pix = fmt.fmt.pix;
    const unsigned stride = pix.bytesperline;
    if (pix.pixelformat != V4L2_PIX_FMT_NV12)
        throw std::runtime_error("expected NV12");
    if (const auto* reason = Nv12Layout::capture_error(pix.width, pix.height, stride, pix.sizeimage))
        throw std::runtime_error(reason);
    const auto required = Nv12Layout::required(stride);
    constexpr unsigned max_bytes = Nv12Layout::max_bytes;

    v4l2_requestbuffers req{};
    req.type = video.type;
    req.memory = V4L2_MEMORY_MMAP;
    req.count = 3;
    video.checked(VIDIOC_REQBUFS, &req, "REQBUFS");
    if (!req.count || req.count > maps.size()) throw std::runtime_error("invalid buffer count");
    for (unsigned i = 0; i < req.count; ++i) {
        v4l2_buffer b{};
        b.type = video.type;
        b.memory = V4L2_MEMORY_MMAP;
        b.index = i;
        video.checked(VIDIOC_QUERYBUF, &b, "QUERYBUF");
        if (b.index != i || b.length < pix.sizeimage || b.length > max_bytes)
            throw std::runtime_error("invalid NV12 mapping");
        auto& m = maps[i];
        m.length = b.length;
        m.addr = mmap(nullptr, m.length, PROT_READ | PROT_WRITE, MAP_SHARED, video.fd, b.m.offset);
        if (m.addr == MAP_FAILED) throw std::system_error(errno, std::generic_category(), "mmap");
        video.checked(VIDIOC_QBUF, &b, "initial QBUF");
    }
    video.checked(VIDIOC_STREAMON, &video.type, "STREAMON");
    video.streaming = true;
    for (unsigned i = 0; i < frames; ++i) {
        const auto deadline = steady_clock::now() + seconds(2);
        v4l2_buffer b{};
        for (;;) {
            const auto remaining = deadline - steady_clock::now();
            if (remaining <= steady_clock::duration::zero()) throw std::runtime_error("frame timeout");
            pollfd p{video.fd, POLLIN, 0};
            int rc = poll(&p, 1, static_cast<int>(duration_cast<milliseconds>(remaining).count()) + 1);
            if (rc < 0 && errno == EINTR) continue;
            if (rc < 0) throw std::system_error(errno, std::generic_category(), "poll");
            if (!rc) throw std::runtime_error("frame timeout");
            if (!(p.revents & POLLIN) || (p.revents & (POLLERR | POLLHUP | POLLNVAL)))
                throw std::runtime_error("capture device unavailable");
            b = {};
            b.type = video.type;
            b.memory = V4L2_MEMORY_MMAP;
            if (ioctl(video.fd, VIDIOC_DQBUF, &b) >= 0) break;
            if (errno != EAGAIN && errno != EINTR)
                throw std::system_error(errno, std::generic_category(), "DQBUF");
        }
        if (b.index >= req.count || (b.flags & V4L2_BUF_FLAG_ERROR) ||
            b.bytesused < required || b.bytesused > maps[b.index].length)
            throw std::runtime_error("invalid NV12 frame");
        callback(static_cast<const std::uint8_t*>(maps[b.index].addr), stride);
        video.checked(VIDIOC_QBUF, &b, "QBUF");
    }
    video.checked(VIDIOC_STREAMOFF, &video.type, "STREAMOFF");
    video.streaming = false;
}
} // namespace s1
