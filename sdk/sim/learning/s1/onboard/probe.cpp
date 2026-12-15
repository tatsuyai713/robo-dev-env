#include <dlfcn.h>
#include "gpu.hpp"
#include <unistd.h>
int main() {
    std::printf("UID=%d\n",int(geteuid()));
    std::fflush(stdout);
    for(auto path:{"/dev/graphics/galcore","/dev/galcore","/dev/ion","/system/lib/egl","/system/lib/libOpenCL.so"}) {
        std::printf("%s readable=%d writable=%d\n",path,access(path,R_OK)==0,access(path,W_OK)==0);
    }
    std::fflush(stdout);
    if(auto lib=dlopen("libOpenCL.so",RTLD_NOW)) {
        using Platforms=int(*)(unsigned,void**,unsigned*);
        using Devices=int(*)(void*,unsigned long long,unsigned,void**,unsigned*);
        auto platforms=reinterpret_cast<Platforms>(dlsym(lib,"clGetPlatformIDs"));
        auto devices=reinterpret_cast<Devices>(dlsym(lib,"clGetDeviceIDs"));
        void* platform=nullptr; unsigned n=0;
        int rc=platforms?platforms(1,&platform,&n):-1;
        std::printf("CL platforms=%u rc=%d\n",n,rc);
        if(rc==0 && n && devices) {
            unsigned count=0; int dr=devices(platform,4,0,nullptr,&count);
            std::printf("CL GPUs=%u rc=%d\n",count,dr);
        }
    } else std::printf("CL error %s\n",dlerror());
    std::fflush(stdout);
    Gpu gpu;
    try {
        float w1[8][2]={{1,0},{0,1}},w2[2][8]={{1,0},{0,1}};
        gpu.init(w1,w2);
        auto v=gpu.infer({1,-1},1);
        float error=std::max(std::abs(v[0]-std::tanh(std::tanh(1.f))),
                             std::abs(v[1]+std::tanh(std::tanh(1.f))));
        std::printf("renderer=%s hardware=%d max_error=%.6f\n",gpu.renderer.c_str(),gpu.hardware,error);
        return error<.01f && gpu.hardware?0:2;
    } catch(const std::exception& ex) {
        std::printf("GPU unavailable: %s EGL=0x%x renderer=%s\n",ex.what(),eglGetError(),gpu.renderer.c_str());
        return 3;
    }
}
