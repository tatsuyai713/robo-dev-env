// Host harness for the same session-local endpoint used on Android.
#include <s1/wifi/topic_link.hpp>
#include <iostream>
int main() {
    TopicLink link;
    auto endpoint=link.open();
    if(endpoint.empty()) return 1;
    std::cout<<endpoint<<std::endl;
    std::string op;
    unsigned n;
    while(std::cin>>op>>n) {
        if(op!="ZENOH" || n>16384 || std::cin.get()!='\n') return 2;
        std::string data(n,'\0');
        if(!std::cin.read(data.data(),n)) return 3;
        std::cout<<link.exchange(data)<<std::flush;
    }
}
