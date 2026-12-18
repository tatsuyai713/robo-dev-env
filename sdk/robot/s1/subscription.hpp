#pragma once
#include "gimbal.hpp"
#include "mecanum.hpp"
#include <cstddef>
#include <cstdio>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <poll.h>
#include <atomic>
#include <deque>
#include <mutex>
#include <condition_variable>
#include <array>
#include <algorithm>
#include <cmath>
#include <functional>
#include <thread>
#include <string>
#include <vector>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

namespace s1 {
namespace subscription_detail {
// Lifetime counters for accepted sensor pushes only. Sequence skips need not
// imply physical packet loss: firmware may share its counter across streams.
struct Reception {
    static constexpr unsigned hz = 50;
    static constexpr long long period_ns = 1000000000LL / hz;
    std::uint64_t received=0, skipped=0, duplicates=0, backwards=0;
    long long first=0, last=0, interval=0, peak=0;
    std::uint64_t jitter_sum=0;
    std::uint16_t seq=0;

    void observe(std::uint16_t current, long long ns) {
        if (!received) first=ns;
        else {
            interval=ns-last;
            peak=std::max(peak,interval);
            jitter_sum+=interval>period_ns ? interval-period_ns : period_ns-interval;
            const auto delta=static_cast<std::uint16_t>(current-seq);
            if (!delta) ++duplicates;
            else if (delta>=32768) ++backwards;
            else skipped+=delta-1;
        }
        ++received;
        last=ns;
        seq=current;
    }
    std::string json(std::uint64_t dropped, long long ns) const {
        auto metric=[&](std::uint64_t value) {
            return received>1 ? std::to_string(value) : std::string("null");
        };
        const auto intervals=received>1 ? received-1 : 1;
        return R"({"received":)"+std::to_string(received)+
            R"(,"age_ns":)"+(received ? std::to_string(ns-last) : std::string("null"))+
            R"(,"interval_ns":)"+metric(interval)+
            R"(,"mean_interval_ns":)"+metric((last-first)/intervals)+
            R"(,"max_interval_ns":)"+metric(peak)+
            R"(,"mean_abs_jitter_ns":)"+metric(jitter_sum/intervals)+
            R"(,"wire_seq_skipped":)"+std::to_string(skipped)+
            R"(,"wire_seq_duplicates":)"+std::to_string(duplicates)+
            R"(,"wire_seq_backwards":)"+std::to_string(backwards)+
            R"(,"queue_dropped":)"+std::to_string(dropped)+"}";
    }
};
} // namespace subscription_detail

// S1 stock script sensor subscription. Never reset the node or replace a bound client.
class SensorSubscription {
    friend class Speaker;
    using Byte = std::uint8_t;
    using Bytes = std::vector<Byte>;
    using Clock = std::chrono::steady_clock;
    struct Frame {
        unsigned long long index;
        unsigned wire_seq;
        long long ns;
        std::string hex;
    };
    std::deque<Frame> pending;
    Frame latest{};
    std::optional<CameraAttitude> camera_sample;
    std::mutex guard;

