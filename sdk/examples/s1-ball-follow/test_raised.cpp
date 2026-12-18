#define BALL_RAISED 1
#include "tracker.hpp"
#include <cassert>
int main(){
    Tracker t;
    for(int i=1;i<8;i++) t.tick(i,i,i,fixture(900),.15,0,.6);
    assert(t.u.vx>0);
    assert(!t.tick(150,7,150,fixture(900),.15,0,.7).vx && !t.fault);
    for(int i=151;i<159;i++) t.tick(i,i,i,fixture(3000),.15,0,.7);
    assert(t.u.vx<0);
    assert(!t.tick(160,160,160,{},.15,0,.7).vx);
}
