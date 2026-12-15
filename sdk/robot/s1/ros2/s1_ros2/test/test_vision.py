"""ROS 2 bright-region messages and the shared video reception clock."""
import json
from unittest import TestCase
from unittest.mock import Mock

from builtin_interfaces.msg import Time
from s1_ros2.bridge import Driver
from s1_ros2.media import Media


class BrightRegion(TestCase):
    def setUp(self):
        self.node = Mock()
        self.node.get_clock().now().to_msg.side_effect = lambda: Time(sec=1)
        self.node.tf_frame.side_effect = lambda s: 'test/'+s
        self.node.create_publisher.side_effect = lambda *args: Mock()
        self.node.media = Media(self.node)
        self.info = dict(frame_index=0, x=0.25, y=0.5, confidence=0.75, inference_us=152)

    def test_stamp_and_types(self):
        stamp = (1_800_000_000_123_456_789).to_bytes(8,'little')
        media = self.node.media
        Driver.consume(self.node, 'vision/bright_region', json.dumps(self.info).encode(), 1., stamp)
        Driver.consume(self.node, 'camera/h264', bytes.fromhex('00000165'), 2., stamp)
        point = media.bright_region.publish.call_args.args[0]
        video = media.video.publish.call_args.args[0]
        self.assertEqual(video.header,point.header)
        self.assertEqual(point.header.stamp,Time(sec=1800000000,nanosec=123456789))
        self.assertEqual(point.header.frame_id,'test/camera_optical_link')
        self.assertEqual((point.point.x,point.point.y,point.point.z),(.25,.5,0.))
        for name in ('frame_index','confidence','inference_us'):
            self.assertEqual(getattr(media,name).publish.call_args.args[0].data,self.info[name])

    def test_invalid_values(self):
        for values in ({'x': -1}, {'y':True}, {'confidence':float('nan')},
                       {'frame_index':-1}, {'inference_us':2**32}, {'inference_us':1.1}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                Driver.consume(self.node, 'vision/bright_region', json.dumps(self.info | values).encode(), 1.)
            self.node.media.bright_region.publish.assert_not_called()


class CameraCalibration(TestCase):
    def test_camera_info(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            node = Mock()
            node.tf_frame.side_effect = lambda name: 'robot/'+name
            node.create_publisher.side_effect = lambda *args: Mock()
            media = Media(node)
            folder = Path(tmp)/'TEST12345678/camera'
            media.camera_dir = str(folder)
            (folder/'640x360').mkdir(parents=True)
            data = dict(serial='TEST12345678', width=640, height=360, distortion_model='plumb_bob',
                        k=[440,0,320,0,440,180,0,0,1], d=[-.2,.01,0.,0.,0.])
            (folder/'640x360/camera.json').write_text(json.dumps(data))
            stamp = Time(sec=42)
            media.publish_intrinsics(1280, 720, stamp)
            media.camera_info.publish.assert_not_called()
            media.publish_intrinsics(640, 360, stamp)
            msg = media.camera_info.publish.call_args.args[0]
            self.assertEqual(msg.header.frame_id, 'robot/camera_optical_link')
            self.assertEqual(msg.header.stamp, stamp)
            self.assertEqual(msg.p[5], 440.)
            self.assertEqual(list(msg.k), data['k'])

            self.assertEqual(list(msg.d), data['d'])
            from unittest.mock import patch
            with patch.dict('os.environ', S1_CAMERA_RECTIFIED='1'):
                media = Media(node)
                media.camera_dir = str(folder)
                media.publish_intrinsics(640, 360, stamp)
                corrected = media.camera_info.publish.call_args.args[0]
                self.assertEqual(list(corrected.d), [0.]*5)
                self.assertEqual(list(corrected.k), data['k'])
