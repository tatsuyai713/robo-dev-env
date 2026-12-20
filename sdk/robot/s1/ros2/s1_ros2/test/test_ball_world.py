"""The ball world (scene.py): the target of sdk/training/ball-follow in the SIM camera.

The expected images come from the camera model alone: the pose of camera_optical_link in the robot
description (camera.urdf.xacro) and f = 320 px at 640x360 (fovy 58.72 deg at 1280x720), ray-cast
against the ball like visual.py does. The SIM frames go through the robot's YUY2 path.
"""
from collections import deque
import json
import math
import os
from pathlib import Path
import signal
import struct
import subprocess
import time
from unittest import TestCase, skipIf
from unittest.mock import patch
import uuid
from xml.etree import ElementTree

import av
import numpy as np

from s1_ros2 import scene
from s1_ros2.physics import Physics, mj
from s1_ros2.sim_camera import gc320_yuy2

MODEL = Path(__file__).resolve().parents[1]/'models/s1.xml'
DESCRIPTION = Path(__file__).resolve().parents[2]/'robomaster_description/urdf/robomaster_s1.urdf.xacro'
F = 320.  # px at 640x360: 180/tan(58.72/2 deg)
W, H = 640, 360


def _transform(xyz, rpy):
    (r, p, y), m = rpy, np.eye(4)
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    m[:3, :3] = [[cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr],
                 [sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr],
                 [-sp, cp*sr, cp*cr]]
    m[:3, 3] = xyz
    return m


def optical_pose():
    """camera_optical_link in base_link (on the floor) at zero joint angles, from the robot description."""
    from s1_ros2.model import description
    root = ElementTree.fromstring(description(DESCRIPTION, True))
    parent = {j.find('child').get('link'): j for j in root.findall('joint')}
    link, pose = 'camera_optical_link', np.eye(4)
    while link in parent:
        joint = parent[link]
        origin = joint.find('origin')
        pose = _transform(np.fromstring(origin.get('xyz', '0 0 0'), sep=' '),
                          np.fromstring(origin.get('rpy', '0 0 0'), sep=' ')) @ pose
        link = joint.find('parent').get('link')
    return pose


def expected_mask(center, pose):
    """Pixels of 640x360 whose centre ray hits the ball. pose: optical frame in odom (x right, y down, z ahead)."""
    c = pose[:3, :3].T @ (np.asarray(center) - pose[:3, 3])
    u = (np.arange(W)+.5-W/2)/F
    v = (np.arange(H)+.5-H/2)/F
    rays = np.stack(np.broadcast_arrays(u[None, :], v[:, None], 1.), -1)
    dot = rays @ c
    return (dot > 0) & (dot**2 - (rays**2).sum(-1)*(c @ c - scene.BALL_RADIUS**2) >= 0)


def yuy2_of(rgb):
    """The robot's 640x360 YUY2 of a 1280x720 render (sim_camera.py: NV12, then the GC320 scale)."""
    nv12 = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format='rgb24').reformat(format='nv12').to_ndarray()
    return gc320_yuy2(nv12, 1280, 720)


