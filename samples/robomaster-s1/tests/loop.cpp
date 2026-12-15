#include <s1/loop.hpp>
int main(){
    using namespace std::chrono_literals;
    unsigned seen = 0;
    auto read = []{return s1::Sample{};};
    auto publish = [&](const s1::Sample& s, s1::Tick t){
        if (t.sequence != seen || s.value != seen + 1) throw std::runtime_error("order");
        ++seen;
    };
    s1::run_loop(3, 20ms, read, [](auto& s, auto t){s.value = t.sequence + 1;}, publish);
    try {
        s1::run_loop(1, 1ms, read, [](auto&, auto){std::this_thread::sleep_for(5ms);},
                     [&](auto&,auto){++seen;});
    } catch (const std::runtime_error&) { return seen == 3 ? 0 : 1; }
    return 1;
}
