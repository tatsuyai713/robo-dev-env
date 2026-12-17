// In-process protocol fixture. No listener, real device, or hardware command.
#include "projects.hpp"
#include <iostream>
struct Channel {
    bool send(const std::string& text) { return bool(std::cout<<text<<std::flush); }
    bool command(std::string& s) { return bool(std::getline(std::cin,s)); }
    bool read(char* data,size_t n) { return bool(std::cin.read(data,n)); }
};
int main(int argc,char** argv) {
    if(argc!=2) return 1;
    Channel c;
    std::string cmd;
    if(!c.command(cmd)||cmd!="APP1") return 2;
    s1::projects::session(c,atoi(argv[1]));
    return s1::onboard::bench_until.load()!=0;
}
