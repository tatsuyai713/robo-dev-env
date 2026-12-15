#pragma once
#include "subscription.hpp"
#include <sstream>

namespace s1 {
// One temporary Opus clip per session. The DJI service owns the playback device.
class Speaker {
    using Bytes = std::vector<uint8_t>;
    SensorSubscription& bus;
    int remaining=0, next=0;
    bool complete=false, playing=false;

    static bool decode(const std::string& hex, Bytes& data) {
        if (hex.empty() || hex.size()%2 || hex.size()>1920) return false;
        for (size_t i=0;i<hex.size();++i) {
            auto c=hex[i];
            int v=c>='0' && c<='9'?c-'0':c>='a' && c<='f'?c-'a'+10:-1;
            if (v<0) return false;
            if (i%2) data.back()|=v;
            else data.push_back(v<<4);
        }
        return true;
    }
public:
    explicit Speaker(SensorSubscription& sensors): bus(sensors) {}
    Speaker(const Speaker&)=delete;
    Speaker& operator=(const Speaker&)=delete;
    ~Speaker() {
        // A lost ACK can still mean playback started. Retry on session teardown.
        if (playing) stop();
    }
    int volume(int value) {
        if (value<0 || value>80) return -4;
        return bus.stock_command(9,0x1b,{uint8_t(value)});
    }
    int stop() {
        complete=false;
        remaining=next=0;
        int rc=bus.stock_command(9,0x1a,{0,0,1,0,0,0,0,1});
        if (!rc) playing=false;
        return rc;
    }
    int command(const std::string& line) {
        std::istringstream in(line);
        std::string op,hex,extra;
        int n,size;
        in>>op;
        if (op=="VOLUME" && in>>n && !(in>>extra)) return volume(n);
        if (line=="SPK_STOP") return stop();
        if (op=="SPK_BEGIN" && in>>n>>size && !(in>>extra) &&
            size>0 && size<=65535 && n==(size+959)/960) {
            complete=false;
            next=remaining=0;
            Bytes start{0,0,0,1,0};
            bus.append(start,n,2);
            bus.append(start,size,2);
            start.resize(17);
            int rc=bus.stock_command(9,0x5f,start);
            if (!rc) remaining=size;
            return rc;
        }
        if (op=="SPK_DATA" && remaining && in>>n>>hex && !(in>>extra) && n==next) {
            int len=std::min(960,remaining);
            Bytes block{0,uint8_t(n),0,0,0};
            bus.append(block,len,2);
            if (hex.size()!=size_t(2*len) || !decode(hex,block)) return -4;
            std::lock_guard<std::mutex> lock(bus.command_lock);
            if (!bus.send_request(9,block,false,9,0,false)) return -2;
            remaining-=len;
            ++next;
            return 0;
        }
        if (op=="SPK_END" && next && !remaining && in>>hex && !(in>>extra)) {
            Bytes end{2};
            if (hex.size()!=32 || !decode(hex,end)) return -4;
            next=0;
            int rc=bus.stock_command(9,0x5f,end);
            complete=!rc;
            return rc;
        }
        if (line=="SPK_PLAY" && complete) {
            complete=false;
            playing=true;
            return bus.stock_command(9,0xb3,{11,4,0,0,1,0,1,0,0,1});
        }
        return -4;
    }
};
}