def ball_mask(yuy2):
    """Strongly coloured pixels: the backdrop of the ball world is grey."""
    pairs = yuy2.reshape(H, W//2, 4).astype(int)
    chroma = np.abs(pairs[..., 1]-128)+np.abs(pairs[..., 3]-128)
    return np.repeat(chroma > 40, 2, axis=1)


def centroid(mask):
    rows, cols = np.nonzero(mask)
    return np.array([cols.mean()+.5, rows.mean()+.5]), len(rows)


def bt601(rgb):
    """visual.py: BT.601 limited range."""
    r, g, b = rgb
    return 16+.257*r+.504*g+.098*b, 128-.148*r-.291*g+.439*b, 128+.439*r-.368*g-.071*b


class Options(TestCase):
    def test_default_world_and_parsing(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(scene.world_name(), 'arena')
            ball = scene.Ball.from_env()
        self.assertEqual((ball.path, ball.at, ball.color), ('static', (.8, 0.), scene.PALETTE['red']))
        ball = scene.Ball.from_env(dict(S1_SIM_BALL='line', S1_SIM_BALL_AT='1.0,-0.2', S1_SIM_BALL_SPAN='.4',
                                        S1_SIM_BALL_SPEED='.2', S1_SIM_BALL_COLOR='10,20,30'))
        self.assertEqual((ball.path, ball.at, ball.span, ball.speed, ball.color),
                         ('line', (1., -.2), .4, .2, (10, 20, 30)))
        for bad in (dict(S1_SIM_BALL='zigzag'), dict(S1_SIM_BALL_AT='1'), dict(S1_SIM_BALL_AT='3,0'),
                    dict(S1_SIM_BALL_COLOR='grey'), dict(S1_SIM_BALL_SPEED='-1'),
                    dict(S1_SIM_BALL='circle', S1_SIM_BALL_AT='1.8,0')):
            with self.subTest(env=bad), self.assertRaises(ValueError):
                scene.Ball.from_env(bad)
        with self.assertRaises(ValueError):
            scene.world_name('moon')

    def test_objects_and_primary_ball(self):
        box = dict(type='box', size=[.1, .2, .3], position=[.8, 0, .15], color=[1, 2, 3])
        sphere = dict(type='sphere', radius=.1, position=[1, 0, .25], color=[4, 5, 6])
        objects = scene.parse_objects(json.dumps([box, sphere, dict(sphere, id='target')]))
        self.assertIs(scene.primary_ball(objects), objects[1])
        self.assertIsNone(scene.primary_ball(objects[:1]))
        self.assertEqual(objects[1].position(3.), (1., 0., .25))
        self.assertEqual(scene.render_objects(objects, 1.)[2], dict(sphere, id='target'))
        self.assertIsNone(scene.primary_ball(scene.parse_objects(json.dumps([dict(sphere, target=False)]))))
        with patch.dict(os.environ, S1_SIM_OBJECTS='[]', S1_SIM_BALL='invalid'):
            self.assertEqual(scene.objects_for('ball'), [])

    def test_world_file(self):
        self.assertEqual(scene.parse_world('{"objects":[]}'), ('ball', '[]'))
        self.assertEqual(scene.parse_world('{"background":"arena","objects":[]}'), ('arena', '[]'))
        for data in ({}, {'objects': [], 'unknown': 0}, {'background': 'moon', 'objects': []},
                     {'objects': [dict(type='sphere')]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                scene.parse_world(json.dumps(data))

    def test_invalid_objects(self):
        sphere = dict(type='sphere', radius=.05, position=[1, 0, .05], color=[255, 0, 0])
        box = dict(type='box', size=[.1, .2, .3], position=[.8, 0, .15], color=[1, 2, 3])
        for items in (None, {}, [None], [{}], [dict(sphere, id='a'), dict(box, id='a')],
                      [dict(sphere, target=True)]*2, [dict(box, target=True)], [dict(box, size=[1, 0, .1])],
                      [dict(box, position=[1.96, 0, .15])], [dict(box, size=[.1, .1, .31])]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                scene.parse_objects(json.dumps(items))
        for changes in (dict(radius=0), dict(radius=float('nan')), dict(radius=True), dict(position=[0, 0]),
                        dict(motion='line', position=[1, 1.8, .05]), dict(motion='circle', position=[1.9, 0, .05]),
                        dict(motion='unknown'), dict(speed=-1), dict(span=0), dict(color=[0, 0, 256]),
                        dict(color=[1.5, 0, 0]), dict(target=1), dict(id=''), dict(extra='?')):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, r'S1_SIM_OBJECTS\[0\]'):
                scene.parse_objects(json.dumps([dict(sphere, **changes)]))
        with self.assertRaisesRegex(ValueError, 'JSON'):
            scene.parse_objects('[')

    def test_paths(self):
        static = scene.Ball()
        self.assertEqual(static.position(0.), static.position(12.3))
        self.assertEqual(static.position(0.), (.8, 0., scene.BALL_RADIUS))
        circle = scene.Ball('circle', (1., .1), span=.3, speed=.15)
        np.testing.assert_allclose(circle.position(0.)[:2], (.7, .1))
        period = math.tau*.3/.15
        np.testing.assert_allclose(circle.position(period/4)[:2], (1., -.2), atol=1e-12)
        np.testing.assert_allclose(circle.position(period)[:2], (.7, .1), atol=1e-12)
        line = scene.Ball('line', (1., 0.), span=.3, speed=.15)
        for t, y in ((0., 0.), (1., .15), (2., .3), (4., 0.), (6., -.3), (8., 0.), (9., .15)):
            np.testing.assert_allclose(line.position(t), (1., y, scene.BALL_RADIUS), atol=1e-12)


class BallWorld(TestCase):
    def physics(self, **kwargs):
        sim = Physics(path=MODEL, **kwargs)
        self.addCleanup(sim.close)
        return sim

    def test_default_world_unchanged(self):
        sim = self.physics()
        reference = mj.MjModel.from_xml_path(str(MODEL))
        self.assertEqual((sim.world, sim.ball, sim.ball_position, sim.model.nmocap), ('arena', None, None, 0))
        self.assertEqual((sim.model.ngeom, sim.model.nbody, sim.model.nlight),
                         (reference.ngeom, reference.nbody, reference.nlight))
        np.testing.assert_array_equal(sim.model.geom_rgba, reference.geom_rgba)
        self.assertEqual(scene.model_xml(MODEL), MODEL.read_text())

    def test_shared_background(self):
        # 既存 XML を直接使う arena も含め、両 SIM 共通の箱の中心・全幅・色に一致すること。
        for world in scene.WORLDS:
            with self.subTest(world=world):
                model = self.physics(world=world).model
                layout = scene.background(world)
                ids = np.flatnonzero((model.geom_bodyid == 0) & (model.geom_type == mj.mjtGeom.mjGEOM_BOX))
                self.assertEqual(len(ids), len(layout['boxes']))
                for idx, box in zip(ids, layout['boxes']):
                    np.testing.assert_allclose(model.geom_pos[idx], box['position'])
                    np.testing.assert_allclose(2*model.geom_size[idx], box['size'])
                    np.testing.assert_allclose(255*model.geom_rgba[idx, :3], box['color'], atol=.51)

    def test_camera_is_the_robot_description(self):
        """The MuJoCo camera has the pose of camera_optical_link (its -z is the optical axis)."""
        sim, pose = self.physics(), optical_pose()
        np.testing.assert_allclose(sim.data.cam_xpos[0], pose[:3, 3], atol=1e-4)
        axes = sim.data.cam_xmat[0].reshape(3, 3)
        np.testing.assert_allclose(axes[:, 0], pose[:3, 0], atol=1e-4)    # right
        np.testing.assert_allclose(-axes[:, 1], pose[:3, 1], atol=1e-4)   # down
        np.testing.assert_allclose(-axes[:, 2], pose[:3, 2], atol=1e-4)   # ahead, 2.4 deg up
        self.assertAlmostEqual(F, H/2/math.tan(math.radians(sim.model.cam_fovy[0]/2)), places=1)

    def test_ball_in_the_robot_image(self):
        pose = optical_pose()
        for at, color, yaw in (((.8, 0.), 'red', 0.), ((.7, .3), 'green', 0.), ((1.1, -.3), 'blue', 0.),
                               ((.9, .15), 'yellow', .4)):
            with self.subTest(at=at, color=color, robot_yaw=yaw):
                ball = scene.Ball(at=at, color=scene.PALETTE[color])
                sim = self.physics(world='ball', ball=ball)
                sim.data.qpos[2] = yaw
                mj.mj_forward(sim.model, sim.data)
                yuy2 = yuy2_of(sim.render(1280, 720))
                turned = _transform((0, 0, 0), (0, 0, yaw)) @ pose
                want = expected_mask(sim.ball_position, turned)
                (u, v), n = centroid(ball_mask(yuy2))
                (eu, ev), en = centroid(want)
                self.assertLess(abs(u-eu), 1., (u, v, eu, ev))
                self.assertLess(abs(v-ev), 1., (u, v, eu, ev))
                self.assertLess(abs(math.sqrt(n)-math.sqrt(en)), .06*math.sqrt(en), (n, en))
                # The pixels facing the camera have the training colour (BT.601 limited, as visual.py).
                pairs = yuy2.reshape(H, W//2, 4).astype(int)
                y, u0, v0 = pairs[round(ev-.5), round(eu-.5)//2][[0, 1, 3]]
                np.testing.assert_allclose((y, u0, v0), bt601(ball.color), atol=4)
                sim.close()

    def test_independent_objects_in_camera(self):
        # 左に円運動する赤球、中央に緑の箱、右に直線運動する青球を置く。
        items = [dict(type='sphere', radius=.05, position=[.8, .25, .05], color=[250, 0, 0],
                      motion='circle', span=.1),
                 dict(type='box', position=[.8, 0, .1], size=[.1, .1, .2], color=[0, 250, 0]),
                 dict(type='sphere', radius=.07, position=[.8, -.25, .07], color=[0, 0, 250],
                      motion='line', id='blue', target=True)]
        with patch.dict(os.environ, S1_SIM_OBJECTS=json.dumps(items)):
            sim = self.physics(world='ball')
        self.assertEqual(sim.model.nmocap, 3)
        self.assertEqual(sim.ball.id, 'blue')
        self.assertEqual(sim.ball_position, (.8, -.25, .07))
        np.testing.assert_allclose(sim.model.geom('ball').size[0], .07)
        np.testing.assert_allclose(sim.model.geom('visual_object_1').size, [.05, .05, .1])
        frame = sim.render(W, H)
        for (row, column), item in zip(((290, 190), (255, 320), (270, 430)), items):
            np.testing.assert_allclose(frame[row, column], item['color'], atol=10)
        for name in ('visual_object_0', 'visual_object_1', 'ball'):
            geom = sim.model.geom(name)
            self.assertEqual((geom.contype[0], geom.conaffinity[0]), (0, 0))
        sim.step(.2)
        expected = scene.render_objects(sim.objects, .2)
        np.testing.assert_allclose(sim.data.mocap_pos, [obj['position'] for obj in expected])
        np.testing.assert_allclose(sim.ball_position, (.8, -.22, .07))
        np.testing.assert_allclose(sim.data.body('ball').xpos, sim.ball_position)
        self.assertLess(sim.data.mocap_pos[0, 1], .25)

    def test_objects_replace_default_ball_and_occlude(self):
        sphere = dict(type='sphere', radius=.05, position=[1, 0, .05], color=[240, 0, 0])
        box = dict(type='box', position=[.6, 0, .15], size=[.15, .3, .3], color=[0, 210, 0])
        with patch.dict(os.environ, S1_SIM_OBJECTS=json.dumps([box])):
            sim = self.physics(world='ball-court')
            self.assertIsNone(sim.ball)
            self.assertIsNone(sim.ball_position)
            self.assertEqual(sim.model.nmocap, 1)
        # arena にも配置できる。登録順序を入れ替えても手前の箱が奥の球を隠す。
        for items in ([sphere, box], [box, sphere]):
            with self.subTest(items=items), patch.dict(os.environ, S1_SIM_OBJECTS=json.dumps(items)):
                sim = self.physics(world='arena')
                rgb = sim.render(W, H)
                self.assertGreater(rgb[258, 320, 1], 150)
                self.assertLess(rgb[258, 320, 0], 30)
                sim.close()

    def test_ball_backgrounds(self):
        """同じ球と軌道を使い、背景だけが変わることを実際のカメラ画像で確認する。"""
        reference = self.physics(world='ball').model
        for world in ('ball-panels', 'ball-dark', 'ball-court'):
            with self.subTest(world=world):
                ball = scene.Ball('line', color=scene.PALETTE['magenta'])
                sim = self.physics(world=world, ball=ball)
                rgb = sim.render(W, H)
                np.testing.assert_allclose(rgb[276, 320], ball.color, atol=4)
                if world == 'ball-panels':
                    # 東の壁、黄パネル、赤パネル。
                    np.testing.assert_allclose(rgb[150, 150], [56, 128, 217], atol=2)
                    np.testing.assert_allclose(rgb[175, 210], [255, 189, 36], atol=2)
                    np.testing.assert_allclose(rgb[175, 420], [240, 71, 48], atol=2)
                elif world == 'ball-dark':
                    np.testing.assert_allclose(rgb[175, 210], [56]*3, atol=2)
                    np.testing.assert_allclose(rgb[325, 100], [36]*3, atol=2)
                else:
                    np.testing.assert_allclose(rgb[175, 210], [204]*3, atol=2)
                    np.testing.assert_allclose(rgb[325, 100], [43, 123, 77], atol=2)
                    self.assertTrue((rgb[238:255, 280].min(axis=1) > 250).any())
                    # モデル上で中央線と外周の位置・幅を確認する。MuJoCo の size は半幅。
                    lines = [(x, y, sx, sy) for (x, y, z), (sx, sy, _) in
                             zip(sim.model.geom_pos, sim.model.geom_size) if z == .0001]
                    self.assertCountEqual(lines, [(x, 0, .02, 1.52) for x in (-1.5, 0, 1.5)] +
                                          [(0, y, 1.52, .02) for y in (-1.5, 1.5)])
                # 衝突する形状の位置と寸法は従来の ball と一致する。
                for field in ('geom_pos', 'geom_size'):
                    def contacts(model):
                        return getattr(model, field)[(model.geom_contype | model.geom_conaffinity) != 0]
                    np.testing.assert_array_equal(contacts(sim.model), contacts(reference))
                sim.step(.02)
                np.testing.assert_allclose(sim.ball_position, ball.position(.02))
                sim.close()

    def test_ball_follows_the_physics_clock(self):
        ball = scene.Ball('circle', (1., 0.), span=.3, speed=.3)
        sim = self.physics(world='ball', ball=ball)
        self.assertEqual(sim.ball_position, ball.position(0.))
        for _ in range(50):
            sim.step(.02)
        np.testing.assert_allclose(sim.ball_position, ball.position(1.), atol=1e-9)
        np.testing.assert_allclose(sim.data.mocap_pos[0], ball.position(1.), atol=1e-9)
        np.testing.assert_allclose(sim.data.xpos[sim.model.body('ball').id], ball.position(1.), atol=1e-9)
        # The live camera thread renders from a copy.
        data = mj.MjData(sim.model)
        sim.snapshot(data, sim.stepped)
        np.testing.assert_allclose(data.xpos[sim.model.body('ball').id], ball.position(1.), atol=1e-9)
        # Not a contact: the robot drives through it.
        self.assertEqual(sim.model.geom('ball').contype[0], 0)


class Router:
    def __init__(self):
        prefix = subprocess.check_output(['ros2', 'pkg', 'prefix', 'rmw_zenoh_cpp'], text=True).strip()
        port = os.environ['S1_ROS_PORT']
        self.process = subprocess.Popen([prefix+'/lib/rmw_zenoh_cpp/rmw_zenohd'], stdout=subprocess.DEVNULL,
            env=dict(os.environ, ZENOH_CONFIG_OVERRIDE=f'listen/endpoints=["tcp/127.0.0.1:{port}"]'))

    def close(self):
        self.process.terminate()
        self.process.wait()


@skipIf(os.getenv('S1_SIM_CAMERA', '1280x720@30').split('@')[0] != '1280x720',
        'camera/image_yuy2 needs the robot camera size')
@skipIf('S1_ROS_PORT' not in os.environ, 'run by s1 ros2 test')
class Launched(TestCase):
    """world:=ball through the launch file: sim/ball and the robot's camera/image_yuy2."""
    AT = (.9, .25)

    def test_ball_topic_and_image(self):
        import rclpy
        from geometry_msgs.msg import PointStamped
        from fixedsized_msgs.msg import FixedImage360pYuy2
        router = Router()
        self.addCleanup(router.close)
        rclpy.init()
        self.addCleanup(rclpy.try_shutdown)
        ns = 'ball_'+uuid.uuid4().hex[:8]
        node = rclpy.create_node('ball_test', namespace=ns)
        self.addCleanup(node.destroy_node)
        env = dict(os.environ, S1_SIM_LENS='pinhole', S1_SIM_BALL='static',
                   S1_SIM_BALL_AT='%g,%g' % self.AT, S1_SIM_BALL_COLOR='magenta')
        env.pop('S1_SIM_WORLD', None)
        launch = subprocess.Popen(['ros2', 'launch', 's1_ros2', 's1.launch.py', 'router:=false',
                                   'namespace:='+ns, 'world:=ball'], start_new_session=True, env=env)

        def stop():
            launch.send_signal(signal.SIGINT)
            launch.wait(timeout=20)
        self.addCleanup(stop)
        balls, frames = deque(maxlen=50), deque(maxlen=3)
        node.create_subscription(PointStamped, 'sim/ball', lambda m: balls.append(m), 10)
        node.create_subscription(FixedImage360pYuy2, 'camera/image_yuy2', lambda m: frames.append(m), 1, raw=True)
        end = time.monotonic()+60
        while not (balls and len(frames) >= 2) and time.monotonic() < end and launch.poll() is None:
            rclpy.spin_once(node, timeout_sec=.05)
        self.assertTrue(balls, 'no sim/ball')
        self.assertTrue(frames, 'no camera/image_yuy2')
        point = balls[-1]
        self.assertEqual(point.header.frame_id, ns+'/odom')
        np.testing.assert_allclose((point.point.x, point.point.y, point.point.z), (*self.AT, scene.BALL_RADIUS))
        data = frames[-1]
        self.assertEqual(struct.unpack_from('<II', data, 80), (H, W))
        yuy2 = np.frombuffer(data, np.uint8, W*H*2, 132).reshape(H, W*2)
        (u, v), n = centroid(ball_mask(yuy2))
        (eu, ev), en = centroid(expected_mask((*self.AT, scene.BALL_RADIUS), optical_pose()))
        self.assertLess(math.hypot(u-eu, v-ev), 1.5, (u, v, eu, ev))
        self.assertLess(abs(math.sqrt(n)-math.sqrt(en)), .08*math.sqrt(en), (n, en))
