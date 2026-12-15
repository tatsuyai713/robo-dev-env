#include <s1/wifi/internal_ipc.hpp>
#include <unistd.h>
#include <iostream>
#include <thread>
#include <vector>

void check(bool ok) {
    if(!ok) throw std::runtime_error("IPC verification failed");
}
int main() {
    auto handler=[](s1::Query op)->std::string {
        if(op==s1::Query::System) return std::string(9000,'x');
        return op==s1::Query::Raw?"{\"rx\":42}":"{}";
    };
    int fds[2];
    check(!socketpair(AF_UNIX,SOCK_SEQPACKET,0,fds));
    std::thread service([&]{s1::ipc::dispatch(fds[1],handler);close(fds[1]);});
    for(auto bytes:std::vector<std::vector<unsigned char>>{{1},{1,0},{1,255},{2,1},{1,2,3},{1,5}}) {
        check(send(fds[0],bytes.data(),bytes.size(),0)==ssize_t(bytes.size()));
        char response[16];
        check(recv(fds[0],response,sizeof response,0)==4);
        check(std::string(response,4)=="null");
    }
    check(s1::ipc::query(fds[0],s1::Query::Raw)=="{\"rx\":42}");
    close(fds[0]);
    service.join();
}