    std::atomic<bool> stop{false};
    std::thread worker;
    bool streaming = false;
    std::uint64_t lost = 0;
    unsigned wire_seq = 0;
    subscription_detail::Reception reception;
    static long long now() {
        return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now().time_since_epoch()).count();
    }
    int fd = -1, id = -1;
    // command_lock covers numbering and sending, ack_lock the requests that wait for
    // an acknowledgement. A slow reply must not delay a request from another thread.
    struct Request { unsigned seq, op, peer; int status; };
    std::mutex command_lock, ack_lock;
    std::condition_variable ack_ready;
    std::vector<Request*> waiting;
    std::array<unsigned,4> esc_time{};
    std::array<long long,4> esc_stamp{};
    std::uint16_t seq = static_cast<std::uint16_t>(1000 + getpid()%1000);  // wire width
    std::string reason = "disabled";
    static unsigned crc(const Byte* p, size_t len, unsigned v, unsigned poly) {
        while (len--) {
            v ^= *p++;
            for (int bit=0; bit<8; ++bit) v = (v>>1) ^ ((v&1) ? poly : 0);
        }
        return v;
    }
    static socklen_t address(sockaddr_un& a, const char* name) {
        a.sun_family = AF_UNIX;
        std::strcpy(a.sun_path+1, name);
        return offsetof(sockaddr_un,sun_path)+1+std::strlen(name);
    }
    static void append(Bytes& b, unsigned v, unsigned count) {
        while (count--) { b.push_back(v&255); v >>= 8; }
    }
    bool send_request(Byte op, const Bytes& payload, bool snapshot=false, Byte peer=9, Byte group=0x48, bool ack=true) {
        if (payload.size()>1010) return false;
        Bytes b{0x55,Byte(payload.size()+13),Byte(4+((payload.size()+13)>>8))};
        b.push_back(crc(b.data(),3,0x77,0x8c));
        b.insert(b.end(),{0xc9,Byte(snapshot ? 1 : peer)});
        append(b,++seq,2);
        b.insert(b.end(),{Byte(ack?0x40:0),Byte(snapshot ? 2 : group),op});
        b.insert(b.end(),payload.begin(),payload.end());
        append(b,crc(b.data(),b.size(),0x3692,0x8408),2);
        sockaddr_un dst{};
        auto len=address(dst,snapshot ? "/duss/mb/0x100" : "/duss/mb/0x900");
        return sendto(fd,b.data(),b.size(),MSG_DONTWAIT,reinterpret_cast<sockaddr*>(&dst),len)
               == static_cast<ssize_t>(b.size());
    }
    bool receive(Byte op, Bytes& payload, int timeout,
                 const std::function<void(const std::string&)>& stream={}) {
        pollfd p{fd,POLLIN,0};
        if (poll(&p,1,timeout)<=0) return false;
        Byte b[1024];
        auto n=recv(fd,b,sizeof b,MSG_DONTWAIT);
        if (n<13 || b[0]!=0x55 || (b[1]+256*b[2])!=1024+n ||
            b[3]!=crc(b,3,0x77,0x8c) || crc(b,n,0x3692,0x8408)!=0 ||
            b[5]!=0xc9) return false;
        if (op==8 && b[9]==0x3f && (b[8]&128) && n>=14) {
            std::lock_guard<std::mutex> lock(ack_lock);
            for (auto* request : waiting)
                if (request->seq==unsigned(b[6]+256*b[7]) && b[4]==request->peer && b[10]==request->op)
                    request->status=b[11];
            ack_ready.notify_all();
            return false;
        }
        // Push events: 0x02 armor hit (stock hit callback), 0x10 IR hit (public
        // SDK ProtoIrHitEvent layout, not yet received on hardware).
        if (stream && b[9]==0x3f && (b[10]==2 || b[10]==0x10) && !(b[8]&128) && n>13) {
            constexpr char digits[]="0123456789abcdef";
            std::string hex;
            for (int i=11;i<n-2;++i) {
                hex+=digits[b[i]>>4]; hex+=digits[b[i]&15];
            }
            stream(std::string("[[\"")+(b[10]==2 ? "impact" : "ir_hit")+"\","+std::to_string(b[6]+256*b[7])+","+
                   std::to_string(now())+","+std::to_string(b[4])+",\""+hex+"\"]]");
            return false;
        }
        if (op==1) {
            if (b[4]!=1 || b[9]!=2 || b[10]!=1) return false;
        } else if (b[4]!=9 || b[9]!=0x48 || b[10]!=op) return false;
        if (op!=8 && (!(b[8]&128) || unsigned(b[6]+256*b[7])!=seq)) return false;
        wire_seq=b[6]+256*b[7];
        payload.assign(b+11,b+n-2);
        return true;
    }
    int stock_command(Byte peer, Byte op, const Bytes& data, bool ack=true, Byte cmdset=0x3f) {
        if (id<0 || !worker.joinable()) return -1;
        // Held while sending, so that the reply cannot arrive before the wait.
        std::unique_lock<std::mutex> lock(ack_lock);
        Request request{0,op,peer,-1};
        {
            std::lock_guard<std::mutex> serial(command_lock);
            request.seq=(seq+1)&65535;
            if (!send_request(op,data,false,peer,cmdset,ack)) return -2;
        }
        if (!ack) return 0;
        waiting.push_back(&request);
        const bool replied=ack_ready.wait_for(lock,std::chrono::milliseconds(65),
                                              [&]{return request.status>=0;});
        waiting.erase(std::find(waiting.begin(),waiting.end(),&request));
        return replied ? request.status : -3;
    }
    bool bind_client() {
        fd=socket(AF_UNIX,SOCK_DGRAM,0);
        sockaddr_un local{};
        auto len=address(local,"/duss/mb/0x906");
        if (fd<0 || bind(fd,reinterpret_cast<sockaddr*>(&local),len)) {
            reason="client_unavailable"; return false;
        }
        return true;
    }
public:
    SensorSubscription(const SensorSubscription&)=delete;
    SensorSubscription& operator=(const SensorSubscription&)=delete;
    SensorSubscription()=default;
    // One stock camera request. The acknowledgement is not proof of file creation.
    std::string stock_snapshot() {
        if (fd>=0 || !bind_client()) return "client_unavailable";
        reason="snapshot";
        if (!send_request(1,{1},true)) return "send_failed";
        Bytes ack;
        for (int i=0;i<10;++i)
            if (receive(1,ack,100) && !ack.empty()) return "camera_ack_"+std::to_string(ack[0]);
        return "ack_timeout";
    }
    enum class History { Keep, FramesOnly };
    void start(std::function<void(const std::string&)> stream={},
               std::function<void(const Bytes&)> frame={}, History history=History::Keep) {
        if (reason!="disabled") return;
        if (!bind_client()) return;
        Bytes request{0xc9,0,0,0,10};
        for (unsigned key : {0xc14cb7c5u,0xeeb7ceceu,0x49a4009cu,0xa7985b8du,0x6b986306u,
                             0x4a2c6d55u,0xf79b3c97u,0x55e9a0fau,0x5f0059e7u,0x6862229fu}) {
            append(request,key,4); append(request,0x20009,4);
        }
        append(request,subscription_detail::Reception::hz,2);
        if (!send_request(3,request)) { reason="send_failed"; return; }
        reason="ack_timeout";
        Bytes reply;
        for (int i=0;i<8;++i) {
            if (!receive(3,reply,100) || reply.empty()) continue;
            if (reply[0]!=0 || reply.size()<4) {
                reason="subscription_status_"+std::to_string(reply[0]); return;
            }
            id=reply[3];
            reason="waiting";
            break;
        }
    
        streaming=bool(stream);
        if (id>=0) worker=std::thread([this,stream,frame,history] {
            Bytes data;
            while (!stop.load()) {
                if (!receive(8,data,50,stream) || data.size()!=151 || data[1]!=id) continue;
                const auto ns=now();
                // Update the actuator freshness guard before any ROS work.
                // Only diagnostic clients need the text snapshot and replay queue.
                {
                    std::lock_guard<std::mutex> lock(guard);
                    for(unsigned i=0;i<4;++i) {
                        unsigned t=0;
                        std::memcpy(&t,data.data()+18+i*4,sizeof t);
                        if(t!=esc_time[i]) { esc_time[i]=t; esc_stamp[i]=ns; }
                    }
                }
                if (frame) frame(data);
                if (history==History::FramesOnly && !stream) continue;
                std::string hex;
                hex.reserve(302);
                for (auto v:data) {
                    constexpr char digits[]="0123456789abcdef";
                    hex+=digits[v>>4]; hex+=digits[v&15];
                }
                {
                    std::lock_guard<std::mutex> lock(guard);
                    camera_sample=s1::camera_attitude(data.data(),data.size(),ns);
                    reception.observe(wire_seq,ns);
                    latest={reception.received,wire_seq,ns,std::move(hex)};
                    if (pending.size()==128) { pending.pop_front(); ++lost; }
                    pending.push_back(latest);
                }
                if (stream) stream(drain());
            }
        });
    }
    std::string subscription_result() const {
        return id>=0 ? "OK" : "ERROR "+reason;
    }
    std::optional<CameraAttitude> camera_attitude() {
        std::lock_guard<std::mutex> lock(guard);
        if (!camera_sample || now()-camera_sample->mono_ns>100000000) return std::nullopt;
        return camera_sample;
    }
    int display(const Bytes& led) {
        if (led.size()!=15 || led[0]>63 || led[1] || led[2] || led[3]) return -4;
        return stock_command(9,0x33,led,false);
    }
    int chime(const Bytes& note) {
        if (note.size()!=8 || note[1]!=1 || note[2] || note[3] ||
            !(note[0]==2 || note[0]==4 || note[0]==7 || note[0]==11 || note[0]==14)) return -4;
        return stock_command(9,0x1a,note);
    }
    // Gimbal speed is a push message: 0 means sent, never an acknowledgement.
    int gimbal_speed(const Bytes& speed) {
        if (speed.size()!=8 || speed[2] || speed[3] || speed[6]!=0xdc || speed[7]) return -4;
        return stock_command(0x04,0x0c,speed,false,0x04);
    }
    int robot_mode(RobotMode mode) {
        return stock_command(0x09,0x46,{Byte(mode)});
    }
    // The blaster acknowledges after execution; -3 means sent but unconfirmed.
    int blaster_fire(const Bytes& shot) {
        if (shot.size()!=1 || (shot[0]>>4)>1 || !(shot[0]&15) || (shot[0]&15)>5) return -4;
        return stock_command(0x17,0x51,shot);
    }
    int blaster_led(const Bytes& led) {
        if (led.size()!=9 || (led[0]!=0x70 && led[0]!=0x71) || led[1]!=led[2] || led[2]!=led[3])
            return -4;
        return stock_command(0x17,0x55,led,false);
    }
    bool esc_fresh() {
        std::lock_guard<std::mutex> lock(guard);
        return now()-*std::min_element(esc_stamp.begin(),esc_stamp.end())<100000000;
    }
    int chassis_sdk_mode(bool active) {
        if(active && !esc_fresh()) return -5;
        return stock_command(0xc3,0x19,{Byte(active ? 1 : 0)});
    }
    // Signed FL, FR, RL, RR. The stock command expects FR, -FL, -RL, RR in RPM.
    int wheel_output(const std::array<double,4>& rates) {
        Bytes payload;
        for(double rate:{rates[1],-rates[0],-rates[2],rates[3]}) {
            if(!std::isfinite(rate) || std::abs(rate)>drive_wheel_rad_s) return -4;
            append(payload,static_cast<unsigned>(std::lround(rate*30/3.141592653589793)),2);
        }
        if(rates!=std::array<double,4>{} && !esc_fresh()) return -5;
        return stock_command(0xc3,0x20,payload);
    }
    // Keep a separate latest snapshot for the slower system health stream.
    std::string json() {
        // Copy under the lock, then format off the receiver's critical path.
        subscription_detail::Reception stats;
        Frame snapshot;
        std::uint64_t dropped;
        {
            std::lock_guard<std::mutex> lock(guard);
            stats=reception;
            snapshot=latest;
            dropped=lost;
        }
        const auto ns=now();
        const auto suffix=R"(,"reception":)"+stats.json(dropped,ns)+"}";
        if (!snapshot.index || ns-snapshot.ns>100000000)
            return std::string(R"({"value":null,"reason":")")+
                   (snapshot.index ? "stale" : reason)+"\""+suffix;
        return R"({"value":")"+snapshot.hex+R"(","reason":null,"mono_ns":)"+
               std::to_string(snapshot.ns)+suffix;
    }
    std::string drain() {
        std::lock_guard<std::mutex> lock(guard);
        const auto dequeue_ns=now();
        std::string result="[";
        // Stay within the 8192-byte transport line limit.
        for (int i=0; i<16 && !pending.empty(); ++i) {
            const auto& f=pending.front();
            if (i) result+=',';
            result+="["+std::to_string(f.index)+","+std::to_string(f.wire_seq)+","+
                std::to_string(f.ns)+","+std::to_string(lost)+(streaming ? ","+std::to_string(dequeue_ns-f.ns) : "")+",\""+f.hex+"\"]";
            pending.pop_front();
        }
        return result+"]";
    }
    ~SensorSubscription() {
        stop.store(true);
        if(worker.joinable()) worker.join();
        if (id>=0 && send_request(4,{0,0xc9,Byte(id)})) {
            Bytes ack;
            for(int i=0;i<12;++i)
                if(receive(4,ack,60) && !ack.empty() && !ack[0]) { id=-1; break; }
        }
        if(id>=0) std::fprintf(stderr,"sensor unsubscribe not confirmed: %d\n",id);
        if(fd>=0) close(fd);
    }
};
}
