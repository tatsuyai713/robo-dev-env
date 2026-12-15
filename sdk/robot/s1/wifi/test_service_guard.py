import subprocess
import tempfile
import unittest
from pathlib import Path


class GuardTest(unittest.TestCase):
    def test_service_lifecycle(self):
        code = r"""
#include "service_guard.hpp"
#include <cassert>
#include <map>
#include <string>
#include <vector>
using namespace std;
struct Init {
    map<string,string> services{{"dji_vision","running"},{"dji_camera","running"},
                                {"dji_sw_uav","running"}};
    vector<string> events;
    string fail;
    bool adb_ready() { return fail!="adb" && !(fail=="adb_lost" && !events.empty()); }
    bool enabled() { return services.at("dji_sw_uav")=="running"; }
    bool state(string k,string v) { return services.at(k)==v; }
    bool stop(string k) {
        assert(k=="dji_camera" || k=="dji_vision");
        events.push_back("-"+k);
        if(fail==k) return false;
        if(fail!="timeout") services.at(k)="stopped";
        if(fail=="lost") services.at("dji_sw_uav")="stopped";
        return true;
    }
    bool start(string k) {
        events.push_back("+"+k);
        services.at(k)="running";
        return true;
    }
    bool wait(string k,string v) { return state(k,v); }
    void watch() {
        assert(enabled() && state("dji_camera","stopped") && state("dji_vision","stopped"));
        events.push_back("exit");
    }
};
int main() {
    Init a;
    assert(s1::guard::supervise(a));
    assert((a.events==vector<string>{"-dji_vision","-dji_camera","exit","+dji_camera","+dji_vision"}));
    for(auto mode: {"dji_camera","dji_vision","timeout","lost","adb_lost"}) {
        Init b; b.fail=mode;
        assert(!s1::guard::supervise(b));
        assert(b.state("dji_camera","running") && b.state("dji_vision","running"));
        for(auto event:b.events) assert(event.find("sw_uav")==string::npos && event!="exit");
    }
    Init offline; offline.fail="adb";
    assert(!s1::guard::supervise(offline) && offline.events.empty());
    Init c; c.services["dji_sw_uav"]="stopped";
    assert(!s1::guard::supervise(c) && c.events.empty());
    Init d; d.services["dji_camera"]="stopped";
    assert(!s1::guard::supervise(d) && d.state("dji_camera","stopped"));
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'guard'
            subprocess.run(['g++','-std=c++17','-I',str(Path(__file__).parent),
                            '-x','c++','-','-o',str(out)],input=code,text=True,check=True)
            subprocess.run([out],check=True)
