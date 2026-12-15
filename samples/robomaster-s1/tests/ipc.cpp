#include <s1/wifi/internal_ipc.hpp>
#include <s1/launcher.hpp>
#include <iostream>
#include <thread>
#include <vector>

void check(bool ok) {
    if(!ok) throw std::runtime_error("IPC verification failed");
}
int main(int, char** argv) {
    if(std::string(argv[0])=="./user") {
        check(geteuid()!=0);
        check(std::string(getenv("ZENOH_CONNECT"))=="tcp/127.0.0.1:17492");
        check(std::string(getenv("ROS_DOMAIN_ID"))=="91");
        check(fcntl(3,F_GETFD)==-1 && errno==EBADF);
        char ch;
        check(read(0,&ch,1)==0);
        std::cout << "ok" << std::endl;
        return 0;
    }
    auto handler=[](s1::Query op)->std::string {
        if(op==s1::Query::System) return std::string(9000,'x');
        return op==s1::Query::Raw?"{\"rx\":42}":"{}";
    };
    int fds[2];
    check(!socketpair(AF_UNIX,SOCK_SEQPACKET,0,fds));
    std::thread service([&]{s1::ipc::dispatch(fds[1],handler);close(fds[1]);});
    for(auto bytes:std::vector<std::vector<unsigned char>>{{1},{1,0},{1,255},{2,1},{1,2,3},{1,5}}) {
        check(send(fds[0],bytes.data(),bytes.size(),0)==ssize_t(bytes.size()));
        char response[16];
        check(recv(fds[0],response,sizeof response,0)==4);
        check(std::string(response,4)=="null");
    }
    check(s1::ipc::query(fds[0],s1::Query::Raw)=="{\"rx\":42}");
    close(fds[0]);
    service.join();
    if(!geteuid()) {
        s1::Launcher app;
        check(!app.start("tcp/127.0.0.1:17492",91));
        return 0;
    }
    char dir[]="/tmp/s1-ipc-XXXXXX";
    check(mkdtemp(dir) && !chdir(dir) && !symlink("/proc/self/exe","user"));
    std::signal(SIGPIPE,SIG_IGN);
    {
        s1::Launcher app;
        check(app.start("tcp/127.0.0.1:17492",91));
        bool output=false,exited=false;
        for(int i=0;i<200;++i) {
            auto result=app.tick();
            if(result=="-1:6f6b0a") output=true;
            if(result=="0:") {exited=true;break;}
            usleep(10000);
        }
        check(output && exited);
    }
    check(!unlink("user") && !chdir("/") && !rmdir(dir));
}
