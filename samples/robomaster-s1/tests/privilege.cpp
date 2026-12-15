// Run only in the isolated test container. The service and Launcher are the SDK implementations.
#include <s1/wifi/hardware.hpp>
#include <s1/launcher.hpp>
#include <grp.h>
#include <iostream>

int main(int,char **argv) {
    if(std::string(argv[0])=="./user") {
        if(geteuid()!=29051 || fcntl(3,F_GETFD)!=-1 || errno!=EBADF) return 1;
        char ch;
        if(read(0,&ch,1)!=0 || std::string(getenv("ROS_DOMAIN_ID"))!="91" ||
           std::string(getenv("ZENOH_CONNECT"))!="tcp/127.0.0.1:17492") return 2;
        std::cout << "App UID " << geteuid() << " no inherited SDK descriptor" << std::endl;
        return 0;
    }
    std::signal(SIGPIPE,SIG_IGN);
    if(geteuid()!=0 || !s1::hardware::start(-1,-1)) return 1;
    if(setgroups(0,nullptr) || setgid(29051) || setuid(29051)) return 2;
    auto request=s1::hardware::request;
    auto info=request(s1::Query::Identity);
    std::cout << info << std::endl;
    if(info.find("\"uid\":0}")==std::string::npos) return 3;
    for(auto op:{s1::Query::Raw,s1::Query::Inputs,s1::Query::Services,s1::Query::System})
        if(request(op).empty()) return 3;
    s1::Launcher app;
    if(!app.start("tcp/127.0.0.1:17492",91)) return 4;
    std::string output;
    for(int i=0;i<200;i++) {
        auto line=app.tick();
        auto split=line.find(':');
        if(split==std::string::npos) return 5;
        for(auto k=split+1;k<line.size();k+=2)
            output+=char(std::stoi(line.substr(k,2),nullptr,16));
        if(line=="0:") {
            std::cout<<output;
            return output.find("App UID 29051 no inherited SDK descriptor")!=0;
        }
        usleep(10000);
    }
    return 6;
}
