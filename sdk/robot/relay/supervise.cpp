// Link into a Native app with -Wl,--wrap=main. The only child is its packaged Zenoh relay.
#include "contract.hpp"
#include <cerrno>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <limits.h>
#include <mutex>
#include <poll.h>
#include <string>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>

#if (defined(__aarch64__) && !defined(__ANDROID__)) || defined(RELAY_TEST_SECCOMP)
#include <cstddef>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#endif

extern "C" int __real_main(int, char**);

namespace {
using namespace std::chrono_literals;

// The Duck unit permits AF_UNIX for Native IPC. Narrow it to datagrams for both
// executables. Native uses SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC.
bool restrict_sockets() {
#if (defined(__aarch64__) && !defined(__ANDROID__)) || defined(RELAY_TEST_SECCOMP)
#ifdef __aarch64__
    constexpr unsigned arch = AUDIT_ARCH_AARCH64;
#else
    constexpr unsigned arch = AUDIT_ARCH_X86_64; // isolated SIL test
#endif
    sock_filter rules[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, arch, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, nr)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_socket, 1, 0),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_socketpair, 0, 6),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, args[0])),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AF_UNIX, 0, 4),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, args[1])),
        BPF_STMT(BPF_ALU | BPF_AND | BPF_K, ~unsigned(SOCK_CLOEXEC | SOCK_NONBLOCK)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SOCK_DGRAM, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    sock_fprog program{sizeof(rules) / sizeof(*rules), rules};
    return prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0 &&
           prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program, 0, 0) == 0;
#else
    return true;
#endif
}

bool ready(int fd) {
    pollfd event{fd, POLLIN, 0};
    const auto deadline = std::chrono::steady_clock::now() + 15s;
    for (;;) {
        auto left = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - std::chrono::steady_clock::now());
        if (left.count() <= 0) return false;
        int result = poll(&event, 1, static_cast<int>(left.count()));
        if (result < 0 && errno == EINTR) continue;
        char value[sizeof relay_ready];
        return result > 0 && (event.revents & POLLIN) &&
               read(fd, value, sizeof value) == sizeof value &&
               std::memcmp(value, relay_ready, sizeof value) == 0;
    }
}

void reap(pid_t child) {
    while (waitpid(child, nullptr, 0) < 0 && errno == EINTR) {}
}

pid_t start() {
#ifdef __ANDROID__
    if (!getenv("LWRCL_NATIVE_CONFIG") && !getenv("LWRCL_IPC_DIR")) {
        const char* home = getenv("HOME");
        if (!home || home[0] != '/' || access(home, W_OK | X_OK) ||
            setenv("LWRCL_IPC_DIR", (std::string(home) + "/ipc").c_str(), 1)) return -1;
    }
#endif
    char path[PATH_MAX];
    const auto length = readlink("/proc/self/exe", path, sizeof(path));
    if (length <= 0 || length == sizeof(path)) return -1;
    const std::string exe(path, length);
    const auto companion = exe.substr(0, exe.rfind('/')) + "/../lib/onboard_relay";
    // S1 installs lib/ as 0600. Check and execute the same file, even if a release is swapped.
    const int binary = open(companion.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (binary < 0) return -1;
    struct stat info{};
    int channel[2];
    if (fstat(binary, &info) || !S_ISREG(info.st_mode) || info.st_uid != geteuid() ||
        info.st_nlink != 1 || fchmod(binary, 0700) || pipe(channel)) {
        close(binary);
        return -1;
    }
    const auto fd_path = "/proc/self/fd/" + std::to_string(binary);
    const auto fd_number = std::to_string(channel[1]);
    const pid_t parent = getpid();
    const pid_t child = fork();
    if (child == 0) {
        close(channel[0]);
        if (prctl(PR_SET_PDEATHSIG, SIGKILL, 0, 0, 0) || getppid() != parent) _exit(126);
        execl(fd_path.c_str(), companion.c_str(), "--ready-fd", fd_number.c_str(), nullptr);
        _exit(127);
    }
    close(binary);
    close(channel[1]);
    const bool started = child > 0 && ready(channel[0]);
    close(channel[0]);
    if (!started && child > 0) {
        kill(child, SIGKILL);
        reap(child);
    }
    return started ? child : -1;
}
} // namespace

extern "C" int __wrap_main(int argc, char** argv) {
    if (!restrict_sockets()) {
        std::perror("Native socket restrictions");
        return 70;
    }
    if (argc > 1 && !std::strcmp(argv[1], "--self-test")) return __real_main(argc, argv);
    if (std::signal(SIGCHLD, SIG_DFL) == SIG_ERR) return 70;
    const pid_t child = start();
    if (child < 0) {
        std::fputs("onboard_relay: startup failed, Native app not started\n", stderr);
        return 70;
    }

    std::mutex mutex;
    std::condition_variable changed;
    bool stopping = false, exited = false, failed = false;
    std::thread monitor([&] {
        // Leave the PID reserved until the owner has finished signalling the relay.
        siginfo_t status{};
        while (waitid(P_PID, child, &status, WEXITED | WNOWAIT) < 0 && errno == EINTR) {}
        std::unique_lock<std::mutex> lock(mutex);
        exited = true;
        changed.notify_one();
        if (!stopping) {
            failed = true;
            std::fputs("onboard_relay: unexpected exit, stopping Native app\n", stderr);
            kill(getpid(), SIGTERM);
            if (!changed.wait_for(lock, 2s, [&] { return stopping; })) _exit(70);
        }
    });
    const int result = __real_main(argc, argv);
    {
        std::unique_lock<std::mutex> lock(mutex);
        stopping = true;
        changed.notify_one();
        if (!exited) {
            kill(child, SIGTERM);
            if (!changed.wait_for(lock, 2s, [&] { return exited; })) kill(child, SIGKILL);
        }
    }
    monitor.join();
    reap(child);
    return failed ? 70 : result;
}
