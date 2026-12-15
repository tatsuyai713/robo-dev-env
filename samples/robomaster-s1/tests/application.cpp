#include "application.hpp"
int main(){
    s1::Sample frame;
    update(frame,1.25);
    auto plain=s1::encode(frame,8);
    if (plain.find("\"seq\":8,")==std::string::npos || plain.find("gyro")!=std::string::npos) return 1;
    frame.gyro=s1::Vector{1,2,3};
    if (s1::encode(frame,9).find("\"gyro\":[1,2,3]")==std::string::npos) return 2;
    frame.value=NAN;
    try { s1::encode(frame,10); } catch(const std::invalid_argument&){return 0;}
    return 3;
}
