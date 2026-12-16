"""End-to-end calibration with a virtual 640x360 camera; never opens hardware."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import calib


class Calibration(unittest.TestCase):
    def test_projected_board(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        uid = 'TEST12345678'
        self.enterContext(patch.object(calib.units, 'ROOT', root))
        self.enterContext(patch('subprocess.check_output', return_value=uid))
        def cli(cmd):
            with patch.object(sys, 'argv', ['calib', cmd, '--size', '640x360']), \
                    contextlib.redirect_stdout(io.StringIO()):
                calib.main()
        path = root/uid/'camera/640x360'
        folder = path/'views'
        folder.mkdir(parents=True)
        with self.assertRaises(ValueError):
            cli('save')
        k = np.float64([[440,0,320],[0,440,180],[0,0,1]])
        texture = np.uint8((np.indices((7,10)).sum(0) % 2)*255)
        texture = cv2.resize(texture, (1000,700), interpolation=cv2.INTER_NEAREST)
        board = np.float32([[-5,-3.5,0],[5,-3.5,0],[5,3.5,0],[-5,3.5,0]])*.025
        src = np.float32([[0,0],[999,0],[999,699],[0,699]])
        for i in range(16):
            rot = np.float64([.32*np.sin(i), .45*np.cos(i), .12*np.sin(i*2)])
            pos = np.float64([.075*(i%4-1.5), .039*(i//4-1.5), .49+.03*(i%3)])
            dst = cv2.projectPoints(board, rot, pos, k, None)[0]
            image = cv2.warpPerspective(texture, cv2.getPerspectiveTransform(src, dst),
                                        (640,360), borderValue=255)
            cv2.imwrite(str(folder/f'{i}.png'), cv2.GaussianBlur(image, (3,3), .8))
        cli('save')
        data = json.loads((path/'camera.json').read_text())
        self.assertAlmostEqual(data['k'][0], 440, delta=12)
        self.assertLess(data['rms_px'], .5)
        self.assertAlmostEqual(data['fov_deg'][0], 72.05, delta=4)
        with self.assertRaises(ValueError):
            cli('save')
        with self.assertRaisesRegex(ValueError, '1280x720'):
            cli('on')
        cli('check')
        self.assertEqual(cv2.imread(str(path/'check.jpg')).shape, (360,1280,3))


class Switch(unittest.TestCase):
    """s1 calib on/off against a fake Launcher."""
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.uid = 'TEST12345678'
        self.path = self.root/self.uid/'camera/1280x720'
        self.path.mkdir(parents=True)
        self.save()
        self.enterContext(patch.object(calib.units, 'ROOT', self.root))
        self.enterContext(patch('subprocess.check_output', return_value=self.uid))
        self.enterContext(patch.object(calib, 'robot', self.robot))
        self.state = 'OFF'
        self.legacy = self.offline = False

    def save(self, fx=960.):
        (self.path/'camera.json').write_text(json.dumps(dict(
            serial=self.uid, distortion_model='plumb_bob', width=1280, height=720,
            k=[fx,0,651,0,947.2,353,0,0,1], d=[-.29,.09,.001,-.002,-.03])))

    def robot(self, uid, command):
        self.assertEqual(uid, self.uid)
        if self.offline:
            raise ConnectionRefusedError('offline')
        if self.legacy:
            return 'REJECTED'
        if command != 'CALIB_STATUS':
            self.state = command.split(' ', 1)[1]
            return 'OK'
        return self.state

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['calib', *args]), contextlib.redirect_stdout(out):
            calib.main()
        return out.getvalue()

    def test_coefficients_reach_the_robot(self):
        self.assertIn('undistortion OFF', self.cli('status'))
        self.cli('on')
        self.assertTrue(self.state.startswith('1280 960 947.2'))
        self.assertIn('undistortion ON\n', self.cli('status'))
        self.save(970.)
        self.assertIn('other coefficients', self.cli('status'))
        with self.assertRaisesRegex(ValueError, 'calib off'):
            self.cli('start')
        self.cli('off')
        self.assertEqual(self.state, 'OFF')
        self.assertFalse((self.path/'undistort.on').exists())

    def test_never_reports_on_without_the_robot(self):
        self.legacy = True
        with self.assertRaisesRegex(ValueError, 's1 setup'):
            self.cli('on')
        self.legacy, self.offline = False, True
        with self.assertRaises(OSError):
            self.cli('on')
        self.assertFalse((self.path/'undistort.on').exists())
        self.assertIn('unknown', self.cli('status'))

    def test_enabled_by_another_pc(self):
        self.state = '1280 1000 1000 640 360 0 0 0 0 0'
        with self.assertRaisesRegex(ValueError, 'calib off'):
            self.cli('start')


def compare_reference(payload):
    """Compare every luma/chroma byte, including the last row and column."""
    for w in (640,1280):
        h = w*9//16
        sy = 1 if w == 640 else 2
        count = w*h + w*h//sy
        indices = np.arange(count, dtype=np.uint32)
        source = ((indices*29+(indices>>5))%256).astype(np.uint8)
        output = np.frombuffer(payload[:count], np.uint8)
        payload = payload[count:]
        for sx, ystep, black in ((1,1,16),(2,sy,128)):
            k = np.float64([[.75*w/sx,0,(w*.5+.5)/sx-.5],
                            [0,.74*w/ystep,(w*.28125+.5)/ystep-.5],[0,0,1]])
            d = np.float64([-.29,.09,.001,-.002,-.03])
            maps = cv2.initUndistortRectifyMap(k,d,None,k,(w//sx,h//ystep),cv2.CV_16SC2)
            def plane(data):
                if w == 640:
                    data = data[sx-1::2]
                else:
                    data = data[:w*h] if sx == 1 else data[w*h:]
                return data.reshape(h//ystep,w//sx,sx).squeeze()
            expected = cv2.remap(plane(source), *maps, cv2.INTER_LINEAR,
                                 borderValue=(black,black))
            np.testing.assert_array_equal(plane(output),expected)
    assert not payload


class OnboardParity(unittest.TestCase):
    def test_remap(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'test'
            subprocess.run(['c++','-std=c++17','-O2','-pthread',str(Path(__file__).with_name('test_rectify.cpp')),
                            '-o',str(exe)], check=True)
            compare_reference(subprocess.check_output([exe]))

    def test_onboard_file_and_outputs(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'test'
            subprocess.run(['c++','-std=c++17','-O2','-pthread',
                            str(Path(__file__).with_name('test_calibration_store.cpp')),'-o',str(exe)], check=True)
            subprocess.run([exe, tmp], check=True)
