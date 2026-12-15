#pragma once
#include <netinet/in.h>
#include <fcntl.h>
#include <unistd.h>
#include <string>

// A session-local Zenoh TCP endpoint. Only the byte stream is forwarded.
// The only destination on the PC is its loopback rmw_zenoh router.
class TopicLink {
    int listener=-1,peer=-1;
    bool closed=false;
    std::string pending;
public:
    TopicLink()=default;
    TopicLink(const TopicLink&)=delete;
    ~TopicLink() {
        if(peer>=0) close(peer);
        if(listener>=0) close(listener);
    }
    std::string open() {
        listener=socket(AF_INET,SOCK_STREAM,0);
        sockaddr_in addr{};
        addr.sin_family=AF_INET;
        addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
        socklen_t n=sizeof addr;
        if(listener<0 || fcntl(listener,F_SETFL,O_NONBLOCK)<0 ||
           bind(listener,reinterpret_cast<sockaddr*>(&addr),n) || listen(listener,1) ||
           getsockname(listener,reinterpret_cast<sockaddr*>(&addr),&n)) return {};
        return "tcp/127.0.0.1:"+std::to_string(ntohs(addr.sin_port));
    }
    std::string exchange(const std::string& data) {
        if(closed) return "CLOSED\n";
        if(peer<0) {
            peer=accept(listener,nullptr,nullptr);
            if(peer<0) return "WAIT\n";
            close(listener);
            listener=-1;
        }
        pending+=data;
        if(pending.size()>262144) return "ERROR\n";
        if(!pending.empty()) {
            auto sent=send(peer,pending.data(),pending.size(),MSG_DONTWAIT|MSG_NOSIGNAL);
            if(sent>0) pending.erase(0,sent);
            else if(sent<0 && errno!=EAGAIN && errno!=EINTR) closed=true;
        }
        char buf[16384];
        auto n=recv(peer,buf,sizeof buf,MSG_DONTWAIT);
        if(n==0 || (n<0 && errno!=EAGAIN && errno!=EINTR)) closed=true;
        if(n<=0 && closed) return "CLOSED\n";
        std::string payload(buf,n>0?n:0);
        return std::to_string(payload.size())+"\n"+payload;
    }
};
