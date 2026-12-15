// Read only the current single-plane capture format and driver format list.
#include <s1/nv12_layout.hpp>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <string>
#include <sys/ioctl.h>
#include <unistd.h>
#include <vector>

namespace {
bool query(int fd, unsigned long op, void* arg) {
    int rc;
    do { rc = ioctl(fd, op, arg); } while (rc < 0 && errno == EINTR);
    return rc >= 0;
}

// Preserve the four bytes in little-endian order, including spaces.
std::string fourcc(std::uint32_t code) {
    std::string text = "\"";
    for (int i = 0; i < 4; ++i, code >>= 8) {
        const unsigned byte = code & 255;
        if (byte >= 32 && byte < 127 && byte != '"' && byte != '\\') {
            text += static_cast<char>(byte);
        } else {
            char escaped[7];
            std::snprintf(escaped, sizeof(escaped), "\\u%04x", byte);
            text += escaped;
        }
    }
    return text + '"';
}

struct Device {
    int fd;
    ~Device() { if (fd >= 0) close(fd); }
};
} // namespace

int main() {
    alarm(4);
    Device dev{open("/dev/video0", O_RDONLY | O_NONBLOCK | O_CLOEXEC)};
    v4l2_capability cap{};
    v4l2_format current{};
    std::vector<std::uint32_t> formats;
    bool valid = false;
    const auto finish = [&](const char* reason, int err) {
        std::printf("{\"source\":\"/dev/video0\",");
        if (valid) {
            const auto& pix = current.fmt.pix;
            std::printf("\"pixfmt\":%s,\"width\":%u,\"height\":%u,",
                        fourcc(pix.pixelformat).c_str(), pix.width, pix.height);
            const bool nv12 = pix.pixelformat == V4L2_PIX_FMT_NV12;
            const char* issue = nv12 ? s1::Nv12Layout::capture_error(
                pix.width, pix.height, pix.bytesperline, pix.sizeimage) : "unsupported_format";
            std::printf("\"bytesperline\":%u,\"sizeimage\":%u,",
                        pix.bytesperline, pix.sizeimage);
            if (nv12 && pix.width == s1::Nv12Layout::width && pix.height == s1::Nv12Layout::height
                && s1::Nv12Layout::valid_stride(pix.bytesperline))
                std::printf("\"nv12_required_bytes\":%zu,", s1::Nv12Layout::required(pix.bytesperline));
            if (issue) std::printf("\"nv12_layout_error\":\"%s\",", issue);
            else std::printf("\"nv12_layout_error\":null,");
        } else {
            std::printf("\"pixfmt\":null,\"width\":null,\"height\":null,");
        }
        std::printf("\"formats\":[");
        for (std::size_t i = 0; i < formats.size(); ++i)
            std::printf("%s%s", i ? "," : "", fourcc(formats[i]).c_str());
        if (reason) {
            std::printf("],\"reason\":\"%s\",\"errno\":%d}\n", reason, err);
            return 1;
        }
        std::printf("],\"reason\":null,\"errno\":0}\n");
        return 0;
    };
    if (dev.fd < 0) return finish("open", errno);
    if (!query(dev.fd, VIDIOC_QUERYCAP, &cap)) return finish("VIDIOC_QUERYCAP", errno);
    const auto caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS) ? cap.device_caps : cap.capabilities;
    if (!(caps & V4L2_CAP_VIDEO_CAPTURE)) return finish("no_single_plane_capture", 0);
    current.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    if (!query(dev.fd, VIDIOC_G_FMT, &current)) return finish("VIDIOC_G_FMT", errno);
    valid = true;
    for (unsigned index = 0; index < 256; ++index) {
        v4l2_fmtdesc desc{};
        desc.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        desc.index = index;
        if (!query(dev.fd, VIDIOC_ENUM_FMT, &desc)) {
            if (errno == EINVAL) return formats.empty() ? finish("no_formats", EINVAL) : finish(nullptr, 0);
            return finish("VIDIOC_ENUM_FMT", errno);
        }
        formats.push_back(desc.pixelformat);
    }
    return finish("format_limit", 0);
}
