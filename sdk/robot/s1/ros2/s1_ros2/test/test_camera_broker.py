"""sim_camera.py as the camera HAL of the robot's s1_camera, without ROS discovery or MuJoCo.

The client side here does what onboard/preview.hpp (LiveSource and the preview loop) does on the
socket in S1_PREVIEW_FD. The real s1_camera on this protocol is covered by test_contract.Graph.
"""
import mmap
from pathlib import Path
import re
import select
import socket
import struct
import time
from unittest import TestCase
from unittest.mock import Mock, patch

import av
from builtin_interfaces.msg import Time
import numpy as np

from s1_ros2.sim_camera import SimCamera, frame_layout, gc320_yuy2

S1 = Path(__file__).resolve().parents[3]


class Client:
    """s1_camera's end: 'V', the hand-over, demand bytes and 'F'."""
    def __init__(self, sock):
        self.sock = sock
        self.sync = self.frame = None

    def view(self):
        self.sock.send(b'V')

    def close(self):
        if self.sync:
            self.sync.close()
            self.frame.close()

    def attach(self, timeout=1.):
        assert select.select([self.sock], [], [], timeout)[0], 'no hand-over'
        data, fds, _, _ = socket.recv_fds(self.sock, 256, 2)
        assert data == b'F' and len(fds) == 2, (data, fds)
        self.close()
        self.sync = socket.socket(fileno=fds[0])
        self.frame = mmap.mmap(fds[1], frame_layout()['size'], prot=mmap.PROT_READ)
        return self

    def ask(self, demand):
        self.sync.send(bytes((demand,)))

    def ready(self, timeout=1.):
        return select.select([self.sync], [], [], timeout)[0] and self.sync.recv(1) == b'F'


