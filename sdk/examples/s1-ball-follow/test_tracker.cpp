#include "tracker.hpp"
#include <cassert>
#include <cstdio>
int main() {
    static uint8_t frame[460800];
    std::fill_n(frame,460800,128);
    auto circle=[](int x0,int y0) {
        for(int y=-32;y<=32;y++)
            for(int x=-32;x<=32;x+=2) if(x*x+y*y<=1024) {
                auto* p=frame+(y0+y)*1280+2*(x0+x);
                p[1]=190; p[3]=80;
            }
    };
    // Edge clutter must not pull the centroid or create a false target.
    circle(0,120);
    assert(!ball::observe(frame).diameter);
    circle(320,180);
    // Either reject ambiguity or locate the complete target.
    auto interior=ball::observe(frame);
    assert(!interior.valid() || (std::abs(interior.x-320)<12 && std::abs(interior.y-180)<12));
    std::fill_n(frame,460800,128);
    circle(320,180);
    auto single=ball::observe(frame);
    assert(single.valid() && std::abs(single.x-320)<12 && std::abs(single.diameter-64)<10);
    circle(490,180);
    assert(!ball::observe(frame).diameter);
    Tracker t;
    double pan=0, tilt=0, position=0, travel=0;
    bool forward=false, reverse=false;
    for(int ms=0;ms<4300;ms+=40) {
        int now=ms+1000;
        auto d=fixture(ms);
        auto u=t.tick(now,now-20,now-10,d,pan,tilt,travel);
        assert(!t.fault);
        pan+=.04*u.yaw;
        tilt+=.04*u.pitch;
        position+=.04*u.vx;
        travel+=.04*std::abs(u.vx);
        forward|=u.vx>0;
        reverse|=u.vx<0;
        if(ms%400==0) std::printf("%d d=%.1f yaw=%.3f pitch=%.3f vx=%.3f pos=%.3f\n",ms,d.diameter,u.yaw,u.pitch,u.vx,position);
        assert(std::abs(u.vx)<=tracking_speed && (d.diameter || !(u.vx||u.pitch||u.yaw)));
        if (!d.diameter) assert(!(u.r||u.g||u.b));
        if (u.vx) assert(u.r>.6f && u.g<.4f && u.b<.4f);
    }
    assert(forward && reverse && travel>0);
    assert(follow(fixture(0)).yaw<0 && follow(fixture(0)).pitch<0);
    auto moving=[](){
        Tracker a;
        for(int i=1;i<=6;i++) a.tick(i,i,i,fixture(900),0,0,0);
        assert(a.u.vx>0);
        return a;
    };
    auto drop=moving();
    assert(!drop.tick(7,7,7,{},0,0,0).vx);
    auto camera=moving(), joints=moving(), limit=moving(), turned=moving();
    assert(!camera.tick(120,6,120,{},0,0,0).vx && camera.fault);
    assert(!joints.tick(120,120,6,{},0,0,0).vx && joints.fault);
    assert(limit.tick(7,7,7,fixture(900),0,0,.13).vx>0 && !limit.fault);
    assert(turned.tick(7,7,7,fixture(900),.2,0,0).vx>0);
    for(int side : {-1,1}) {
        Tracker continuous;
        auto far=fixture(0,side>0,.2*side);
        assert(far.valid());
        for(int k=1;k<=400;++k) {
            auto u=continuous.tick(k*20,k*20,k*20,far,.2*side,.33,k*.01);
            assert(!continuous.fault && continuous.turn*side>0 && side*u.pitch>0);
            assert((u.yaw+continuous.turn)*side>0);
        }
        assert(!continuous.tick(8020,8020,8020,{},.8*side,.33,4).vx && !continuous.turn);
        std::fill_n(frame,460800,128);
        circle(320-100*side,130);
        auto seen=ball::observe(frame,.2f*side);
        assert(seen.valid());
        auto cmd=follow(ball::observe(frame,.2f*side));
        assert(side*cmd.yaw>0 && cmd.pitch<0);
        auto moving=follow(fixture(900,false,.5f*side));
        assert(moving.vx>0 && side*moving.vy>0 && side*moving.wz>0);
        assert(std::hypot(moving.vx,moving.vy)<=tracking_speed+1e-6);
        // The diagnostic regression outputs must not change any command.
        auto changed=seen;
        changed.x=0; changed.y=0; changed.diameter=0;
        changed.logits[9]=changed.logits[10]=changed.logits[11]=100;
        auto other=follow(changed);
        assert(cmd.yaw==other.yaw && cmd.pitch==other.pitch && cmd.vx==other.vx &&
               cmd.vy==other.vy && cmd.wz==other.wz && cmd.r==other.r && cmd.g==other.g && cmd.b==other.b);
        assert(follow(fixture(3000)).vx<0);
    }
    std::puts("tracking, loss, stale sensors, continuous diagonal motion and rotation passed");
}
