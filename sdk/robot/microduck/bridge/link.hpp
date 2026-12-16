#pragma once
// One JSON-RPC connection to robotd's Unix socket. Writes never block: a full
// socket buffer queues a bounded amount and then drops, so a stalled robotd
// cannot stall the caller. Reads go into a LineBuffer owned by one thread.
#include "frame.hpp"

#include <cerrno>
#include <cstring>
#include <mutex>
#include <string>
#include <string_view>
#include <fcntl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

namespace duck_bridge {

class Link {
public:
    enum class Sent { Ok, Queued, Dropped, Closed };

    explicit Link(std::string path) : path_(std::move(path)) { out_.reserve(kQueueLimit); }
    ~Link() { close(); }
    Link(const Link&) = delete;
    Link& operator=(const Link&) = delete;

    bool open(std::string& error) {
        close();
        sockaddr_un addr{};
        addr.sun_family = AF_UNIX;
        if (path_.size() >= sizeof addr.sun_path) { error = "socket path too long"; return false; }
        std::memcpy(addr.sun_path, path_.c_str(), path_.size() + 1);
        const int fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
        if (fd < 0) { error = std::strerror(errno); return false; }
        if (::connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof addr) != 0) {
            absent_ = errno == ENOENT || errno == ECONNREFUSED;
            error = path_ + ": " + std::strerror(errno);
            ::close(fd);
            return false;
        }
        absent_ = false;
        std::lock_guard<std::mutex> lock(mutex_);
        fd_ = fd;
        out_.clear();
        return true;
    }

    // The last open() failed because robotd is not listening (yet): no socket file,
    // or a stale one. Retrying that costs robotd nothing, so callers poll quickly.
    bool absent() const { return absent_; }

    void close() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (fd_ >= 0) ::close(fd_);
        fd_ = -1;
        out_.clear();
    }

    int fd() const { return fd_; }
    bool is_open() const { return fd_ >= 0; }

    // Thread-safe. A line must end with '\n'.
    Sent send(std::string_view line) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (fd_ < 0) return Sent::Closed;
        if (!out_.empty()) {
            if (out_.size() + line.size() > kQueueLimit) return Sent::Dropped;
            out_.append(line);
            return Sent::Queued;
        }
        std::size_t done = 0;
        while (done < line.size()) {
            const ssize_t n = ::send(fd_, line.data() + done, line.size() - done, MSG_DONTWAIT | MSG_NOSIGNAL);
            if (n > 0) { done += static_cast<std::size_t>(n); continue; }
            if (n < 0 && errno == EINTR) continue;
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) break;
            return Sent::Closed;  // the reader notices the broken connection
        }
        if (done == line.size()) return Sent::Ok;
        if (done == 0) return Sent::Dropped;  // nothing of it on the wire: framing is intact
        out_.append(line.substr(done));       // a partial line must be completed first
        return Sent::Queued;
    }

    bool pending_output() {
        std::lock_guard<std::mutex> lock(mutex_);
        return !out_.empty();
    }

    // Sends queued bytes. False when the connection broke.
    bool flush() {
        std::lock_guard<std::mutex> lock(mutex_);
        while (!out_.empty() && fd_ >= 0) {
            const ssize_t n = ::send(fd_, out_.data(), out_.size(), MSG_DONTWAIT | MSG_NOSIGNAL);
            if (n > 0) { out_.erase(0, static_cast<std::size_t>(n)); continue; }
            if (n < 0 && errno == EINTR) continue;
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return true;
            return false;
        }
        return true;
    }

    // Reads what is available. False on EOF or error.
    bool read_into(LineBuffer& buffer) {
        for (;;) {
            std::size_t room = 0;
            char* space = buffer.space(room);
            const ssize_t n = ::recv(fd_, space, room, MSG_DONTWAIT);
            if (n > 0) {
                buffer.commit(static_cast<std::size_t>(n));
                if (static_cast<std::size_t>(n) < room) return true;
                continue;
            }
            if (n == 0) return false;
            if (errno == EINTR) continue;
            return errno == EAGAIN || errno == EWOULDBLOCK;
        }
    }

    const std::string& path() const { return path_; }

private:
    static constexpr std::size_t kQueueLimit = 65536;
    std::string path_;
    std::mutex mutex_;
    int fd_ = -1;
    bool absent_ = false;
    std::string out_;
};

}  // namespace duck_bridge
