// Paired S1 hardware service. Projects run independently of Wi-Fi sessions.
#include <s1/agent_session.hpp>
#include "capture.hpp"
#include "hardware.hpp"
#include "onboard.hpp"
#include "projects.hpp"
#include "service_guard.hpp"
#include <mbedtls/ssl.h>
#include <mbedtls/net_sockets.h>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/prctl.h>
#include <net/if.h>
#include <netinet/tcp.h>
#include <grp.h>
#include <fstream>
#include <thread>
#include <cstring>

namespace {
constexpr uid_t app_uid=29051;
std::string cpu_profile;
struct Channel {
    mbedtls_ssl_context ssl;
    mbedtls_net_context peer;
    Channel() { mbedtls_ssl_init(&ssl); mbedtls_net_init(&peer); }
    ~Channel() { mbedtls_ssl_free(&ssl); mbedtls_net_free(&peer); }
    bool send(const std::string& text) {
        for(size_t i=0;i<text.size();) {
            int n=mbedtls_ssl_write(&ssl,(const unsigned char*)text.data()+i,text.size()-i);
            if(n<=0) return false;
            i+=n;
        }
        return true;
    }
    bool read(void* data, size_t size) {
        auto p=static_cast<unsigned char*>(data);
        while(size) {
            int n=mbedtls_ssl_read(&ssl,p,size);
            if(n<=0) return false;
            p+=n; size-=n;
        }
        return true;
    }
    bool command(std::string& value) {
        value.clear();
        char c;
        while((value.size()<=160 || (value.size()<=256 && value.rfind("CALIB ",0)==0) || (value.size()<=1950 && value.rfind("SPK_DATA ",0)==0)) && read(&c,1)) {
            if(c=='\n') return true;
            if(c<' ' || c>'~') return false;
            value+=c;
        }
        return false;
    }
};

void session(Channel& c,int camera,int mic,int projects,int power) {
    std::string cmd;
    if(!c.command(cmd)) return;
    if(cmd=="APP1") { s1::projects::session(c,projects); return; }
    if(cmd=="REBOOT" || cmd=="POWEROFF") {
        const char op=cmd=="REBOOT"?'R':'P';
        c.send(send(power,&op,1,MSG_NOSIGNAL)==1?"ACCEPTED\n":"FAILED\n");
        return;
    }
    if(cmd=="CPU_STATUS") { c.send(cpu_profile+"\n"); return; }
    if(cmd=="CALIB_STATUS") {
        const auto saved=capture::read_calibration(capture::live_calibration);
        c.send((saved.empty()?"OFF":saved)+"\n");
        return;
    }
    if(cmd.rfind("CALIB ",0)==0) {
        c.send(capture::store_calibration(capture::live_calibration,cmd.substr(6)));
        return;
    }
    if(cmd=="STATUS") { c.send("S1-WIFI-1 29051\n"); return; }
    if(cmd=="BENCH_KEEP") {
        // A delayed TCP burst must never revive a previously expired lease.
        long long deadline=0;
        do {
            const auto now=s1::onboard::milliseconds();
            if(deadline && now>=deadline) { c.send("EXPIRED\n"); break; }
            deadline=now+400;
            s1::onboard::bench_until.store(deadline);
            if(!c.send("OK\n")) break;
        } while(c.command(cmd) && cmd=="BENCH_KEEP");
        s1::onboard::bench_until.store(0);
        return;
    }
    const bool bench=cmd=="BENCH";
    if(!bench && cmd!="SDK") { c.send("REJECTED\n"); return; }
    int pair[2];
    if(socketpair(AF_UNIX,SOCK_STREAM,0,pair)) return;
    std::thread worker([&]{
        try {
            serve(pair[1],Clock::now()+1h,bench,s1::hardware::request);
        } catch(const std::exception&) {
            // A failed hardware request ends this session.
        }
        close(pair[1]);
    });
    std::string response;
    auto receive=[&]{
        response.clear();
        char ch;
        while(response.size()<8192 && recv(pair[0],&ch,1,0)==1) {
            response+=ch;
            if(ch=='\n') return c.send(response);
        }
        return false;
    };
    capture::Stream video(camera),audio(mic);
    bool need_reply=true;
    while((!need_reply || receive()) && c.command(cmd)) {
        std::string line;
        const bool camera_request=cmd.rfind("CAMERA ",0)==0 || cmd.rfind("PATTERN ",0)==0 ||
            cmd.rfind("CAMERA_SMALL ",0)==0 || cmd.rfind("PATTERN_SMALL ",0)==0 ||
            cmd.rfind("CAMERA_VISION ",0)==0 || cmd.rfind("PATTERN_VISION ",0)==0 ||
            cmd.rfind("CAMERA_SMALL_VISION ",0)==0 || cmd.rfind("PATTERN_SMALL_VISION ",0)==0;
        const bool live=cmd=="CAMERA_LIVE" || cmd=="CAMERA_SMALL_LIVE";
        if(bench && (camera_request || cmd.rfind("MIC ",0)==0 || cmd.rfind("SPK_",0)==0)) break;
        // The session lasts at most one hour, the camera produces 15 fps.
        if(cmd.rfind("CALIB ",0)==0) line=video.configure(cmd.substr(6));
        else if(live) line=video.begin(cmd=="CAMERA_LIVE"?"CAMERA 60000":"CAMERA_SMALL 60000",60000);
        else if(camera_request) line=video.begin(cmd,300);
        else if(cmd=="VIDEO") line=video.next();
        else if(cmd=="VIDEO_SCALING") line=video.scaling();
        else if(cmd=="VIDEO_STOP") line=video.stop();
        else if(cmd.rfind("MIC ",0)==0) line=audio.begin(cmd,600);
        else if(cmd=="AUDIO") line=audio.next();
        else if(cmd=="AUDIO_STOP") line=audio.stop();
        need_reply=line.empty();
        if(!need_reply) {
            if(!c.send(line)) break;
            continue;
        }
        if(cmd=="STREAM" || cmd=="PHOTO" || (!bench && cmd.rfind("OUTPUT ",0)==0)) break;
        if(!reply(pair[0],cmd+"\n",Clock::now()+2s)) break;
    }
    shutdown(pair[0],SHUT_RDWR); close(pair[0]); worker.join();
}
in_addr wifi_address() {
    int fd=socket(AF_INET,SOCK_DGRAM,0);
    ifreq req{}; strcpy(req.ifr_name,"wlan0");
    in_addr ip{};
    if(fd>=0 && ioctl(fd,SIOCGIFADDR,&req)==0)
        ip=reinterpret_cast<sockaddr_in*>(&req.ifr_addr)->sin_addr;
    if(fd>=0) close(fd);
    return ip;
}
}

