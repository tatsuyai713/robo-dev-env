#pragma once
#include <cerrno>
#include <cstdint>
#include <mutex>
#include <poll.h>
#include <stdexcept>
#include <string>
#include <sys/socket.h>
#include <unistd.h>

namespace s1 {
// Internal only. Never inherited by the user app.
// Version 1 requests carry no paths, commands, device names or arbitrary arguments.
enum class Query : uint8_t { Identity=1, Services, Inputs, Raw, System };

namespace ipc {
constexpr size_t max_reply=8192;
inline bool allowed(uint8_t op) {
    return op>=uint8_t(Query::Identity) && op<=uint8_t(Query::System);
}
template<class Handler>
void dispatch(int fd, Handler handler) {
    for(;;) {
        uint8_t request[3]{};
        auto size=recv(fd,request,sizeof request,0);
        if(size<0 && errno==EINTR) continue;
        if(size<=0) return;
        std::string result;
        if(size==2 && request[0]==1 && allowed(request[1])) {
            try { result=handler(Query(request[1])); }
            catch(...) { result.clear(); }
        }
        if(result.empty() || result.size()>max_reply) result="null";
        if(send(fd,result.data(),result.size(),MSG_NOSIGNAL)!=ssize_t(result.size())) return;
    }
}

inline std::string query(int fd,Query op) {
    const uint8_t packet[]={1,uint8_t(op)};
    if(send(fd,packet,sizeof packet,MSG_NOSIGNAL|MSG_DONTWAIT)!=sizeof packet)
        throw std::runtime_error("S1 IPC unavailable");
    pollfd ready{fd,POLLIN,0};
    char data[max_reply+1];
    if(poll(&ready,1,1500)<=0) {
        shutdown(fd,SHUT_RDWR);  // Never accept a late response as the next one.
        throw std::runtime_error("S1 IPC timeout");
    }
    auto n=recv(fd,data,sizeof data,MSG_DONTWAIT);
    if(n<=0 || n>ssize_t(max_reply)) throw std::runtime_error("S1 IPC disconnected");
    std::string json(data,n);
    if(json=="null") throw std::runtime_error("S1 request rejected");
    return json;
}
} // namespace ipc

}
