"""Exercise the physical command mixer without connecting to a robot."""
from pathlib import Path
import subprocess
import tempfile


def test_body_velocity_envelope():
    source = r"""
#include <s1/mecanum.hpp>
#include <cassert>
int main() {
    using namespace s1;
    const Mecanum mixer(.05,.1,.1,drive_wheel_rad_s);
    for (double x : {-1.5,0.,1.5}) for (double y : {-1.5,0.,1.5})
        for(double yaw : {-2.,0.,2.}) {
            const auto b=body_command(x,y,yaw);
            auto wheels=mixer.inverse(b[0],b[1],b[2]);
            auto actual=mixer.forward(wheels);
            for(double w:wheels) assert(std::abs(w)<=49.);
            for(int i=0;i<3;++i) assert(std::abs(actual[i]-b[i])<1e-9);
            assert(std::abs(std::hypot(b[0],b[1])-((x||y)?1.5:0.))<1e-9);
            assert(std::abs(b[0]*y-b[1]*x)<1e-9);
            assert(std::abs(b[2]-std::clamp(yaw,-drive_yaw_rad_s,drive_yaw_rad_s))<1e-9);
        }
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp)/'mixer'
        subprocess.run(['c++', '-std=c++17', '-x', 'c++', '-I', Path(__file__).resolve().parents[1]/'robot',
                        '-', '-o', binary], input=source, text=True, check=True)
        subprocess.run([binary], check=True)
