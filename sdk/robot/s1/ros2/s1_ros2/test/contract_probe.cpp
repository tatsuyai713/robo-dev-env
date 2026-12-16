// Prints the robot's own JSON on this PC. The contract test compares its keys with the SIM.
#include "raw.hpp"
#include "system.hpp"
#include "input_state.hpp"
#include <iostream>
#define __ANDROID__ 1
#include "services.hpp"
int main() {
    std::cout<<s1::raw_json()<<'\n'<<s1::system_json()<<'\n'<<s1::services_json()<<'\n'<<s1::input_state_json()<<std::endl;
}
