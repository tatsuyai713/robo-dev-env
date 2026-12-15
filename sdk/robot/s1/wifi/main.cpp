// Paired S1 application deployment. Fixed image slot, no shell or path arguments.
#include <s1/agent_session.hpp>
#include "capture.hpp"
#include "hardware.hpp"
#include "service_guard.hpp"
#include "topic_link.hpp"
#include <mbedtls/ssl.h>
#include <mbedtls/net_sockets.h>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>
#include <mbedtls/sha256.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/prctl.h>
#include <net/if.h>
#include <netinet/tcp.h>
#include <grp.h>
#include <elf.h>
#include <fstream>
#include <thread>
#include <cstring>

namespace {
constexpr unsigned max_image = 32*1024*1024;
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
        while((value.size()<=160 || (value.size()<=1950 && value.rfind("SPK_DATA ",0)==0)) && read(&c,1)) {
            if(c=='\n') return true;
            if(c<' ' || c>'~') return false;
            value+=c;
        }
        return false;
    }
};

std::string digest(const std::string& data) {
    unsigned char raw[32];
    if(mbedtls_sha256((const unsigned char*)data.data(),data.size(),raw,0)) return {};
    std::string s;
    for(auto v:raw) { s+="0123456789abcdef"[v>>4]; s+="0123456789abcdef"[v&15]; }
    return s;
}
bool valid(const std::string& data,const std::string& hash) {
    if(data.size()<sizeof(Elf32_Ehdr) || hash.size()!=64) return false;
    Elf32_Ehdr hdr;
    memcpy(&hdr,data.data(),sizeof(hdr));
    return !memcmp(hdr.e_ident,ELFMAG,SELFMAG) && hdr.e_ident[EI_CLASS]==ELFCLASS32 &&
        hdr.e_ident[EI_DATA]==ELFDATA2LSB && hdr.e_machine==EM_ARM && hdr.e_type==ET_DYN &&
        digest(data)==hash;
}
bool install(Channel& c,unsigned size,const std::string& hash) {
    if(size>max_image || !size) return false;
    std::string data(size,'\0');
    if(!c.read(data.data(),size) || !valid(data,hash)) return false;
    unlink(".stage");
    int fd=open(".stage",O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0700);
    if(fd<0) return false;
    bool ok=write(fd,data.data(),size)==ssize_t(size) && !fsync(fd);
    close(fd);
    if(!ok || rename(".stage","user")) { unlink(".stage"); return false; }
    return true;
}
bool verify(const std::string& expected) {
    int fd=open("user",O_RDONLY|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0) return false;
    struct stat st{};
    bool ok=!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size>0 && st.st_size<=max_image;
    if(ok) {
        std::string data(st.st_size,'\0');
        ok=read(fd,data.data(),data.size())==st.st_size && valid(data,expected);
    }
    close(fd);
    return ok;
}

void session(Channel& c,int camera,int mic) {
    std::string cmd;
    if(!c.command(cmd)) return;
    if(cmd=="CPU_STATUS") { c.send(cpu_profile+"\n"); return; }
    if(cmd=="STATUS") { c.send("S1-WIFI-1 29051\n"); return; }
    if(cmd.rfind("DEPLOY ",0)==0) {
        std::istringstream in(cmd);
        std::string op,hash,extra; unsigned size;
        if(in>>op>>size>>hash && !(in>>extra) && install(c,size,hash)) c.send("STORED "+hash+"\n");
        else c.send("REJECTED\n");
        return;
    }
    const bool bench=cmd=="BENCH";
    const bool app=cmd.rfind("RUN ",0)==0;
    TopicLink topics;
    std::string endpoint;
    unsigned domain=0;
    if(app) {
        std::istringstream in(cmd.substr(4));
        std::string hash,extra;
        if(!(in>>hash>>domain) || domain>232 || in>>extra || !verify(hash) ||
           (endpoint=topics.open()).empty()) { c.send("REJECTED\n"); return; }
    } else if(!bench && cmd!="SDK") { c.send("REJECTED\n"); return; }
    int pair[2];
    if(socketpair(AF_UNIX,SOCK_STREAM,0,pair)) return;
    std::thread worker([&]{
        try {
            serve(pair[1],Clock::now()+1h,bench,app,s1::hardware::request,endpoint,domain);
        } catch(const std::exception&) {
            // A failed hardware request ends this session and its child app.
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
        if(app && cmd.rfind("ZENOH ",0)==0) {
            std::istringstream in(cmd.substr(6));
            unsigned n;
            std::string extra;
            if(!(in>>n) || in>>extra || n>16384) break;
            std::string data(n,'\0');
            if(n && !c.read(data.data(),n)) break;
            if(!c.send(topics.exchange(data))) break;
            need_reply=false;
            continue;
        }
        const bool camera_request=cmd.rfind("CAMERA ",0)==0 || cmd.rfind("PATTERN ",0)==0 ||
            cmd.rfind("CAMERA_SMALL ",0)==0 || cmd.rfind("PATTERN_SMALL ",0)==0 ||
            cmd.rfind("CAMERA_VISION ",0)==0 || cmd.rfind("PATTERN_VISION ",0)==0 ||
            cmd.rfind("CAMERA_SMALL_VISION ",0)==0 || cmd.rfind("PATTERN_SMALL_VISION ",0)==0;
        const bool live=cmd=="CAMERA_LIVE" || cmd=="CAMERA_SMALL_LIVE";
        if(bench && (camera_request || cmd.rfind("MIC ",0)==0 || cmd.rfind("SPK_",0)==0)) break;
        // The session lasts at most one hour, the camera produces 15 fps.
        if(live) line=video.begin(cmd=="CAMERA_LIVE"?"CAMERA 60000":"CAMERA_SMALL 60000",60000);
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
    int camera=capture::start(true);
    int mic=capture::start(false,camera);
    if(camera<0 || mic<0 || !s1::hardware::start(camera,mic)) return 5;
    unsigned char key[32];
    if(chdir("/data/s1-launcher/work") || !std::ifstream("../key",std::ios::binary).read((char*)key,32)) return 1;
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
            guard=-1;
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
            if(!mbedtls_ssl_handshake(&c.ssl)) {session(c,camera,mic);mbedtls_ssl_close_notify(&c.ssl);}
        }
        close(listener);
    }
}
