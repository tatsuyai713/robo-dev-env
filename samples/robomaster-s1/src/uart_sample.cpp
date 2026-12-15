// Passive chassis receiver for an already initialized L1860. No UART writes.
#include <s1/uart_rx.hpp>
#include <sys/system_properties.h>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#include <termios.h>
#include <chrono>
#include <cstring>
#include <cstdio>
#include <cstdlib>

static bool property(const char *key,const char *expected) {
    char value[PROP_VALUE_MAX]={};
    return __system_property_get(key,value)>0 && !std::strcmp(value,expected);
}
int main(int argc,char** argv) {
    using Clock=std::chrono::steady_clock;
    if(argc!=2 || !property("ro.product.model","L1860") ||
       !property("init.svc.dji_hdvt_uav","stopped")) return 2;
    char *rest=nullptr;
    const long seconds=std::strtol(argv[1],&rest,10);
    if(*rest || seconds<1 || seconds>600) return 2;
    int fd=open("/dev/ttyS3",O_RDONLY|O_NOCTTY|O_NONBLOCK);
    if(fd<0) return 3;
    termios term{};
    if(tcgetattr(fd,&term)) return 4;
    if((term.c_lflag & (ECHO|ICANON)) || (term.c_iflag & (IXON|IXOFF))) return 5;
    s1::UartRx parser;
    unsigned count=0, received=0, pushes=0;
    auto end=Clock::now()+std::chrono::seconds(seconds);
    auto last=Clock::now();
    while(Clock::now()<end) {
        pollfd p{fd,POLLIN,0};
        if(!property("init.svc.dji_hdvt_uav","stopped")) return 6;
        if(Clock::now()-last>std::chrono::seconds(2)) {
            std::printf("TIMEOUT bytes=%u valid=%zu corrupt=%zu pushes=%u\n",received,
                        size_t(parser.valid()),size_t(parser.corrupt()),pushes);
            return 7;
        }
        if(poll(&p,1,40)<=0) continue;
        if(p.revents & (POLLERR|POLLHUP|POLLNVAL)) return 8;
        std::uint8_t bytes[2048];
        auto n=read(fd,bytes,sizeof bytes);
        if(n<=0) continue;
        received+=n;
        parser.feed(bytes,n,[&](const s1::UartFrame& frame){
            if(frame.payload_size!=163 || frame.sender!=3 || frame.receiver!=9) return;
            if(++pushes==1) std::printf("HEADER %u %u %u %u %u\n",frame.group,frame.op,frame.flags,frame.payload[0],frame.payload[1]);
            auto v=frame.motion();
            if(!v || !v->chassis_valid || v->voltage_raw==0 || v->percent>100) return;
            last=Clock::now();
            auto ns=std::chrono::duration_cast<std::chrono::nanoseconds>(last.time_since_epoch()).count();
            char hex[327];
            constexpr char digits[]="0123456789abcdef";
            for(size_t i=0;i<163;++i){
                hex[2*i]=digits[frame.payload[i]>>4];
                hex[2*i+1]=digits[frame.payload[i]&15];
            }
            hex[326]=0;
            std::printf("UART %u %lld %u %s\n",++count,(long long)ns,unsigned(frame.wire_seq),hex);
            std::fflush(stdout);
        });
    }
    close(fd);
    std::printf("END %u %zu\n",count,size_t(parser.corrupt()));
    return count ? 0 : 9;
}
