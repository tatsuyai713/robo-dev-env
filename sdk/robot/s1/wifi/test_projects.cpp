// In-process protocol fixture. No listener, real device, or hardware command.
#include "projects.hpp"
#include <iostream>
struct Channel {
    bool send(const std::string& text) { return bool(std::cout<<text<<std::flush); }
    bool command(std::string& s) { return bool(std::getline(std::cin,s)); }
    bool read(char* data,size_t n) { return bool(std::cin.read(data,n)); }
};
int main(int argc,char** argv) {
    if(argc!=2 && argc!=3) return 1;
    auto& latch=s1::onboard::stop_latch;
    // argv[2]: a software stop was made and reset before; may the resident apps drive after this request (1, 0)?
    if(argc==3) {
        if(!latch.resident()) return 3;
        latch.trip();
        latch.started();  // nothing starts motion while the stop is latched
        if(latch.resident() || !latch.reset() || latch.resident()) return 3;
    }
    Channel c;
    std::string cmd;
    if(!c.command(cmd)||cmd!="APP1") return 2;
    s1::projects::session(c,atoi(argv[1]));
    if(argc==3 && latch.resident()!=(*argv[2]=='1')) return 4;
    return s1::onboard::bench_until.load()!=0;
}
