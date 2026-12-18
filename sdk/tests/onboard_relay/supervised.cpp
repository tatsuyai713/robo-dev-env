#include <initializer_list>
#include <cassert>
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <sys/socket.h>
#include <unistd.h>

volatile sig_atomic_t stop = 0;

int main(int argc, char** argv) {
    for (int type : {int(SOCK_STREAM), int(SOCK_SEQPACKET), int(SOCK_RAW)}) {
        assert(socket(AF_UNIX, type | SOCK_NONBLOCK | SOCK_CLOEXEC, 0) < 0 && errno == EPERM);
        int pair[2];
        assert(socketpair(AF_UNIX, type, 0, pair) < 0 && errno == EPERM);
    }
    int local = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    assert(local >= 0);
    close(local);
    int inet = socket(AF_INET, SOCK_STREAM, 0);
    assert(inet >= 0);
    close(inet);
    if (argc == 2 && !std::strcmp(argv[1], "--self-test")) return 0;
    std::signal(SIGTERM, [](int) { stop = 1; });
    std::puts("app ready");
    std::fflush(stdout);
    while (!stop) usleep(20000);
    return 0;
}
