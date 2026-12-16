import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'wifi'))
from s1_ros2 import lens
import units as real_units

W, H = 1280, 720
K = [.75*W, 0, W*.5+11, 0, .74*W, H*.5-7, 0, 0, 1]
D = [-.29, .09, .001, -.002, -.03]


def scene(width, height, fovy):
    """A colored pinhole view of a wall at z=1. Smooth, so that sampling is exact."""
    f = height/2/np.tan(np.radians(fovy/2))
    x, y = np.meshgrid((np.arange(width)-(width-1)/2)/f, (np.arange(height)-(height-1)/2)/f)
    return color(x, y)


def color(x, y):
    return np.stack([127+100*np.sin(7*x+1), 127+100*np.sin(6*y), 127+100*np.sin(4*(x+y))], -1).round().astype(np.uint8)


class LensTests(TestCase):
    def test_distorted_image_matches_the_camera_model(self):
        value = lens.Lens(K, D, W, H)
        image = value.distort(scene(*value.render_size, value.fovy))
        self.assertEqual(image.shape, (H, W, 3))
        self.assertEqual(value.missing, 0)
        # Project known points through OpenCV's independent forward model.
        points = np.random.default_rng(1).uniform((-.6, -.33), (.6, .33), (400, 2))
        uv = cv2.projectPoints(np.column_stack((points, np.ones(400))), np.zeros(3), np.zeros(3),
                               np.float64(K).reshape(3, 3), np.float64(D))[0].reshape(-1, 2)
        seen = cv2.remap(image, np.float32(uv[:, :1]), np.float32(uv[:, 1:]), cv2.INTER_LINEAR)[:, 0]
        self.assertLess(np.abs(seen.astype(int)-color(*points.T)).max(), 4)
        ideal = (points*(K[0], K[4])+(K[2], K[5]))
        self.assertGreater(np.linalg.norm(uv-ideal, axis=1).max(), 20)

    def test_correction_returns_the_pinhole_view(self):
        value = lens.Lens(K, D, W, H)
        image = value.correct(value.distort(scene(*value.render_size, value.fovy))).astype(int)
        x, y = np.meshgrid((np.arange(W)-K[2])/K[0], (np.arange(H)-K[5])/K[4])
        error = np.abs(image-color(x, y))[120:-120, 200:-200]
        self.assertLess(error.max(), 5)
        self.assertEqual(value.info()['d'], D)

    def test_zero_distortion_and_640(self):
        value = lens.Lens([480, 0, 319.5, 0, 480, 179.5, 0, 0, 1], [0]*5, 640, 360)
        self.assertAlmostEqual(value.fovy, 2*np.degrees(np.arctan(value.render_size[1]/960)))
        image = value.distort(scene(*value.render_size, value.fovy)).astype(int)
        x, y = np.meshgrid((np.arange(640)-319.5)/480, (np.arange(360)-179.5)/480)
        self.assertLess(np.abs(image-color(x, y)).max(), 4)

    def test_unusable_coefficients(self):
        with self.assertRaisesRegex(ValueError, 'no valid rays'):
            lens.Lens(K, [-3, 0, 0, 0, 0], W, H)


class SelectionTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dev = Path(temp.name)
        self.root = dev/'settings/s1-pair'
        self.config = dev/'settings/s1.json'
        self.units = SimpleNamespace(ROOT=self.root, WORK=dev, labels=real_units.labels,
                                     unit_id=real_units.unit_id, peer_ids=self.peers)
        for index, uid in enumerate(('TEST1234567A', 'TEST1234567B')):
            (self.root/uid).mkdir(parents=True)
            (self.root/uid/'key').write_bytes(bytes([index])*32)
            (self.root/uid/'address').write_text('192.0.2.1')
            (self.root/uid/'serial').write_text(uid)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in ('S1_ID', 'S1_SIM_LENS'):
            os.environ.pop(key, None)

    def peers(self):
        with patch.object(real_units, 'ROOT', self.root):
            return real_units.peer_ids()

    def calibrate(self, uid, fx=960.):
        folder = self.root/uid/'camera/1280x720'
        folder.mkdir(parents=True)
        (folder/'camera.json').write_text(json.dumps(dict(
            serial=uid, distortion_model='plumb_bob', width=W, height=H, k=[fx]+K[1:], d=D)))
        return folder

    def load(self):
        return lens.load(W, H, self.units)

    def test_selected_robot_and_override(self):
        self.calibrate('TEST1234567A', 900.)
        self.calibrate('TEST1234567B', 1000.)
        self.assertIsNone(self.load()[0])
        (self.root/'selected').write_text('TEST1234567B\n')
        value, text = self.load()
        self.assertEqual(value.k[0, 0], 1000)
        self.assertIn('TEST1234567B, image_raw distorted', text)
        os.environ['S1_ID'] = 'test1234567a'
        self.assertEqual(self.load()[0].k[0, 0], 900)
        os.environ['S1_ID'] = 'TYPO'
        with self.assertRaisesRegex(ValueError, 'Unknown S1_ID'):
            self.load()

    def test_pinhole_setting(self):
        self.calibrate('TEST1234567A')
        (self.root/'selected').write_text('TEST1234567A')
        self.assertIsNotNone(self.load()[0])
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text('{"sim.camera": "pinhole"}')
        self.assertIsNone(self.load()[0])
        os.environ['S1_SIM_LENS'] = 'robot'
        self.assertIsNotNone(self.load()[0])

    def test_missing_or_foreign_calibration(self):
        (self.root/'selected').write_text('TEST1234567A')
        value, text = self.load()
        self.assertIsNone(value)
        self.assertIn('has no 1280x720 calibration', text)
        folder = self.calibrate('TEST1234567A')
        data = json.loads((folder/'camera.json').read_text())
        (folder/'camera.json').write_text(json.dumps(dict(data, serial='TEST1234567B')))
        with self.assertRaisesRegex(ValueError, 'Invalid S1 camera calibration'):
            self.load()
