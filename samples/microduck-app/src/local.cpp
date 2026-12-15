#include "transport.hpp"
void start_transport(int, char**, const std::function<void(Exchange)>& run) {
    run([](const std::string&) { return Velocity{}; });
}
