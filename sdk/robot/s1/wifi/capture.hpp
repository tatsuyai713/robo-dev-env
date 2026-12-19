#pragma once
#include "hantro.hpp"
#include "../cpu_placement.h"
#include "../camera_frame.hpp"
#include <sys/ioctl.h>
#include "calibration_store.hpp"
#include <s1/vision/model.hpp>
#include <cstdio>
#include <s1/video_pattern.hpp>
#include <chrono>
#include <thread>
#include <s1/microphone.hpp>
#include <sys/system_properties.h>
#include <sys/wait.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <grp.h>
#include <poll.h>
#include <fcntl.h>
#include <unistd.h>
#include <string>
#include <sstream>

namespace capture {
// Separate local sockets for audio and video. No network, app paths, shell
// strings or pairing credentials are available in either broker.
constexpr char fifo[]="cam_1280x720_NV12.yuv";
inline bool write_all(int fd,const std::string& line) {
    size_t offset=0;
    while(offset<line.size()) {
        auto n=write(fd,line.data()+offset,line.size()-offset);
        if(n<0 && errno==EINTR) continue;
        if(n<=0) return false;
        offset+=n;
    }
    return true;
}
inline bool emit(int fd,bool video,unsigned i,const uint8_t* bytes,size_t size,bool gpu=false,const std::string& result={}) {
    std::string line=std::string(video?(gpu?"GAL2D ":"FRAME "):"PCM ")+std::to_string(i)+" ";
    if(!result.empty()) line="VISION "+std::to_string(i)+" "+result+" ";
    line.reserve(line.size()+2*size+1);
    constexpr char digits[]="0123456789abcdef";
    for(size_t j=0;j<size;++j) {
        line+=digits[bytes[j]>>4];
        line+=digits[bytes[j]&15];
    }
    line+='\n';
    return write_all(fd,line);
}
inline bool drop(bool audio) {
    gid_t group=1005; // Android audio
    int count=audio?1:0;
#ifdef S1_CAMERA_GAL
    if(!audio) { group=1003; count=1; }
#endif
    return !setgroups(count,&group) && !setgid(29052) && !setuid(29052);
}
inline bool read_plane(int fd,uint8_t* ptr,size_t bytes) {
    while(bytes) {
        auto n=read(fd,ptr,bytes);
        if(n<0 && errno==EINTR) continue;
        if(n<=0) return false;
        ptr+=n;
        bytes-=n;
    }
    return true;
}
inline bool pump(int out,bool video,unsigned count,bool pattern,bool small,bool vision,const Calibration& profile) {
    if(!video) {
        s1::Microphone mic;
        s1::Microphone::Block block{};
        for(unsigned i=0;i<count*100;++i) {
            mic.read(block);
            if(!emit(out,false,i,reinterpret_cast<uint8_t*>(block.data()),sizeof(block))) return false;
        }
        return true;
    }
    int input=pattern?-1:open(fifo,O_RDONLY|O_NOFOLLOW);
    if(!pattern && input<0) return false;
    Hantro encoder;
    encoder.init(small,vision);
    if(!drop(false)) return false;
    std::vector<uint8_t> frame(pattern?1280*720*3/2:0);

    std::unique_ptr<Rectifier> rectify;
    if(profile.width) rectify=std::make_unique<Rectifier>(profile);
    std::vector<uint8_t> corrected(small && rectify?640*360*2:0);
    auto start=std::chrono::steady_clock::now();
    for(unsigned i=0;i<count;++i) {
        if(pattern) {
            std::this_thread::sleep_until(start+std::chrono::milliseconds(i*1000/15));
            s1::video_pattern(frame.data(),i);
            std::memcpy(encoder.luma(),frame.data(),1280*720);
            std::memcpy(encoder.chroma(),frame.data()+1280*720,1280*360);
        } else if(!read_plane(input,encoder.luma(),1280*720) ||
                  !read_plane(input,encoder.chroma(),1280*360)) return false;
        if(rectify && !small) rectify->nv12(encoder.luma(),encoder.chroma());
        const auto* scaled=encoder.prepare();
        if(rectify && small) {
            std::memcpy(corrected.data(),scaled,corrected.size());
            rectify->yuy2(corrected.data());
            scaled=corrected.data();
        }
        std::string result;
        if(vision) {
            // GPU completion and cache invalidation happen in prepare().
            // Read the same locked YUY2 surface before its next reuse.
            using namespace std::chrono;
            auto t=steady_clock::now();
            auto v=s1::vision::infer(scaled);
            auto us=duration_cast<microseconds>(steady_clock::now()-t).count();
            char fields[96];
            std::snprintf(fields,sizeof fields,"%.7f %.7f %.7f %lld",
                          v.x,v.y,v.score,static_cast<long long>(us));
            result=fields;
        }
        auto packet=encoder.encode(scaled,i);
        if(!emit(out,true,i,packet.data(),packet.size(),small,result)) return false;
    }
    if(input>=0) close(input);
    return true;
}

inline void terminate(pid_t pid) {
    if(pid<=0) return;
    kill(pid,SIGKILL);
    while(waitpid(pid,nullptr,0)<0 && errno==EINTR) {}
}
inline bool finished(pid_t& pid,int* code=nullptr) {
    if(pid<=0) return true;
    int status;
    auto result=waitpid(pid,&status,WNOHANG);
    if(!result) return true;
    pid=-1;
    if(code && result>0 && WIFEXITED(status)) *code=WEXITSTATUS(status);
    return result>0 && WIFEXITED(status) && WEXITSTATUS(status)==0;
}
// About one start in four, the stock ISP delivers under 9 frames a second for the whole
// session (isp interrupts 40/s instead of 60/s, test_cam_hal idle in poll). The worker
// reports it with this exit code and the broker starts the session again.
constexpr int slow_camera=3;
// The isolated HAL worker opens H1 and drops privileges before streaming.
// Pass only a frame mapping and a synchronization socket to the ROS publisher.
inline bool handoff(int socket,int sync,int memory) {
    int handles[]={sync,memory};
    char byte='F';
    iovec data{&byte,1};
    alignas(cmsghdr) char control[CMSG_SPACE(sizeof handles)]{};
    msghdr msg{};
    msg.msg_iov=&data; msg.msg_iovlen=1;
    msg.msg_control=control; msg.msg_controllen=sizeof control;
    auto c=CMSG_FIRSTHDR(&msg);
    c->cmsg_level=SOL_SOCKET; c->cmsg_type=SCM_RIGHTS;
    c->cmsg_len=CMSG_LEN(sizeof handles);
    memcpy(CMSG_DATA(c),handles,sizeof handles);
    bool ok=sendmsg(socket,&msg,MSG_DONTWAIT|MSG_NOSIGNAL)==1;
    return ok;
}

// Raw pixels go to apps on the robot as the sensor saw them. Only the H.264
// image for viewers is corrected, and only if s1 calib on stored coefficients.
inline int live_frames(int preview,unsigned count,const Calibration& profile,bool check_rate) {
    using namespace s1::camera;
    int input=open(fifo,O_RDONLY|O_NOFOLLOW);
    if(input<0) return 1;
    Hantro encoder;
    encoder.init(false,false,fps);
    if(!drop(false)) return 1;
    int sync[2];
    if(socketpair(AF_UNIX,SOCK_SEQPACKET,0,sync)) return 1;
    int memory=open("/dev/ashmem",O_RDWR|O_CLOEXEC);
    if(memory<0 || ioctl(memory,_IOW(0x77,3,size_t),sizeof(Frame))<0) return 1;
    Mapping storage;
    if(!storage.map(dup(memory),PROT_READ|PROT_WRITE) ||
       !handoff(preview,sync[1],memory)) return 1;
    close(memory); close(sync[1]); close(preview);
    auto& frame=*storage.frame;
    unsigned encoded=0;
    std::unique_ptr<s1::gal::CameraScale> gpu;
    std::unique_ptr<Rectifier> rectify;
    if(profile.width) rectify=std::make_unique<Rectifier>(profile);
    std::chrono::steady_clock::duration blocked{};
    for(unsigned i=0;i<count;++i) {
        char demand;
        if(recv(sync[0],&demand,1,0)!=1) return 1;
        if(!demand || (demand & ~(Video|Raw|Gray|Color))) return 1;
        frame.raw=demand & Raw;
        frame.gray=demand & Gray;
        frame.color=demand & Color;
        const bool scaled=frame.gray || frame.color;
        const bool video=demand & Video;
        if(scaled && !gpu) gpu=std::make_unique<s1::gal::CameraScale>();
        // Only the GPU needs this frame: fill its locked planes from the FIFO.
        // With multiple readers, use cached ashmem, never read back Hantro DMA.
        const bool direct=scaled && !video && !frame.raw;
        const bool cached=frame.raw || scaled || bool(rectify);
        auto* luma=direct?gpu->luma():(cached?frame.pixels:encoder.luma());
        auto* chroma=direct?gpu->chroma():(cached?frame.pixels+plane:encoder.chroma());
        const auto waiting=std::chrono::steady_clock::now();
        if(!read_plane(input,luma,plane) || !read_plane(input,chroma,plane/2)) return 1;
        // Time spent waiting for the HAL alone, so a slow reader of our frames never counts.
        // 16 frames take about 0.2 s of waiting at 30 frames a second and 1.4 s when slow.
        if(i>=8 && i<24) blocked+=std::chrono::steady_clock::now()-waiting;
        if(check_rate && i==24 && blocked>std::chrono::milliseconds(800)) return slow_camera;
        auto now=std::chrono::system_clock::now().time_since_epoch();
        frame.stamp=std::chrono::duration_cast<std::chrono::nanoseconds>(now).count();
        frame.size=0;
        if(scaled) {
            if(!direct) {
                memcpy(gpu->luma(),luma,plane);
                memcpy(gpu->chroma(),chroma,plane/2);
            }
            const auto* yuy2=gpu->submit();
            if(frame.color) memcpy(frame.yuy2,yuy2,sizeof frame.yuy2);
            if(frame.gray) s1::gal::unpack_luma(frame.color?frame.yuy2:yuy2,frame.scaled);
        }
        if(!video) encoded=0;
        else {
            if(rectify) rectify->nv12(luma,chroma,encoder.luma(),encoder.chroma());
            else if(cached) {
                memcpy(encoder.luma(),luma,plane);
                memcpy(encoder.chroma(),chroma,plane/2);
            }
            frame.size=encoder.encode_into(frame.packet,capacity,encoded++);
        }
        if(send(sync[0],"F",1,MSG_NOSIGNAL)!=1) return 1;
    }
    return 0;
}

inline void broker(int fd,bool video,int preview) {
    if(chdir("/data/s1-launcher")) _exit(1);
    prctl(PR_SET_NAME,video?"s1_cam_hal":"s1_mic_tls",0,0,0);
    if(!video && !drop(true)) _exit(1);
    if(video) {
        // Reclaim only our root-owned FIFO left after an abrupt power-off.
        struct stat st{};
        if(!lstat(fifo,&st) && S_ISFIFO(st.st_mode) && st.st_uid==0) unlink(fifo);
    }
    unsigned count;
    unsigned slow_starts=0;
    for(;;) {
        bool viewing=false;
        if(preview>=0) {
            pollfd ready[]={{fd,POLLIN,0},{preview,POLLIN,0}};
            if(poll(ready,2,-1)<0) { if(errno==EINTR) continue; break; }
            if(!ready[0].revents) {
                char request=0;
                if(recv(preview,&request,1,0)!=1 || request!='V') continue;
                viewing=true;
            }
        }
        Calibration profile{};
        if(viewing) {
            count=60000;
            // Read for every session, so a change applies to the next one.
            profile=load_calibration(std::string("work/")+live_calibration);
        }
        else if(recv(fd,&count,sizeof count,MSG_WAITALL)!=sizeof count) break;
        if(!count) { if(!write_all(fd,"STOPPED\n")) break; continue; }
        if(video && (count & 0x10000000u)) {
            count &= ~0x10000000u;
            if(recv(fd,&profile,sizeof profile,MSG_WAITALL)!=sizeof profile ||
               !profile.valid() || profile.width!=((count&0x40000000u)?640u:1280u)) break;
        }
        const bool vision=video && (count & 0x20000000u);
        if(vision) count &= ~0x20000000u;
        const bool small=video && (count & 0x40000000u);
        if(small) count &= 0xbfffffffu;
        const bool pattern=video && (count & 0x80000000u);
        if(pattern) count &= 0x7fffffffu;
        const bool live=video && !pattern && !vision && count==60000u;
        if(!count || (!live && count>(video?300u:600u))) break;
        const bool camera=video && !pattern;
        char state[PROP_VALUE_MAX]{};
        __system_property_get("init.svc.dji_camera",state);
        if((!pattern && strcmp(state,"stopped")) || (camera && mkfifo(fifo,0600))) {
            if(viewing) continue;
            if(!write_all(fd,"ERR unavailable\n")) break;
            continue;
        }
        pid_t hal=-1;
        if(camera) {
            hal=fork();
            if(!hal) {
                close(fd);
                prctl(PR_SET_PDEATHSIG,SIGKILL);
                if(viewing) s1_place_current(S1_MEDIA_CPU);
                const auto n=std::to_string(count);
                execl("/system/bin/test_cam_hal","test_cam_hal","-r","1280","720","-fps",viewing?"30":"15","1","-c",n.c_str(),"-t","cam",(char*)nullptr);
                _exit(127);
            }
        }
        pid_t worker=(camera && hal<0)?-1:fork();
        if(!worker) {
            alarm(video?28+count/4:count+10);
            if(viewing) {
                close(fd);
                s1_place_current(S1_MEDIA_CPU);
                // Retry a slow start twice. A third one is the scene (long exposure): keep it.
                try { _exit(live_frames(preview,count,profile,slow_starts<2)); }
                catch(const std::exception& e) {
                    send(preview,e.what(),strlen(e.what()),MSG_NOSIGNAL);
                    _exit(2);
                }
            }
            try { _exit(pump(fd,video,count,pattern,small,vision,profile)?0:1); }
            catch(const std::exception& e) {
                write_all(fd,std::string("DETAIL ")+e.what()+"\n");
                _exit(2);
            }
        }
        bool ok=worker>0;
        int status=0;
        pollfd control[]={{fd,POLLIN,0},{preview,POLLIN,0}};
        auto demand=std::chrono::steady_clock::now();
        const auto until=std::chrono::steady_clock::now()+std::chrono::seconds(video?30+count/4:count+12);
        while(ok && (worker>0 || hal>0)) {
            int result=poll(control,viewing?2:1,20);
            auto now=std::chrono::steady_clock::now();
            if(result<0 && errno==EINTR) continue;
            if(result<0 || control[0].revents || now>until) { ok=false; break; }
            if(viewing && control[1].revents) {
                char request;
                if(recv(preview,&request,1,0)==1 && request=='V') demand=now;
            }
            if(viewing && now-demand>std::chrono::seconds(2)) break;
            ok=finished(worker,&status) && finished(hal);
        }
        terminate(worker);
        terminate(hal);
        if(camera) unlink(fifo);
        slow_starts=status==slow_camera?slow_starts+1:0;
        if(viewing) continue;
        if(!write_all(fd,ok?"END "+std::to_string(video?count:count*100)+"\n":"ERR capture\n")) break;
    }
    _exit(0);
}
inline int start(bool video,int other=-1,int preview=-1) {
    int fds[2];
    if(socketpair(AF_UNIX,SOCK_STREAM,0,fds)) return -1;
    pid_t pid=fork();
    if(!pid) {
        if(other>=0) close(other);
        close(fds[0]);
        if(preview>=0) fcntl(preview,F_SETFD,FD_CLOEXEC);
        broker(fds[1],video,preview);
    }
    close(fds[1]);
    if(pid<0) { close(fds[0]); return -1; }
    fcntl(fds[0],F_SETFD,FD_CLOEXEC);
    return fds[0];
}
class Stream {
    int fd;
    bool active=false;
    unsigned gpu_frames=0, native_frames=0;
    std::string pending,error;
public:
    Calibration calibration{};
    std::string configure(const std::string& text) {
        Calibration next{};
        if(active || !next.parse(text)) return "ERR calibration\n";
        calibration=next;
        return "OK\n";
    }
    explicit Stream(int socket):fd(socket) {}
    ~Stream() { stop(); }
    std::string scaling() const {
        return "GAL2D "+std::to_string(gpu_frames)+" NATIVE "+std::to_string(native_frames)+"\n";
    }
    std::string begin(const std::string& cmd,unsigned limit) {
        std::istringstream in(cmd);
        std::string name,extra;
        unsigned count;
        if(active || !(in>>name>>count) || in>>extra || !count || count>limit) return "ERR start\n";
        if(name.size()>7 && name.compare(name.size()-7,7,"_VISION")==0) {
            count |= 0x20000000u;
            name.resize(name.size()-7);
        }
        if(name=="CAMERA_SMALL" || name=="PATTERN_SMALL") count |= 0x40000000u;
        if(name=="PATTERN" || name=="PATTERN_SMALL") count |= 0x80000000u;
        const bool correct=calibration.width && name.rfind("CAMERA",0)==0;
        if(correct) {
            if(calibration.width!=((count&0x40000000u)?640u:1280u)) return "ERR calibration size\n";
            count|=0x10000000u;
        }
        if(write(fd,&count,sizeof count)!=sizeof count) return "ERR start\n";
        if(correct && write(fd,&calibration,sizeof calibration)!=sizeof calibration) return "ERR calibration\n";
        error.clear();
        gpu_frames=native_frames=0;
        active=true;
        return "OK\n";
    }
    std::string next() {
        if(!active) return "ERR inactive\n";
        auto end=pending.find('\n');
        while(end==std::string::npos) {
            char data[32768];
            auto n=recv(fd,data,sizeof data,MSG_DONTWAIT);
            if(n<0 && (errno==EAGAIN || errno==EINTR)) return "WAIT\n";
            if(n<=0 || pending.size()>4194304) { stop(); return "ERR pipe\n"; }
            pending.append(data,n);
            end=pending.find('\n');
        }
        auto line=pending.substr(0,end+1);
        pending.erase(0,end+1);
        if(line.rfind("DETAIL ",0)==0) { error=line.substr(7); return "WAIT\n"; }
        if(line.rfind("ERR ",0)==0 && !error.empty()) line="ERR "+error;
        if(line.rfind("VISION ",0)==0) ++gpu_frames;
        if(line.rfind("GAL2D ",0)==0) {
            ++gpu_frames;
            line.replace(0,5,"FRAME");
        } else if(line.rfind("FRAME ",0)==0) ++native_frames;
        if(line.rfind("END ",0)==0 || line.rfind("ERR ",0)==0) active=false;
        return line;
    }
    std::string stop() {
        if(!active) return "OK\n";
        active=false;
        unsigned zero=0;
        pending.clear();
        if(write(fd,&zero,sizeof zero)!=sizeof zero) return "ERR stop\n";
        pollfd p{fd,POLLIN,0};
        while(poll(&p,1,2000)>0) {
            char buf[8192];
            auto n=read(fd,buf,sizeof buf);
            if(n<=0) break;
            pending.append(buf,n);
            if(pending.find("STOPPED\n")!=std::string::npos) { pending.clear(); return "OK\n"; }
            if(pending.size()>16) pending.erase(0,pending.size()-16);
        }
        return "ERR stop\n";
    }
};
}
