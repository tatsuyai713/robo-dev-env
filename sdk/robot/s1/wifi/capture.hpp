#pragma once
#include "hantro.hpp"
#include "rectify.hpp"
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
inline bool finished(pid_t& pid) {
    if(pid<=0) return true;
    int status;
    auto result=waitpid(pid,&status,WNOHANG);
    if(!result) return true;
    pid=-1;
    return result>0 && WIFEXITED(status) && WEXITSTATUS(status)==0;
}
inline void broker(int fd,bool video) {
    if(chdir("/data/s1-launcher")) _exit(1);
    prctl(PR_SET_NAME,video?"s1_camera":"s1_mic",0,0,0);
    if(!video && !drop(true)) _exit(1);
    if(video) {
        // Reclaim only our root-owned FIFO left after an abrupt power-off.
        struct stat st{};
        if(!lstat(fifo,&st) && S_ISFIFO(st.st_mode) && st.st_uid==0) unlink(fifo);
    }
    unsigned count;
    while(recv(fd,&count,sizeof count,MSG_WAITALL)==sizeof count) {
        if(!count) { if(!write_all(fd,"STOPPED\n")) break; continue; }
        Calibration profile{};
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
            if(!write_all(fd,"ERR unavailable\n")) break;
            continue;
        }
        pid_t hal=-1;
        if(camera) {
            hal=fork();
            if(!hal) {
                close(fd);
                prctl(PR_SET_PDEATHSIG,SIGKILL);
                const auto n=std::to_string(count);
                execl("/system/bin/test_cam_hal","test_cam_hal","-r","1280","720","-fps","15","1","-c",n.c_str(),"-t","cam",(char*)nullptr);
                _exit(127);
            }
        }
        pid_t worker=(camera && hal<0)?-1:fork();
        if(!worker) {
            alarm(video?28+count/4:count+10);
            try { _exit(pump(fd,video,count,pattern,small,vision,profile)?0:1); }
            catch(const std::exception& e) {
                write_all(fd,std::string("DETAIL ")+e.what()+"\n");
                _exit(2);
            }
        }
        bool ok=worker>0;
        pollfd control{fd,POLLIN,0};
        const auto until=std::chrono::steady_clock::now()+std::chrono::seconds(video?30+count/4:count+12);
        while(ok && (worker>0 || hal>0)) {
            if(poll(&control,1,20)!=0 || std::chrono::steady_clock::now()>until) { ok=false; break; }
            ok=finished(worker) && finished(hal);
        }
        terminate(worker);
        terminate(hal);
        if(camera) unlink(fifo);
        if(!write_all(fd,ok?"END "+std::to_string(video?count:count*100)+"\n":"ERR capture\n")) break;
    }
    _exit(0);
}
inline int start(bool video,int other=-1) {
    int fds[2];
    if(socketpair(AF_UNIX,SOCK_STREAM,0,fds)) return -1;
    pid_t pid=fork();
    if(!pid) {
        if(other>=0) close(other);
        close(fds[0]);
        broker(fds[1],video);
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
