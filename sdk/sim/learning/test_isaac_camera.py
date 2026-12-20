"""Isaac コンテナで実行する。./isaaclab.sh -p /robot-learning/test_isaac_camera.py."""
import importlib.util
import math
import sys
import unittest

import numpy as np


@unittest.skipUnless(importlib.util.find_spec("isaaclab"), "Isaac Lab が必要")
class TestCamera(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from isaaclab.app import AppLauncher
        args, sys.argv[1:] = sys.argv[1:], []
        cls.launcher = AppLauncher(headless=True)
        sys.argv[1:] = args
        from isaac_session import create_s1
        cls.robot, cls.scene, cls.mount, cls.renderer = create_s1()

    def capture(self, width, height, fovy, pose, gimbal, objects, world):
        self.mount.update(pose, gimbal)
        self.renderer.set_perspective(width, height, fovy)
        self.scene.configure(world, objects)
        return self.renderer.render(width, height, *self.scene.mesh())

    def image(self, ball=None, pose=(0., 0., 0.), gimbal=(0., 0.), w=640, h=360, fovy=58.72, world=None):
        objects = [] if ball is None else [dict(type='sphere', position=ball[:3], color=ball[3:], radius=.05)]
        frame = self.capture(w, h, fovy, pose, gimbal, objects, world or ('ball' if ball else 'arena'))
        return np.frombuffer(frame, dtype=np.uint8).reshape(h, w, 3)

    def test_unsupported_geometry(self):
        from isaac_geometry import geometry
        from pxr import Usd, UsdGeom
        # 円柱にも半径がある。誤って球として処理しないことを確認する。
        stage = Usd.Stage.CreateInMemory()
        cylinder = UsdGeom.Cylinder.Define(stage, '/Cylinder')
        with self.assertRaisesRegex(ValueError, 'Cylinder'):
            geometry([cylinder])

    def test_repeat_capture(self):
        from unittest.mock import patch
        position = [.8, .1, .05]
        objects = [dict(type='sphere', radius=.05, position=position, color=[225, 35, 35])]
        initial = self.capture(320, 180, 58.72, (0., 0., 0.), (0., 0.), objects, 'ball')
        mesh, colors = self.renderer.mesh, self.renderer.faces
        def render():
            return self.renderer.render(320, 180, *self.scene.mesh())
        with patch.object(mesh, 'refit', wraps=mesh.refit) as refit:
            self.scene.move([position])
            self.assertEqual(initial, render())
            self.renderer.set_perspective(320, 180, 40.)
            self.assertNotEqual(initial, render())
            refit.assert_not_called()
            self.renderer.set_perspective(320, 180, 58.72)
            self.scene.move([[.8, -.1, .05]])
            after = render()
            self.assertNotEqual(initial, after)
            self.assertEqual(after, render())
            refit.assert_called_once()
            self.assertIs(self.renderer.faces, colors)

    def test_depth_and_motion(self):
        # 2 球のうち赤いほうを手前の青い箱で隠し、続いて箱を横に移動する。
        objects = [
            dict(type='sphere', position=(.8, 0., .05), color=(225, 35, 35), radius=.05),
            dict(type='sphere', position=(.8, .3, .08), color=(25, 215, 40), radius=.08),
            dict(type='box', position=(.5, 0., .1), color=(30, 55, 225), size=(.1, .2, .2)),
        ]
        def sample():
            data = self.capture(640, 360, 58.72, (0., 0., 0.), (0., 0.), objects, 'ball-dark')
            return np.frombuffer(data, np.uint8).reshape(360, 640, 3)

        before = sample()
        self.assertGreater(before[276, 320, 2], 170)
        self.assertGreater(before[:, :, 1].max(), 200)
        self.assertLess(before[:, :, 0].max(), 100)
        objects[2]['position'] = (.5, -.3, .1)
        self.assertGreater(sample()[276, 320, 0], 200)
        self.assertEqual(self.scene.stage.GetPrimAtPath('/World/Objects/Object2').GetTypeName(), 'Cube')

    def assertColor(self, pixel, color):
        # 環境光 80% と面の角度で決まる拡散光 20% が全色に同じ比率で掛かる。
        expected = np.array(color)
        scale = max(pixel) / max(color)
        self.assertTrue(.79 <= scale <= 1.01, (pixel, color))
        np.testing.assert_allclose(pixel, expected * scale, atol=1.1)

    def test_ball_backgrounds(self):
        # 背景を変更しても同じ場所に同じ球が写る。
        ball = (.8, 0., .05, 225, 35, 35)
        for world, wall, floor in (
                ('ball-panels', (255, 189, 36), tuple(self.image()[-1, 320])),
                ('ball-dark', (56, 56, 56), (36, 36, 36)),
                ('ball-court', (204, 204, 204), (43, 123, 77))):
            with self.subTest(world=world):
                rgb = self.image(ball, world=world)
                self.assertColor(rgb[180, 220], wall)
                self.assertColor(rgb[-1, 320], floor)
                self.assertTupleEqual(tuple(rgb[276, 320]), (225, 35, 35))

    def test_court_markings(self):
        # 光軸を真下に向け、中央の画素が調べたい床座標を指すよう補正する。
        tilt = math.pi / 2 + .04161
        ahead = .07453 * math.cos(tilt) + .0295 * math.sin(tilt)
        def white(x, y):
            pose = (x - ahead, y - .00034, 0.)
            pixel = self.image(pose=pose, gimbal=(0., -math.degrees(tilt)),
                               w=1, h=1, world='ball-court')[0, 0]
            return (pixel == 255).all()

        for side in (-1, 1):
            for offset in (.019, .021):
                self.assertEqual(white(side * offset, .5), offset < .02)
                self.assertEqual(white(side * (1.5 + offset), .5), offset < .02)
                self.assertEqual(white(.5, side * (1.5 - offset)), offset < .02)
            self.assertFalse(white(0., side * 1.53))

    def test_gimbal_and_sphere(self):
        ball = (.8, .25, .05, 225, 35, 35)
        y, x = np.where(self.image(ball)[:, :, 0] > 165)
        self.assertAlmostEqual(x.mean(), 208., delta=2.)
        self.assertAlmostEqual(y.mean(), 276., delta=2.)
        self.assertAlmostEqual(np.ptp(x), 48., delta=3.)
        right = self.image(ball, gimbal=(10., 0.))
        self.assertLess(np.where(right[:, :, 0] > 165)[1].mean(), x.mean())
        down = self.image(ball, gimbal=(0., -10.))
        self.assertLess(np.where(down[:, :, 0] > 165)[0].mean(), y.mean())
        self.assertFalse((self.image(ball, pose=(0., 0., math.pi))[:, :, 0] > 165).any())

    def test_pose_color_and_lens(self):
        ball = (.2, .65, .05, 25, 215, 40)
        pose = (.2, -.1, math.pi / 2)
        for size, fovy, ratio in ((360, 58.72, 1.), (720, 58.72, 2.), (360, 36., 1.73)):
            rgb = self.image(ball, pose, (0., -16.074349), w=size*16//9, h=size, fovy=fovy)
            y, x = np.where(rgb[:, :, 1] > 175)
            self.assertAlmostEqual(np.ptp(x), 46.5 * ratio, delta=3.)
            self.assertAlmostEqual(x.mean(), rgb.shape[1] / 2, delta=2.)
            self.assertAlmostEqual(y.mean(), size / 2, delta=4.)
            self.assertEqual(rgb[:, :, 1].max(), 215)

    def test_walls_floor_and_panels(self):
        for i, color in enumerate(((56,128,217), (51,166,110), (250,138,59), (166,77,196))):
            rgb = self.image(pose=(0., 0., i * math.pi / 2))
            self.assertColor(rgb[75, 320], color)
        rgb = self.image()
        self.assertColor(rgb[180, 220], (255,189,36))
        self.assertColor(rgb[180, 420], (240,71,48))
        self.assertColor(rgb[193, 320], (240,245,255))
        # arena は床材に車体と同じ色を乗算する。ball は無着色の市松模様。
        for world, dark, light in [('arena', (14, 21, 29), (32, 43, 54)),
                                   ('ball', (61, 74, 87), (140, 153, 163))]:
            row = self.image(world=world)[-1]
            self.assertColor(row[row[:, 0].argmin()], dark)
            self.assertColor(row[row[:, 0].argmax()], light)


if __name__ == '__main__':
    result = unittest.main(exit=False).result
    if not result.wasSuccessful():
        # Kit の高速終了は終了コードを 0 にするため、失敗を先に返す。
        sys.exit(1)
    if hasattr(TestCamera, 'launcher'):
        TestCamera.launcher.app.close(skip_cleanup=True)
    sys.exit(not result.wasSuccessful())
