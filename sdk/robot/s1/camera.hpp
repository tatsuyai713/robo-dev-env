#pragma once
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <poll.h>
#include <fcntl.h>
#include <unistd.h>
#include <cerrno>
#include <system_error>
#include <vector>
#include <string>

namespace s1 {
class Camera {
    int fd;
    static void check(int result, const char* what) {
        if (result < 0) throw std::system_error(errno, std::generic_category(), what);
    }
    void request(unsigned long op, void* arg, const char* what) {
        int rc;
        do { rc = ioctl(fd, op, arg); } while (rc < 0 && errno == EINTR);
        check(rc, what);
    }
public:
    explicit Camera(const char* path) : fd(open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC)) {
        check(fd, path);
    }
    Camera(const Camera&) = delete;
    Camera& operator=(const Camera&) = delete;
    ~Camera() { close(fd); }

    // One capture per handle. Keep the driver's current pixel format and resolution.
    std::vector<unsigned char> jpeg() {
        v4l2_capability cap{};
        request(VIDIOC_QUERYCAP, &cap, "QUERYCAP");
        auto flags = cap.capabilities & V4L2_CAP_DEVICE_CAPS ? cap.device_caps : cap.capabilities;
        if (!(flags & V4L2_CAP_VIDEO_CAPTURE) || !(flags & V4L2_CAP_STREAMING))
            throw std::runtime_error("Requires single-plane streaming capture");
        v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        v4l2_format fmt{};
        fmt.type = type;
        request(VIDIOC_G_FMT, &fmt, "G_FMT");
        auto code = fmt.fmt.pix.pixelformat;
        if (code != V4L2_PIX_FMT_MJPEG && code != V4L2_PIX_FMT_JPEG)
            throw std::runtime_error("Current format is not JPEG/MJPEG: " +
                std::string(reinterpret_cast<const char*>(&code),4));
        v4l2_requestbuffers buffers{};
        buffers.type = type;
        buffers.memory = V4L2_MEMORY_MMAP;
        buffers.count = 3;
        request(VIDIOC_REQBUFS, &buffers, "REQBUFS");
        if (!buffers.count || buffers.count > 16) throw std::runtime_error("Invalid buffer count");
        struct Mapping {
            void* addr = MAP_FAILED;
            size_t size = 0;
            ~Mapping() { if (addr != MAP_FAILED) munmap(addr,size); }
        };
        std::vector<Mapping> maps(buffers.count);
        v4l2_buffer b{};
        for (unsigned i=0; i<buffers.count; ++i) {
            b = {};
            b.type = type;
            b.memory = buffers.memory;
            b.index = i;
            request(VIDIOC_QUERYBUF,&b,"QUERYBUF");
            auto& m = maps[i];
            m.size = b.length;
            m.addr = mmap(nullptr,m.size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,b.m.offset);
            if (m.addr == MAP_FAILED) check(-1,"mmap");
            request(VIDIOC_QBUF,&b,"QBUF");
        }
        request(VIDIOC_STREAMON,&type,"STREAMON");
        struct Stream {
            int fd;
            v4l2_buf_type type;
            ~Stream() { ioctl(fd,VIDIOC_STREAMOFF,&type); }
        } stream{fd,type};
        pollfd p{fd,POLLIN,0};
        int rc = poll(&p,1,3000);
        check(rc,"poll");
        if (!rc) throw std::runtime_error("Capture timeout");
        request(VIDIOC_DQBUF,&b,"DQBUF");
        if (b.index >= maps.size() || b.bytesused > maps[b.index].size ||
            b.bytesused < 4 || (b.flags & V4L2_BUF_FLAG_ERROR))
            throw std::runtime_error("Invalid frame");
        auto data = static_cast<unsigned char*>(maps[b.index].addr);
        if (data[0]!=0xff || data[1]!=0xd8) throw std::runtime_error("Missing JPEG header");
        return {data,data+b.bytesused};
    }
};
}
