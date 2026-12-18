#pragma once
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <dlfcn.h>
#include <unistd.h>

namespace s1::gal {
using Handle=void*;
struct Rect { int left,top,right,bottom; };
struct Driver {
    Handle lib=nullptr,os=nullptr,hal=nullptr,engine=nullptr;
    unsigned model=0,revision=0;
    Driver()=default;
    Driver(const Driver&)=delete;
    template<class... Args> int call(const char* name,Args... args) const {
        auto fn=reinterpret_cast<int(*)(Args...)>(dlsym(lib,name));
        if(!fn) throw std::runtime_error(name);
        int status=fn(args...);
        if(status<0) throw std::runtime_error(std::string(name)+" status="+std::to_string(status));
        return status;
    }
    void init() {
        if(access("/dev/graphics/galcore",R_OK|W_OK)) throw std::runtime_error("galcore access");
        lib=dlopen("/system/lib/libGAL.so",RTLD_NOW|RTLD_LOCAL);
        if(!lib) throw std::runtime_error(dlerror());
        call("gcoOS_Construct",Handle{},&os);
        call("gcoHAL_Construct",Handle{},os,&hal);
        call("gcoHAL_SetHardwareType",hal,2);
        unsigned features=0,minor=0;
        call("gcoHAL_QueryChipIdentity",hal,&model,&revision,&features,&minor);
        if(call("gcoHAL_IsFeatureAvailable",hal,0)!=1) throw std::runtime_error("No 2D pipeline");
        call("gcoHAL_Get2DEngine",hal,&engine);
    }
    ~Driver(){
        try {
            if(hal) call("gcoHAL_Destroy",hal);
            if(os) call("gcoOS_Destroy",os);
        } catch(...) {}
        if(lib) dlclose(lib);
    }
};
struct Surface {
    Driver& d;
    Handle h=nullptr,planes[3]{};
    int stride=0;
    Rect bounds{};
    explicit Surface(Driver& driver): d(driver) {}
    Surface(const Surface&)=delete;
    void allocate(int width,int height,int format) {
        bounds={0,0,width,height};
        d.call("gcoSURF_Construct",d.hal,width,height,1,6,format,1,&h);
        int w=0,y=0;
        d.call("gcoSURF_GetAlignedSize",h,&w,&y,&stride);
        uint32_t physical[3]{};
        d.call("gcoSURF_Lock",h,physical,planes);
        if(!planes[0] || w<width || y<height || stride<width)
            throw std::runtime_error("invalid allocation");
    }
    ~Surface(){
        try {
            if(planes[0]) d.call("gcoSURF_Unlock",h,planes[0]);
            if(h) d.call("gcoSURF_Destroy",h);
        } catch(...) {}
    }
    void scale(Surface& dest) {
        d.call("gcoSURF_CPUCacheOperation",h,1);
        d.call("gcoSURF_FilterBlit",h,dest.h,&bounds,&dest.bounds,Handle{});
        d.call("gco2D_Flush",d.engine);
        d.call("gcoHAL_Commit",d.hal,1);
        d.call("gcoSURF_CPUCacheOperation",dest.h,2);
    }
};
}

namespace s1::gal {
// 1280x720 NV12 -> 640x360 packed YUY2 for the Hantro H1 input.
// Keep the surfaces locked while the stream is active. Synchronize each access.
void unpack_luma(const uint8_t* yuy2, uint8_t* gray);
class CameraScale {
    Driver driver;
    Surface source{driver},target{driver};
public:
    Driver& context() { return driver; }
    CameraScale() {
        driver.init();
        source.allocate(1280,720,504); // NV12
        target.allocate(640,360,500);  // YUY2
        if(!source.planes[1] || source.stride!=1280 || target.stride!=1280)
            throw std::runtime_error("unsupported Vivante camera layout");
    }
    uint8_t* luma() { return static_cast<uint8_t*>(source.planes[0]); }
    uint8_t* chroma() { return static_cast<uint8_t*>(source.planes[1]); }
    // Borrowed YUY2 view. Valid until the next submit or surface destruction.
    const uint8_t* submit() {
        source.scale(target);
        return static_cast<const uint8_t*>(target.planes[0]);
    }
};
}