int main() {
    umask(077);
    std::signal(SIGPIPE,SIG_IGN);
    if(geteuid()!=0 || !s1::hardware::prepare()) return 6;
    int guard=s1::guard::spawn();
    if(guard<0) return 8;
    int preview[2];
    if(socketpair(AF_UNIX,SOCK_DGRAM,0,preview)) return 5;
    int camera=capture::start(true,preview[0],preview[1]);
    close(preview[1]);
    int mic=capture::start(false,camera);
    if(camera<0 || mic<0 || !s1::hardware::start(camera,mic)) return 5;
    if(chdir("/data/s1-launcher/work")) return 1;
    int projects[2];
    if(socketpair(AF_UNIX,SOCK_STREAM,0,projects)) return 5;
    auto manager=s1::onboard::prepare(preview[0],projects[1]);
    close(projects[1]);
    int power=-1;
    close(preview[0]);
    unsigned char key[32];
    if(!std::ifstream("../key",std::ios::binary).read((char*)key,32)) return 1;
    // Compile-time opt-in only. No remote command can grant a group.
    const gid_t groups[]={3003, // AID_INET
#ifdef S1_APP_GRAPHICS
        1003, // AID_GRAPHICS
#endif
    };
    if(setgroups(sizeof(groups)/sizeof(groups[0]),groups) || setgid(app_uid) || setuid(app_uid) ||
       getuid()!=app_uid || prctl(PR_SET_DUMPABLE,0)) return 2;
    try {
        const auto identity=s1::hardware::request(s1::Query::Identity);
        if(identity.find("\"uid\":0}")==std::string::npos) return 7;
        // Use a disposable unprivileged thread. Never move the TLS event loop.
        unsigned app_mask=0;
        int app_policy=-1;
        std::thread probe([&]{
            s1_place_current(S1_DEFAULT_APP_CPUS);
            app_mask=s1_current_cpus();
            app_policy=sched_getscheduler(0);
        });
        probe.join();
        cpu_profile="{\"live_camera\":true,\"app_mask\":"+std::to_string(app_mask)+",\"app_policy\":"+
            std::to_string(app_policy)+",\"uid\":"+std::to_string(getuid())+
            ",\"hw\":"+identity+"}";
    } catch(const std::exception&) { return 7; }
    static mbedtls_entropy_context entropy;
    static mbedtls_ctr_drbg_context rng;
    static mbedtls_ssl_config cfg;
    mbedtls_entropy_init(&entropy); mbedtls_ctr_drbg_init(&rng); mbedtls_ssl_config_init(&cfg);
    if(mbedtls_ctr_drbg_seed(&rng,mbedtls_entropy_func,&entropy,nullptr,0) ||
       mbedtls_ssl_config_defaults(&cfg,MBEDTLS_SSL_IS_SERVER,MBEDTLS_SSL_TRANSPORT_STREAM,MBEDTLS_SSL_PRESET_DEFAULT) ||
       mbedtls_ssl_conf_psk(&cfg,key,32,(const unsigned char*)"s1",2)) return 3;
    mbedtls_ssl_conf_rng(&cfg,mbedtls_ctr_drbg_random,&rng);
    mbedtls_ssl_conf_max_tls_version(&cfg,MBEDTLS_SSL_VERSION_TLS1_2);
    static const int suites[]={MBEDTLS_TLS_PSK_WITH_AES_128_GCM_SHA256,0};
    mbedtls_ssl_conf_ciphersuites(&cfg,suites);
    mbedtls_ssl_conf_read_timeout(&cfg,8000);
    for(;;sleep(2)) {
        sockaddr_in addr{};
        addr.sin_family=AF_INET; addr.sin_port=htons(38652);
        addr.sin_addr=wifi_address();
        if(!addr.sin_addr.s_addr) continue;
        int listener=socket(AF_INET,SOCK_STREAM,0);
        if(listener<0) continue;
        int yes=1;
        setsockopt(listener,SOL_SOCKET,SO_REUSEADDR,&yes,sizeof(yes));
        if(bind(listener,(sockaddr*)&addr,sizeof(addr)) || listen(listener,2)) {close(listener);return 4;}
        if(guard>=0) {
            if(!s1::guard::activate(guard)) { close(listener); return 8; }
            power=guard;
            guard=-1;
            s1::onboard::boot(manager);
        }
        while(wifi_address().s_addr==addr.sin_addr.s_addr) {
            if(!ready(listener,POLLIN,Clock::now()+3s)) continue;
            Channel c;
            c.peer.fd=accept(listener,nullptr,nullptr);
            if(c.peer.fd<0 || mbedtls_ssl_setup(&c.ssl,&cfg)) continue;
            timeval tv{8,0};
            setsockopt(c.peer.fd,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof(tv));
            setsockopt(c.peer.fd,IPPROTO_TCP,TCP_NODELAY,&yes,sizeof(yes));
            mbedtls_ssl_set_bio(&c.ssl,&c.peer,mbedtls_net_send,mbedtls_net_recv,mbedtls_net_recv_timeout);
            if(!mbedtls_ssl_handshake(&c.ssl)) {session(c,camera,mic,projects[0],power);mbedtls_ssl_close_notify(&c.ssl);}
        }
        close(listener);
    }
}
