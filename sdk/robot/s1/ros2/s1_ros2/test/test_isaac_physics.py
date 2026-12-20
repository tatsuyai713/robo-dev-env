from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np


class TestIsaacPhysics(unittest.TestCase):
    def setUp(self):
        self.connect('ball')

    def connect(self, world):
        with patch.dict(sys.modules, mujoco=None):
            from s1_ros2.isaac_physics import IsaacPhysics
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        endpoint = directory.name + '/physics.sock'
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(endpoint)
            server.listen()
            server.settimeout(2)
            with ThreadPoolExecutor(1) as pool:
                connecting = pool.submit(IsaacPhysics, endpoint, world=world)
                self.peer, _ = server.accept()
                self.peer.sendall(b'{"ready":true}\n')
                self.sim = connecting.result()
            self.addCleanup(self.sim.close)
        self.addCleanup(self.peer.close)
        self.peer.settimeout(1)
        self.requests = self.peer.makefile('rb')
        self.addCleanup(self.requests.close)
        self.scene = json.loads(self.requests.readline())
        self.assertEqual(self.scene['op'], 'configure_scene')

    def test_state_contact_and_rgb(self):
        state = dict(pose=[1, 2, 0], velocity=[.1, 0, 0], angles=[0]*4,
                     rates=[1]*4, gimbal=[2, 3], gimbal_speed=[0, 0], walls=['east'])
        reply = (json.dumps(state)+'\n').encode()
        self.peer.sendall(reply + bytes(range(6)) + reply)
        self.sim.apply('drive', vx=.1, vy=0., wz=0.)
        self.sim.apply('gimbal', yaw=10., pitch=0.)
        packet = self.sim.step(.02)
        command = json.loads(self.requests.readline())
        self.assertTrue(any(command['rates']))
        self.assertEqual(command['positions'], [list(self.sim.ball_position)])
        self.assertEqual(command['gimbal'], [10, 0])
        self.assertEqual(packet['position_raw'], [1, -2, 0])
        self.assertEqual(packet['status_raw'], 64)
        self.assertEqual(self.sim.contact['walls'], ['east'])
        self.assertEqual(self.sim.render(2, 1).tolist(), [[[0, 1, 2], [3, 4, 5]]])
        self.assertEqual(json.loads(self.requests.readline())['op'], 'render')
        self.sim.step(.02)
        self.assertFalse(any(json.loads(self.requests.readline())['rates']))
        self.assertIsNone(self.sim.contact)

    def test_ball_worlds(self):
        # 色と位置は共通で、背景の名前だけが異なる。
        ball = self.sim.ball
        objects = [dict(type='sphere', id=ball.id, radius=ball.radius,
                        position=list(ball.position(0.)), color=list(ball.color))]
        for world in ('ball-panels', 'ball-dark', 'ball-court', 'arena'):
            with self.subTest(world=world):
                self.connect(world)
                self.peer.sendall(np.zeros(3, np.uint8).tobytes())
                self.sim.render(1, 1)
                request = json.loads(self.requests.readline())
                self.assertEqual(set(request), {'op', 'width', 'height', 'fovy'})
                self.assertEqual(self.scene['world'], world)
                self.assertEqual(self.scene['objects'], [] if world == 'arena' else objects)

    def test_custom_objects(self):
        # 明示した物体配列で従来の球を置き換え、追跡対象の選択と描画を分ける。
        objects = [
            dict(id='a', type='sphere', radius=.05, position=[.8, .1, .05], color=[255, 0, 0]),
            dict(id='b', type='box', size=[.1, .2, .2], position=[.6, .1, .1], color=[0, 0, 255]),
            dict(id='c', type='sphere', radius=.08, position=[.9, .2, .08], color=[0, 255, 0]),
        ]
        with patch.dict(os.environ, S1_SIM_OBJECTS=json.dumps([*objects[:2], dict(objects[2], target=True)])):
            self.connect('arena')
        self.assertEqual(self.sim.ball.id, 'c')
        self.peer.sendall(bytes(3))
        self.sim.render(1, 1)
        self.assertEqual(self.scene['objects'], objects)

    def test_disconnect(self):
        self.peer.shutdown(socket.SHUT_WR)
        with self.assertRaises(ConnectionError):
            self.sim.step(.02)

    def test_truncated_camera(self):
        self.peer.sendall(b'12')
        self.peer.shutdown(socket.SHUT_WR)
        with self.assertRaises(ConnectionError):
            self.sim.render(1, 1)
