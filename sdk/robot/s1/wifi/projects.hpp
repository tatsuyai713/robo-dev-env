#pragma once
#include "onboard.hpp"
#include <string>

namespace s1::projects {
// The paired TLS listener serializes requests. The interpreter is separate
// from the control watchdog and only sees a private socket, never the PSK.
inline bool write_all(int fd,const void* src,size_t size) {
    auto data=static_cast<const char*>(src);
    while(size) {
        auto n=send(fd,data,size,MSG_NOSIGNAL);
        if(n<0 && errno==EINTR) continue;
        if(n<=0) return false;
        data+=n;
        size-=n;
    }
    return true;
}

inline bool response(int fd,std::string& line) {
    char buf[8192];
    line.clear();
    while(line.size()<=2*1024*1024) {
        auto n=recv(fd,buf,sizeof buf,0);
        if(n<0 && errno==EINTR) continue;
        if(n<=0) return false;
        line.append(buf,n);
        if(line.back()=='\n') return true;
    }
    return false;
}

// "SIZE ACTION NAME ARG" of a request that starts resident apps.
inline bool starts(const std::string& header) {
    const auto a=header.find(' '),b=header.find(' ',a+1),e=header.rfind(' ');
    if(a==std::string::npos || b==std::string::npos || e<=b) return false;
    auto action=header.substr(a+1,b-a-1);
    if(action.rfind("bulk_",0)==0) action.erase(0,5);
    return action=="start" || action=="restart" || (action=="enable" && header.compare(e+1,std::string::npos,"1")==0);
}

template<class Channel>
void session(Channel& c,int fd) {
    std::string header,line;
    if(fd<0 || !c.send("READY\n") || !c.command(header)) return;
    auto split=header.find(' ');
    if(!split || split>8 || split+1>=header.size() ||
       header.find_first_not_of("0123456789")!=split) return;
    size_t left=strtoul(header.c_str(),nullptr,10);
    if(left>64*1024*1024) return;
    const bool start=starts(header);
    header+='\n';
    if(!write_all(fd,header.data(),header.size())) return;
    char block[16385];
    block[0]='+';
    while(left) {
        size_t n=std::min(left,sizeof(block)-1);
        if(!c.read(block+1,n)) {
            if(write_all(fd,"-",1)) response(fd,line);
            return;
        }
        if(!write_all(fd,block,n+1)) return;
        left-=n;
    }
    if(!response(fd,line)) return;
    if(line.rfind("{\"ready\":",0)!=0) {
        if(start && line.rfind("{\"error\":",0)!=0) onboard::stop_latch.started();
        c.send(line);
        return;
    }
    // A one-shot app stays tied to this TLS session. Polling for status
    // never grants permission to drive. Only explicit BENCH_KEEP does.
    long long deadline=0;
    bool connected=c.send(line);
    while(connected && c.command(header)) {
        if(header=="BENCH_KEEP") {
            auto now=onboard::milliseconds();
            if(deadline && now>=deadline) break;
            deadline=now+400;
            if (!onboard::stop_latch.renew(deadline)) break;
            connected=c.send("OK\n");
        } else if(header=="POLL") {
            if(!write_all(fd,"POLL\n",5) || !response(fd,line)) break;
            if(line.rfind("{\"running\":",0)!=0) {
                onboard::bench_until.store(0);
                c.send(line);
                return;
            }
            connected=c.send(line);
        } else break;
    }
    onboard::bench_until.store(0);
    if(write_all(fd,"CANCEL\n",7) && response(fd,line) && connected) c.send(line);
}
}
