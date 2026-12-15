// Run only in the isolated test container. The hardware service uses the SDK implementations.
#include <s1/wifi/hardware.hpp>
#include <csignal>
#include <grp.h>
#include <iostream>

int main() {
    std::signal(SIGPIPE,SIG_IGN);
    if(geteuid()!=0 || !s1::hardware::start(-1,-1)) return 1;
    if(setgroups(0,nullptr) || setgid(29051) || setuid(29051)) return 2;
    auto request=s1::hardware::request;
    auto info=request(s1::Query::Identity);
    std::cout << info << std::endl;
    if(info.find("\"uid\":0}")==std::string::npos) return 3;
    for(auto op:{s1::Query::Raw,s1::Query::Inputs,s1::Query::Services,s1::Query::System})
        if(request(op).empty()) return 3;
    return geteuid()==29051 ? 0 : 4;
}
