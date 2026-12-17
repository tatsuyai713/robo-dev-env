#pragma once
#include <array>
#include <dlfcn.h>
#include <stdexcept>
#include <cstdint>
namespace s1 {
// API 19 tinyalsa. One block = 480 interleaved stereo samples per channel.
class Microphone {
    struct Config {
        unsigned channels=2,rate=48000,period_size=480,period_count=4;
        int format=0; // PCM_FORMAT_S16_LE
        unsigned start=0,stop=0,silence=0,reserved[16]{};
    };
    void* lib=nullptr;
    void* pcm=nullptr;
    int (*read_pcm)(void*,void*,unsigned)=nullptr;
    int (*close_pcm)(void*)=nullptr;
    template<typename T> T symbol(const char* name) {
        auto f=reinterpret_cast<T>(dlsym(lib,name));
        if(!f) throw std::runtime_error(name);
        return f;
    }
    void release() {
        if(pcm) close_pcm(pcm);
        if(lib) dlclose(lib);
    }
public:
    using Block=std::array<std::int16_t,960>;
    Microphone(const Microphone&)=delete;
    Microphone& operator=(const Microphone&)=delete;
    Microphone() {
        lib=dlopen("libtinyalsa.so",RTLD_NOW|RTLD_LOCAL);
        if(!lib) throw std::runtime_error("tinyalsa missing");
        try {
            auto open_pcm=symbol<void*(*)(unsigned,unsigned,unsigned,Config*)>("pcm_open");
            auto ready=symbol<int(*)(void*)>("pcm_is_ready");
            close_pcm=symbol<decltype(close_pcm)>("pcm_close");
            read_pcm=symbol<decltype(read_pcm)>("pcm_read");
            Config config;
            pcm=open_pcm(0,0,0x10000000u,&config);
            if(!pcm || !ready(pcm)) throw std::runtime_error("capture unavailable or busy");
        } catch(...) { release(); throw; }
    }
    ~Microphone(){ release(); }
    template<class Buffer> void read(Buffer& block) {
        static_assert(sizeof(block[0])==sizeof(int16_t));
        if(block.size()!=960 || read_pcm(pcm,block.data(),sizeof(Block))!=0) throw std::runtime_error("pcm_read failed");
    }
};
}
