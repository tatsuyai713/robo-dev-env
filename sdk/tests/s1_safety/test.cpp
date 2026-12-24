// Loopback only. No launcher, CAN or robot connection.
#include "telemetry_auth.hpp"
#include "wifi/stop_channel.hpp"
#include <cassert>
#include <csignal>
#include <iostream>
#include <thread>
#include <unistd.h>
#include <netinet/in.h>

int main(int argc, char** argv) {
    assert(argc==3);
    std::signal(SIGPIPE,SIG_IGN);
    s1::TelemetryAuth signer(argv[1]), verifier(argv[1]), wrong(argv[2]);
    std::vector<uint8_t> packet;
    signer.sign(1,{0,1,0,0,0xa5},packet);
    assert(verifier.verify(1,packet));
    assert(!verifier.verify(2,packet) && !wrong.verify(1,packet));
    for (auto& ch:packet) {
        ch ^= 1;
        assert(!verifier.verify(1,packet));
        ch ^= 1;
    }
    packet.resize(20);
    assert(!verifier.verify(1,packet));
    unsigned char key[32];
    assert(std::ifstream(argv[1],std::ios::binary).read((char*)key,32));
    s1::wifi::Server server;
    assert(server.init(key,1000));
    int listener=socket(AF_INET, SOCK_STREAM,0);
    sockaddr_in address{};
    address.sin_family=AF_INET;
    address.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    socklen_t size=sizeof(address);
    assert(!bind(listener,(sockaddr*)&address,size) && !listen(listener,4));
    assert(!getsockname(listener,(sockaddr*)&address,&size));
    auto& latch=s1::onboard::stop_latch;
    int pair[2];
    assert(!socketpair(AF_UNIX,SOCK_STREAM,0,pair));
    assert(latch.enter(pair[0]) && latch.renew(123456));
    std::atomic<bool> done{false};
    std::thread worker([&]{s1::wifi::safety_loop(listener,server,done);});
    std::cout<<ntohs(address.sin_port)<<std::endl;
    char byte;
    assert(read(pair[1],&byte,1)==0);
    assert(latch.latched() && !latch.renew(123) && !s1::onboard::bench_until.load());
    assert(!latch.reset());
    latch.leave();
    assert(!latch.enter(pair[0]));
    std::cout<<"stopped"<<std::endl;
    assert(std::cin.get()=='q');
    done.store(true);
    worker.join();
    assert(!latch.latched() && !s1::onboard::bench_until.load());
    assert(!latch.resident());  // the reset alone lets no resident app drive
    latch.started();
    assert(latch.resident());
    close(listener); close(pair[0]); close(pair[1]);
}
