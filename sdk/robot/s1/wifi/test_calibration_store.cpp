// Host test of the onboard calibration file and of the two camera outputs.
#undef NDEBUG
#include "calibration_store.hpp"
#include <cassert>
#include <chrono>
#include <cstring>
#include <iostream>

using namespace capture;
int main(int argc,char** argv) {
    assert(argc==2);
    const std::string folder=argv[1],path=folder+"/camera.calib";
    const std::string good="1280 960 947.2 651 353 -0.28999999999999998 0.089999999999999997 0.001 -0.002 -0.029999999999999999";
    assert(!load_calibration(path).width && read_calibration(path).empty());
    assert(store_calibration(path,"OFF")=="OK\n");
    for(const std::string bad:{"","1280","640 480 480 320 180 0 0 0 0 0","1280 960 947 651 353 0 0 0 0 nan",
                               "1280 960 947 651 353 0 0 0 0 0 1","1280 960 947 2000 353 0 0 0 0 0"})
        assert(store_calibration(path,bad)=="ERR calibration\n" && !load_calibration(path).width);
    assert(store_calibration(path,good)=="OK\n" && read_calibration(path)==good);
    assert(store_calibration(path,"1280 1 1 1 1 1 1 1 1 1")=="ERR calibration\n" && read_calibration(path)==good);
    const auto c=load_calibration(path);
    assert(c.width==1280 && c.p[0]==960 && c.p[8]==-.03);
    // A link planted by an app must not be followed or overwritten.
    const auto other=folder+"/other",link=folder+"/link";
    assert(store_calibration(other,good)=="OK\n" && !symlink(other.c_str(),link.c_str()));
    assert(read_calibration(link).empty());
    assert(store_calibration(link,good)=="OK\n" && read_calibration(link)==good);
    assert(store_calibration(path,"OFF")=="OK\n" && !load_calibration(path).width);
    assert(store_calibration(folder+"/missing/x",good)=="ERR storage\n");

    // Separate output: same pixels as in place, and the source stays untouched.
    constexpr size_t plane=1280*720;
    std::vector<uint8_t> source(plane*3/2),output(plane*3/2);
    for(size_t i=0;i<source.size();++i) source[i]=(i*29u+(i>>5))%256;
    const auto before=source;
    auto expected=source;
    Rectifier rectify(c);
    rectify.nv12(expected.data(),expected.data()+plane);
    const auto start=std::chrono::steady_clock::now();
    for(int i=0;i<30;++i) rectify.nv12(source.data(),source.data()+plane,output.data(),output.data()+plane);
    std::cout<<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()/30<<" ms per frame\n";
    assert(source==before && output==expected && output!=source);
}
