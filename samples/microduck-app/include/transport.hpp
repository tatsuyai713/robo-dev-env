#pragma once
#include "behavior.hpp"
#include <functional>
#include <string>

using Exchange = std::function<Velocity(const std::string&)>;
void start_transport(int argc, char** argv, const std::function<void(Exchange)>& run);
