#pragma once
#include <s1/gal/scale.hpp>
#include <dlfcn.h>
#include <memory>
#include <vector>
#include <cstring>
#include <stdexcept>
#include <cstdint>

namespace capture {
// L1860, Android API 19. Private ABI of the device's Hantro H1 encoder.
// No device addresses, filenames or codec parameters come from the network.
class Hantro {
    using U=uint32_t;
    using P=void*;
    static_assert(sizeof(P)==4);
    struct Linear { uint8_t* bytes; U bus,size; };
    struct Config { U stream,view,level,width,height,fps,den,scaled_w,scaled_h,refs; };
    struct Input {
        U reserved[4],y,u,v,increment;
        uint8_t* bytes;
        U bus,capacity,type,stabilization,ipf,ltrf;
    };
    struct Output { U type,size,other[64]; };
    static_assert(sizeof(Input)==60 && sizeof(Config)==40);
    P lib=nullptr,ewl=nullptr,enc=nullptr;
    Linear raw{},out{};
    Input input{};
    using Encode=int(*)(P,Input*,Output*,P,P);
    Encode encode_frame=nullptr;
    std::vector<uint8_t> headers;
    std::unique_ptr<s1::gal::CameraScale> scale;
    bool reduced=false;
    U interval=15;
    template<class F> F symbol(const char* name){
        auto fn=reinterpret_cast<F>(dlsym(lib,name));
        if(!fn) throw std::runtime_error(name);
        return fn;
    }
    template<class... A> void check(const char* name,A... args){
        int rc=symbol<int(*)(A...)>(name)(args...);
        if(rc) throw std::runtime_error(std::string(name)+"="+std::to_string(rc));
    }
    void allocate(Linear& mem,U size){
        check("EWLMallocLinear",ewl,size,&mem);
        if(!mem.bytes || !mem.bus || mem.size<size || mem.bus>UINT32_MAX-size)
            throw std::runtime_error("H1 buffer");
    }
public:
    Hantro()=default;
    Hantro(const Hantro&)=delete;
    ~Hantro(){
        if(!lib) return;
        if(enc) symbol<int(*)(P)>("H264EncRelease")(enc);
        if(ewl) {
            for(auto* mem:{&raw,&out}) if(mem->bytes)
                symbol<void(*)(P,Linear*)>("EWLFreeLinear")(ewl,mem);
            symbol<int(*)(P)>("EWLRelease")(ewl);
        }
        dlclose(lib);
    }
    void init(bool small,bool vision,U fps=15){
        interval=fps;
        const U w=small?640:1280,h=small?360:720;
        reduced=small;
        const U pixels=w*h;
        lib=dlopen("/system/lib/libOMX.hantro.H1.video.encoder.so",RTLD_NOW|RTLD_LOCAL);
        if(!lib) throw std::runtime_error("H1_load");
        for(auto name:{"EWLRelease","EWLFreeLinear","H264EncRelease"})
            if(!dlsym(lib,name)) throw std::runtime_error(name);
        encode_frame=symbol<Encode>("H264EncStrmEncode");
        U client=1;
        ewl=symbol<P(*)(U*)>("EWLInit")(&client);
        if(!ewl) throw std::runtime_error("EWLInit");
        allocate(raw,w*((h+15)&~15u)*(small?4:3)/2);
        allocate(out,2*1024*1024);
        Config config{0,0,31,w,h,fps,1,0,0,1};
        check("H264EncInit",&config,&enc);
        U pre[64]{},rate[64]{};
        check("H264EncGetPreProcessing",enc,pre);
        pre[0]=w; pre[1]=h; pre[4]=small?3:1; // packed YUY2 or NV12
        check("H264EncSetPreProcessing",enc,pre);
        check("H264EncGetRateCtrl",enc,rate);
        rate[0]=1; rate[2]=0; rate[6]=small?800000:2400000; rate[9]=fps;
        check("H264EncSetRateCtrl",enc,rate);
        input.y=raw.bus;
        input.u=raw.bus+pixels;
        input.v=input.u;
        input.bytes=out.bytes; input.bus=out.bus; input.capacity=2*1024*1024;
        Output info{};
        check("H264EncStrmStart",enc,&input,&info);
        if(!info.size || info.size>input.capacity) throw std::runtime_error("H1_headers");
        headers.assign(out.bytes,out.bytes+info.size);
        if(small || vision) scale=std::make_unique<s1::gal::CameraScale>();
    }
    // The FIFO fills the destination hardware allocation directly. A 720p
    // stream with inference feeds two separate devices from one camera frame.
    uint8_t* luma() { return reduced?scale->luma():raw.bytes; }
    uint8_t* chroma() { return reduced?scale->chroma():raw.bytes+1280*720; }
    const uint8_t* prepare() {
        if(!scale) return nullptr;
        if(!reduced) {
            std::memcpy(scale->luma(),luma(),1280*720);
            std::memcpy(scale->chroma(),chroma(),1280*360);
        }
        return scale->submit();
    }
private:
    U submit(const uint8_t* scaled,unsigned i){
        if(reduced) std::memcpy(raw.bytes,scaled,640*360*2);
        input.increment=i?1:0;
        input.type=i%interval?1:0;
        input.ipf=input.type?3:2;
        Output info{};
        int rc=encode_frame(enc,&input,&info,nullptr,nullptr);
        if(rc!=1 || !info.size || info.size>input.capacity)
            throw std::runtime_error("H1_encode="+std::to_string(rc));
        return info.size;
    }
public:
    // The shared preview slot is owned exclusively until the F notification.
    U encode_into(uint8_t* dst,U capacity,unsigned i) {
        const U size=submit(nullptr,i);
        const size_t prefix=input.type?0:headers.size();
        if(prefix>capacity || size>capacity-prefix) throw std::runtime_error("H1 packet too large");
        if(prefix) std::memcpy(dst,headers.data(),prefix);
        std::memcpy(dst+prefix,out.bytes,size);
        return prefix+size;
    }
    std::vector<uint8_t> encode(const uint8_t* scaled,unsigned i){
        const U size=submit(scaled,i);
        std::vector<uint8_t> packet;
        packet.reserve(size+(input.type?0:headers.size()));
        if(!input.type) packet=headers;
        packet.insert(packet.end(),out.bytes,out.bytes+size);
        return packet;
    }
};
}
