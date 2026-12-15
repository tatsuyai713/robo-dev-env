#include <s1/agent_session.hpp>

int main(int argc, char** argv) {
    std::signal(SIGPIPE, SIG_IGN);
    const bool allow=argc==3 && std::string(argv[2])=="--bench";
    const bool launch=argc==3 && std::string(argv[2])=="--launcher";
    if (argc!=2 && !allow && !launch) return 2;
    const std::string token(argv[1]);
    if (token.size() != 32 || token.find_first_not_of("0123456789abcdef") != std::string::npos)
        return 2;

    const auto start = Clock::now();
    const auto accept_until = start + 15s;
    const int listener = socket(AF_INET, SOCK_STREAM, 0);
    if (listener < 0) { std::perror("socket"); return 1; }
    const int reuse = 1;
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse)) ||
        fcntl(listener, F_SETFL, O_NONBLOCK) ||
        bind(listener, reinterpret_cast<sockaddr*>(&address), sizeof(address)) ||
        listen(listener, 4)) {
        std::perror("loopback listener");
        close(listener);
        return 1;
    }

    while (ready(listener, POLLIN, accept_until)) {
        const int fd = accept(listener, nullptr, nullptr);
        if (fd < 0 && (errno == EINTR || errno == EAGAIN || errno == ECONNABORTED)) continue;
        if (fd < 0) { std::perror("accept"); close(listener); return 1; }
        std::string hello;
        if (line(fd, hello, std::min(accept_until, Clock::now() + 1s)) && hello == "HELLO " + token) {
            close(listener);
            serve(fd, start + 1h,allow,launch);
            close(fd);
            return 0;
        }
        close(fd);
    }
    close(listener);
    return 0;
}
