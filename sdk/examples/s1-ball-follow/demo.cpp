#include "follow.hpp"
extern "C" int predict(const uint8_t* pixels,float pan,float* out) {
    auto d=ball::infer(pixels,pan);
    std::copy_n(d.logits,12,out);
    auto cmd=follow(d);
    float commands[]={cmd.vx,cmd.vy,cmd.wz,cmd.yaw,cmd.pitch,cmd.r,cmd.g,cmd.b};
    std::copy_n(commands,8,out+12);
    return d.valid();
}
