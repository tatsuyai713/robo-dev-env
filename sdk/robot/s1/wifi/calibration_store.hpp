#pragma once
#include "rectify.hpp"
#include <cerrno>
#include <cstdio>
#include <fcntl.h>
#include <string>
#include <sys/stat.h>
#include <unistd.h>

namespace capture {
// Coefficients for the live H.264 image. The paired client writes them as the
// app user. The root camera broker reads them before each viewing session, so
// treat the content as untrusted: regular file, bounded size, validated values.
constexpr const char* live_calibration="camera.calib";

inline std::string read_calibration(const std::string& path) {
    const int fd=open(path.c_str(),O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0) return {};
    struct stat st{};
    char data[257];
    ssize_t n=-1;
    if(!fstat(fd,&st) && S_ISREG(st.st_mode)) n=read(fd,data,sizeof data);
    close(fd);
    if(n<=0 || n==sizeof data) return {};
    std::string text(data,n);
    Calibration value{};
    return value.parse(text) && value.width==1280 ? text : std::string();
}
inline Calibration load_calibration(const std::string& path) {
    Calibration value{};
    const auto text=read_calibration(path);
    return !text.empty() && value.parse(text) ? value : Calibration{};
}
// "OFF" removes the file. Replace it atomically, a broker may be reading.
inline std::string store_calibration(const std::string& path,const std::string& text) {
    if(text=="OFF") return unlink(path.c_str()) && errno!=ENOENT ? "ERR storage\n" : "OK\n";
    Calibration value{};
    if(text.size()>256 || !value.parse(text) || value.width!=1280) return "ERR calibration\n";
    const auto temporary=path+".new";
    unlink(temporary.c_str());
    const int fd=open(temporary.c_str(),O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0) return "ERR storage\n";
    const bool written=write(fd,text.data(),text.size())==ssize_t(text.size()) && !fsync(fd);
    if(close(fd) || !written || rename(temporary.c_str(),path.c_str())) {
        unlink(temporary.c_str());
        return "ERR storage\n";
    }
    return "OK\n";
}
}