class TestLayout(TestCase):
    def test_from_the_header(self):
        L = frame_layout()
        source = (S1/'camera_frame.hpp').read_text()
        for name in ('width', 'height', 'fps', 'capacity', 'gray_size'):
            expression = re.search(rf'\b{name}\s*=\s*([\d*]+)', source).group(1)
            self.assertEqual(L[name], eval(expression), name)
        self.assertEqual(L['nv12'], L['width']*L['height']*3//2)
        self.assertEqual(L['yuy2_size'], 2*L['gray_size'])
        self.assertEqual((L['Video'], L['Raw'], L['Gray'], L['Color']), (1, 2, 4, 8))
        self.assertLess(L['packet']+L['capacity'], L['pixels']+1)
        self.assertEqual(L['size'] % 64, 0)


class TestScale(TestCase):
    def test_gc320_yuy2(self):
        nv12 = np.zeros((1080, 1280), np.uint8)
        nv12[:720] = np.arange(1280, dtype=np.uint16)//5     # luma ramp
        nv12[720:, 0::2], nv12[720:, 1::2] = 100, 200            # Cb, Cr
        out = gc320_yuy2(nv12, 1280, 720)
        self.assertEqual(out.shape, (360, 1280))
        self.assertEqual(out[0, :8].tolist(), [0, 100, 0, 200, 1, 100, 1, 200])
        # Each output luma is the rounded mean of a 2x2 block: two rows of the same ramp.
        self.assertEqual(out[5, 0::2].tolist(), [(2*((2*i)//5+(2*i+1)//5)+2) >> 2 for i in range(640)])


class TestBroker(TestCase):
    def setUp(self):
        self.node = Mock()
        self.pubs = {}

        def publisher(cls, topic, depth):
            pub = self.pubs[topic] = Mock(message=cls)
            pub.get_subscription_count.return_value = 0
            return pub
        self.node.create_publisher.side_effect = publisher
        lens = patch.dict('os.environ', S1_SIM_LENS='pinhole', S1_SIM_CAMERA='')
        lens.start()
        self.addCleanup(lens.stop)
        self.camera = SimCamera(self.node, 'sim/camera_optical_link')
        self.addCleanup(self.camera.close_broker)
        self.client = Client(self.camera.broker.child)
        self.addCleanup(self.client.close)
        self.render = Mock(side_effect=self.image)
        self.L = frame_layout()

    @staticmethod
    def image(width, height, fovy=None):
        image = np.zeros((height, width, 3), np.uint8)
        image[:, :width//2] = (200, 30, 40)   # red left half
        image[:height//2, width//2:] = 255    # white top right
        return image

    def step(self, elapsed, stamp=Time(sec=7, nanosec=5)):
        self.camera.step(self.render, stamp, elapsed)

    def test_robot_publishers_belong_to_s1_camera(self):
        self.assertEqual(set(self.pubs), {'camera/image_color/ffmpeg', 'camera/image_h264'})

    def test_idle_does_not_render(self):
        for tick in range(10):
            self.step(tick*.02)
        self.render.assert_not_called()

    def test_frame(self):
        L = self.L
        self.client.view()
        self.step(0.)                 # Takes the 'V' and hands over the frame memory.
        self.client.attach()
        self.client.ask(L['Video'] | L['Raw'] | L['Gray'] | L['Color'])
        self.step(.04)
        self.assertTrue(self.client.ready())
        frame = self.client.frame
        stamp, size = struct.unpack_from('<QI', frame, 0)
        self.assertEqual(stamp, 7*10**9+5)
        self.assertEqual(tuple(frame[L[k]] for k in ('raw', 'gray', 'color')), (1, 1, 1))
        packet = frame[L['packet']:L['packet']+size]
        self.assertTrue(packet.startswith(b'\0\0\0\1'))
        decoded, = av.CodecContext.create('h264', 'r').decode(av.Packet(packet))
        self.assertEqual((decoded.width, decoded.height), (1280, 720))
        nv12 = np.frombuffer(frame, np.uint8, L['nv12'], L['pixels']).reshape(1080, 1280)
        yuy2 = np.frombuffer(frame, np.uint8, L['yuy2_size'], L['yuy2']).reshape(360, 1280)
        gray = np.frombuffer(frame, np.uint8, L['gray_size'], L['scaled']).reshape(360, 640)
        self.assertTrue((yuy2 == gc320_yuy2(nv12, 1280, 720)).all())
        self.assertTrue((gray == yuy2[:, 0::2]).all())
        # Red on the left (Cr high, Cb low), white top right, black bottom right. Video range.
        self.assertGreater(yuy2[200, 100*2+3], 180)
        self.assertLess(yuy2[200, 100*2+1], 128)
        self.assertGreater(gray[50, 500], 230)
        self.assertLess(gray[300, 500], 20)
        self.assertEqual(self.render.call_count, 1)

    def test_only_the_demand(self):
        L = self.L
        self.client.view()
        self.step(0.)
        self.client.attach()
        self.client.ask(L['Gray'])
        self.step(.04)
        self.assertTrue(self.client.ready())
        frame = self.client.frame
        self.assertEqual(struct.unpack_from('<I', frame, L['packet_size'])[0], 0)
        self.assertEqual(tuple(frame[L[k]] for k in ('raw', 'gray', 'color')), (0, 1, 0))
        self.assertFalse(any(frame[L['pixels']:L['pixels']+L['nv12']]))
        self.assertTrue(any(frame[L['scaled']:L['scaled']+L['gray_size']]))
        self.assertFalse(self.pubs['camera/image_h264'].publish.called)

    def test_rate_and_end(self):
        L = self.L
        self.client.view()
        self.step(0.)
        self.client.attach()
        frames = 0
        for tick in range(1, 101):   # 2 s of 50 Hz physics at 30 frames a second
            if frames == 0 or self.client.ready(0):
                self.client.ask(L['Gray'])
            if tick % 20 == 0:
                self.client.view()
            self.step(tick*.02)
            frames = self.camera.broker.frames
        self.assertAlmostEqual(frames, 60, delta=2)
        self.client.sync.close()   # s1_camera lost its subscribers.
        self.step(2.1)
        self.assertIsNone(self.camera.broker.sync)
        calls = self.render.call_count
        for tick in range(10):
            self.step(3+tick*.02)
        self.assertEqual(self.render.call_count, calls)
        self.client.view()           # A new session.
        self.step(4.)
        self.client.attach()
        self.assertEqual(self.camera.broker.sessions, 2)

    def test_session_expires_without_view(self):
        self.client.view()
        self.camera.broker.poll(time.monotonic())
        self.client.attach()
        self.camera.broker.poll(time.monotonic()+2.5)
        self.assertIsNone(self.camera.broker.sync)
        self.assertEqual(self.client.sync.recv(1), b'')   # s1_camera sees the end and drops the source.

    def test_invalid_demand_ends(self):
        self.client.view()
        self.camera.broker.poll(time.monotonic())
        self.client.attach()
        self.client.ask(0x10)
        self.camera.broker.poll(time.monotonic())
        self.assertIsNone(self.camera.broker.sync)
