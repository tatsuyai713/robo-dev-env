#include <string>
#include "peer.hpp"

constexpr char greeting[] = "Hello from RoboMaster S1!";

// Input: the latest sdk/raw JSON. Return the text for user/hello.
std::string control(const std::string& raw) {
    return greeting;
}

int main() { return run_application(control); }
