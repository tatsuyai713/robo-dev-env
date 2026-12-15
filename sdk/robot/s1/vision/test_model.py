"""Run the host implementation on synthetic frames, without an S1."""
import ctypes as ct
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np

import train

HERE = Path(__file__).resolve().parent


class Result(ct.Structure):
    _fields_ = [(name, ct.c_float) for name in ('x', 'y', 'score')]


class ModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        so = Path(tmp.name)/'model.so'
        subprocess.run(['g++', '-std=c++17', '-O3', '-Wall', '-Wextra', '-Werror',
                        '-fPIC', '-shared', 'model.cpp', '-x', 'c++', '-', '-o', so],
                       check=True, text=True, cwd=HERE, input="""
#include "model.hpp"
extern "C" s1::vision::Result evaluate(const uint8_t* p) { return s1::vision::infer(p); }
""")
        cls.evaluate = ct.CDLL(str(so)).evaluate
        cls.evaluate.argtypes = [ct.c_void_p]
        cls.evaluate.restype = Result
        cls.w = train.fit(42)

    def setUp(self):
        self.frame = np.full((360, 640, 2), 64, dtype=np.uint8)
        # Chroma values should have no effect on inference.
        self.frame[:, :, 1] = np.random.default_rng(1).integers(256, size=(360, 640))

    def test_absent(self):
        self.assertEqual(self.evaluate(None).score, 0)
        self.assertEqual(self.evaluate(self.frame.ctypes.data).score, 0)
        self.frame[6, :32, 0] = 235  # Two positive patches.
        self.assertEqual(self.evaluate(self.frame.ctypes.data).score, 0)
        self.frame[:, ::2, 0] = 255
        self.frame[:, 1::2, 0] = 185
        self.assertEqual(self.evaluate(self.frame.ctypes.data).score, 0)

    def test_location(self):
        for x, y in ((0, 0), (137, 91), (544, 288)):
            self.frame[:, :, 0] = 70
            self.frame[y:y+72, x:x+96, 0] = 230
            r = self.evaluate(self.frame.ctypes.data)
            self.assertAlmostEqual(r.x*640, x+48, delta=8)
            self.assertAlmostEqual(r.y*360, y+36, delta=6)
            self.assertTrue(.8 <= r.score <= 1.)

    def test_reference(self):
        # Check deployed coefficients and normalization against NumPy training.
        rng = np.random.default_rng(42)
        self.frame[:, :, 0] = rng.integers(185, 236, size=(360, 640))
        patches = self.frame[6::12, :, 0].reshape(30, 40, 16)[:, :, :8].astype(float)
        mean = patches.mean(axis=-1)
        d = np.abs(patches[:, :, ::2]-patches[:, :, 1::2]).mean(axis=-1)
        p = train.sigmoid(self.w[0] + self.w[1]*(mean-200)/32 + self.w[2]*d/32)
        y, x = np.where(p >= .8)
        r = self.evaluate(self.frame.ctypes.data)
        self.assertAlmostEqual(r.score, p[y, x].mean(), delta=1e-5)
        self.assertAlmostEqual(r.x, np.average(x*16+4, weights=p[y, x])/640, delta=1e-5)
        self.assertAlmostEqual(r.y, np.average(y*12+6.5, weights=p[y, x])/360, delta=1e-5)


if __name__ == '__main__':
    unittest.main()
