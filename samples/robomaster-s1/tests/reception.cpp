#include <s1/subscription.hpp>
#include <stdexcept>
#include <iostream>

int main() {
    auto has=[](const std::string& text,const char* want) {
        if(text.find(want)==std::string::npos) throw std::runtime_error(text);
    };
    s1::SensorSubscription idle;
    has(idle.json(),R"("reason":"disabled","reception":{"received":0,"age_ns":null)");
    s1::subscription_detail::Reception stats;
    stats.observe(65535,0);
    has(stats.json(0,1),R"("interval_ns":null)");
    stats.observe(0,20000000);
    stats.observe(3,80000000);
    stats.observe(3,81000000);
    stats.observe(1,100000000);
    const auto result=stats.json(7,220000000);
    has(result,R"("received":5,"age_ns":120000000,"interval_ns":19000000,)");
    has(result,R"("mean_interval_ns":25000000,"max_interval_ns":60000000,"mean_abs_jitter_ns":15000000,)");
    has(result,R"("wire_seq_skipped":2,"wire_seq_duplicates":1,"wire_seq_backwards":1,"queue_dropped":7})");
    std::cout<<idle.json()<<'\n'<<result<<'\n';
}
