"""The static verifier never connects during these tests."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
import s1_verify
import s1_onboard
import s1_once


class StaticVerification(unittest.TestCase):
    digest = 'e9' * 32

    @unittest.skipUnless(shutil.which('g++'), 'requires g++')
    def test_odometry_quaternion(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path/'model.hpp').write_text('#include <algorithm>\nnamespace model {void forward(const float*,float*){}}')
            (path/'reference.hpp').write_text('float samples[1][7], tolerance; const char digest[] = "";')
            (path/'test.cpp').write_text("""
#define VERIFY_OFFLINE
#define main verifier_main
#include "s1_verify.cpp"
#undef main
#include <cassert>
int main() {
    assert(checked_yaw(0,0,0,1) == 0);
    assert(std::abs(checked_yaw(0,0,0.707107,0.707107) - 1.5707963) < 1e-5);
    for (double w : {0., 0.98, 2., double(INFINITY), double(NAN)}) {
        try { checked_yaw(0,0,0,w); return 1; }
        catch (const std::runtime_error&) {}
    }
}
""")
            subprocess.run(['g++', '-std=c++17', '-I', tmp, '-I', SDK/'tools', 'test.cpp', '-o', 'check'],
                           cwd=tmp, check=True)
            subprocess.run([path/'check'], check=True)

    def test_receipt(self):
        line = f'S1_VERIFY {self.digest} 1e-8 200 20.1 120 150 170'
        result = s1_verify.receipt(line, self.digest, False)
        self.assertFalse(result['drive'])
        self.assertEqual(result['live'], 200)
        self.assertEqual(result['p95_us'], 150)
        for bad in ('', line + '\n' + line, line.replace(self.digest, 'a'*64),
                    line.replace('200', '199'), line.replace('1e-8', 'nan'),
                    line.replace('1e-8', '0.01'), line.replace('150', 'inf'),
                    line.replace('170', '140')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                s1_verify.receipt(bad, self.digest, False)
        with self.assertRaises(ValueError):
            s1_verify.receipt(f'S1_VERIFY {self.digest} 0 0', self.digest, False)

    def test_wifi_only(self):
        with patch.dict(os.environ, S1_APP_TRANSPORT='usb'), patch.object(s1_once, 'launch') as launch:
            with self.assertRaises(ValueError):
                s1_verify.device(Path('bundle'))
            launch.assert_not_called()

    def test_temporary_session_cleanup(self):
        app = Mock()
        cleaned = []

        @contextmanager
        def temporary(bundle, uid):
            self.assertEqual((bundle, uid), (Path('bundle'), 'mock'))
            try:
                yield app
            finally:
                cleaned.append(True)

        with patch.object(s1_onboard, 'via_wifi', return_value=True), patch.object(s1_once, 'launch', temporary), \
                patch.object(s1_verify.subprocess, 'check_output', return_value='mock'):
            app.poll.return_value = 0
            app.log.return_value = 'receipt'
            self.assertEqual(s1_verify.device(Path('bundle')), 'receipt')
            app.poll.return_value = 1
            with self.assertRaises(RuntimeError):
                s1_verify.device(Path('bundle'))
            app.poll.return_value = None
            with patch.object(s1_verify.time, 'monotonic', side_effect=[0., 31.]), self.assertRaises(TimeoutError):
                s1_verify.device(Path('bundle'))
        self.assertEqual(len(cleaned), 3)


if __name__ == '__main__':
    unittest.main()
