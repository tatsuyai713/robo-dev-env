"""The camera of another S1_SIM_CAMERA size, published from Python. No ROS discovery or MuJoCo."""
from unittest import TestCase
from unittest.mock import Mock, patch

import av
from builtin_interfaces.msg import Time
import numpy as np

from s1_ros2.sim_camera import SimCamera, camera_mode


def nal_types(data):
    """H.264 NAL unit types of one Annex B buffer."""
    starts = [i+3 for i in range(len(data)-3) if data[i:i+3] == b'\0\0\1']
    return [data[i] & 31 for i in starts]


class TestSimCamera(TestCase):
    def setUp(self):
        self.node = Mock()
        self.pubs = {}

        def publisher(cls, topic, depth):
            pub = self.pubs[topic] = Mock(message=cls)
            pub.get_subscription_count.return_value = 0
            return pub

        self.node.create_publisher.side_effect = publisher
        # Independent of the calibration saved on this PC.
        lens = patch.dict('os.environ', S1_SIM_LENS='pinhole')
        lens.start()
        self.addCleanup(lens.stop)
        self.camera = SimCamera(self.node, 'sim/camera_optical_link', robot=False)
        self.tick = 0

        def render(width, height, fovy=None):
            image = np.zeros((height, width, 3), np.uint8)
            image[:, :width//2] = (200, 30, 40)
            image[(self.tick*8) % height] = 255
            return image

        self.render = Mock(side_effect=render)

    def test_lens_renders_a_wider_view(self):
        self.camera.lens = Mock(render_size=(1690, 966), fovy=53.)
        self.camera.lens.distort.side_effect = lambda image: np.full((720, 1280, 3), 60, np.uint8)
        self.camera.lens.correct.side_effect = lambda image: image+120
        for topic in ('camera/image_raw', 'camera/image_color'):
            self.pubs[topic].get_subscription_count.return_value = 1
        self.update()
        self.render.assert_called_once_with(1690, 966, 53.)
        msg = self.pubs['camera/image_raw'].publish.call_args.args[0]
        self.assertEqual((msg.width, msg.height, msg.encoding), (1280, 720, 'nv12'))
        # image_raw keeps the distorted pixels. H.264 carries the corrected ones.
        raw = int(np.mean(msg.data[:1280*720]))
        packet = bytes(self.pubs['camera/image_color'].publish.call_args.args[0].data)
        video = av.CodecContext.create('h264', 'r').decode(av.Packet(packet))[0].to_ndarray(format='gray')
        self.assertAlmostEqual(raw, 16+60*219/255, delta=2)
        self.assertGreater(video.mean(), raw+80)

    def update(self, count=1):
        for _ in range(count):
            self.tick += 1
            self.camera.update(self.render, Time(sec=self.tick))

    def sent(self, topic):
        return [c.args[0] for c in self.pubs[topic].publish.call_args_list]

    def test_idle_does_not_render(self):
        self.update(3)
        self.render.assert_not_called()
        self.assertFalse(any(pub.publish.called for pub in self.pubs.values()))

    def test_compressed_video(self):
        self.pubs['camera/image_color'].get_subscription_count.return_value = 1
        self.update(65)
        messages = self.sent('camera/image_color')
        self.assertEqual(len(messages), 65)
        self.assertFalse(self.pubs['camera/image_raw'].publish.called)
        decoder = av.CodecContext.create('h264', 'r')
        for i, msg in enumerate(messages):
            self.assertEqual((msg.format, msg.frame_id, msg.timestamp.sec), ('h264', 'sim/camera_optical_link', i+1))
            data = bytes(msg.data)
            self.assertTrue(data.startswith(b'\0\0\0\1'))
            types = nal_types(data)
            self.assertEqual(sum(t in (1, 5) for t in types), 1)  # One frame, one slice.
            if i % 30 == 0:
                self.assertEqual([t for t in types if t != 6], [7, 8, 5])
            else:
                self.assertNotIn(5, types)
            frames = decoder.decode(av.Packet(data))  # No delay, hence no reordering.
            self.assertEqual([(f.width, f.height) for f in frames], [(1280, 720)])
            self.assertNotEqual(frames[0].pict_type, av.video.frame.PictureType.B)
        red, _, blue = frames[0].to_ndarray(format='rgb24')[100, 100]
        self.assertGreater(int(red), int(blue)+100)
        self.assertEqual([bytes(m.data) for m in self.sent('camera/image_h264')], [bytes(m.data) for m in messages])

    def test_new_subscriber_starts_on_idr(self):
        pub = self.pubs['camera/image_color']
        pub.get_subscription_count.return_value = 1
        self.update(3)
        pub.get_subscription_count.return_value = 0
        self.update()
        pub.get_subscription_count.return_value = 1
        self.update()
        self.assertIn(5, nal_types(bytes(self.sent('camera/image_color')[-1].data)))

    def test_raw_is_nv12(self):
        self.pubs['camera/image_raw'].get_subscription_count.return_value = 1
        self.update()
        msg, = self.sent('camera/image_raw')
        self.assertEqual((msg.encoding, msg.width, msg.height, msg.step), ('nv12', 1280, 720, 1280))
        self.assertEqual(len(msg.data), 1280*720*3//2)
        self.assertEqual(msg.header.frame_id, 'sim/camera_optical_link')
        self.assertFalse(self.pubs['camera/image_color'].publish.called)
        # Cb before Cr: the left half is red.
        cb, cr = msg.data[1280*720+1280*50+100:][:2]
        self.assertGreater(cr, 128)
        self.assertLess(cb, 128)

    def test_rate(self):
        self.pubs['camera/image_raw'].get_subscription_count.return_value = 1
        for tick in range(500):  # 10 s of 50 Hz physics.
            self.camera.step(self.render, Time(), tick*.02)
        self.assertAlmostEqual(len(self.sent('camera/image_raw')), 300, delta=1)

    def test_mode(self):
        for text, mode in (('', (1280, 720, 30)), ('640x360', (640, 360, 30)), ('640x360@10', (640, 360, 10))):
            with self.subTest(text=text), patch.dict('os.environ', S1_SIM_CAMERA=text):
                self.assertEqual(camera_mode(), mode)
        for text in ('641x360', '640x361', '0x0', '640', '4000x2000', '-640x360', '640x360@0', '640x360@60'):
            with self.subTest(text=text), patch.dict('os.environ', S1_SIM_CAMERA=text), \
                    self.assertRaises(ValueError):
                camera_mode()
