"""Check Native detector geometry and both search modes on the host."""
from pathlib import Path
import subprocess
import tempfile
import unittest

class BallDetectorTest(unittest.TestCase):
    def test_scales_and_background(self):
        src = Path(__file__).resolve().parents[1]/'robot/s1/vision/ball'
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'check'
            subprocess.run(['g++', '-std=c++17', '-O3', '-Wall', '-Werror', 'detector.cpp',
                            '-x', 'c++', '-', '-o', exe], cwd=src, check=True, text=True, input="""
#include "check.hpp"
int main() {
    if(!ball::check()) return 1;
    uint8_t p[14400]{};
    int count=0;
    if(ball::detect(p,false,&count).diameter || count!=1724) return 2;
    for(int y=0;y<90;y++)
        for(int x=0;x<160;x++) p[y*160+x]=x<80?210:35;
    if(ball::detect(p,true,&count).diameter || count) return 3;
}
""")
            subprocess.run([exe], check=True)
