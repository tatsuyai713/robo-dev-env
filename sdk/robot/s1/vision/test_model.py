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
                        '-fPIC', '-shared', 'model.cpp', '../gal/luma.cpp', '-x', 'c++', '-', '-o', so],
                       check=True, text=True, cwd=HERE, input="""
#include "model.hpp"
#include "../gal/scale.hpp"
extern "C" void unpack(const uint8_t* p, uint8_t* y) { s1::gal::unpack_luma(p,y); }
extern "C" s1::vision::Result patches(const uint8_t* p) { return s1::vision::infer_patches(p); }
extern "C" s1::vision::Result gray(const uint8_t* p) { return s1::vision::infer_gray(p); }
extern "C" s1::vision::Result nv12(const uint8_t* p) { return s1::vision::infer_nv12(p); }
extern "C" s1::vision::Result evaluate(const uint8_t* p) { return s1::vision::infer(p); }
""")
        cls.unpack = ct.CDLL(str(so)).unpack
        cls.unpack.argtypes = [ct.c_void_p, ct.c_void_p]
        cls.unpack.restype = None
        cls.evaluate = ct.CDLL(str(so)).evaluate
        cls.evaluate.argtypes = [ct.c_void_p]
        cls.evaluate.restype = Result
        cls.nv12 = ct.CDLL(str(so)).nv12
        cls.nv12.argtypes = [ct.c_void_p]
        cls.nv12.restype = Result
        cls.gray = ct.CDLL(str(so)).gray
        cls.gray.argtypes = [ct.c_void_p]
        cls.gray.restype = Result
        cls.patches = ct.CDLL(str(so)).patches
        cls.patches.argtypes = [ct.c_void_p]
        cls.patches.restype = Result
        cls.w = train.fit(42)

    def setUp(self):
        self.frame = np.full((360, 640, 2), 64, dtype=np.uint8)
        # Chroma values should have no effect on inference.
        self.frame[:, :, 1] = np.random.default_rng(1).integers(256, size=(360, 640))

    def test_gal_luma(self):
        frame = np.random.default_rng(17).integers(256, size=self.frame.shape, dtype=np.uint8)
        gray = np.empty((360, 640), dtype=np.uint8)
        self.unpack(frame.ctypes.data, gray.ctypes.data)
        np.testing.assert_array_equal(gray, frame[:, :, 0])

    def test_absent(self):
        self.assertEqual(self.evaluate(None).score, 0)
        self.assertEqual(self.evaluate(self.frame.ctypes.data).score, 0)
        self.frame[6, :32, 0] = 235  # Two positive patches.
        self.assertEqual(self.evaluate(self.frame.ctypes.data).score, 0)
        self.frame[:, ::2, 0] = 255
        self.frame[:, 1::2, 0] = 185
        self.assertEqual(self.evaluate(self.frame.ctypes.data).score, 0)

    def test_nv12(self):
        self.frame[40:180, 100:270, 0] = 230
        pixels = np.random.default_rng(73).integers(256, size=(1080, 1280), dtype=np.uint8)
        pixels[:720:2, ::2] = self.frame[:, :, 0]
        expected = self.evaluate(self.frame.ctypes.data)
        self.assertGreater(expected.score, 0)
        self.assertEqual(bytes(self.nv12(pixels.ctypes.data)), bytes(expected))
        gray = np.ascontiguousarray(pixels[:720:2, ::2])
        self.assertEqual(bytes(self.gray(gray.ctypes.data)), bytes(expected))
        patches = np.ascontiguousarray(gray[6::12].reshape(30, 40, 16)[:, :, :8])
        self.assertEqual(bytes(self.patches(patches.ctypes.data)), bytes(expected))
        self.assertEqual(self.nv12(None).score, 0)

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
