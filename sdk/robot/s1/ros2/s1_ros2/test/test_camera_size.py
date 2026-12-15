"""Verify H.264 stream dimensions propagate through ROS 2 without an S1."""
from fractions import Fraction
from unittest import TestCase
from unittest.mock import Mock

import av
from builtin_interfaces.msg import Time

from s1_ros2.media import Media


def annex_b(width, height):
    encoder = av.CodecContext.create('libx264', 'w')
    encoder.width, encoder.height = width, height
    encoder.pix_fmt = 'yuv420p'
    encoder.time_base = Fraction(1, 15)
    encoder.options = {'preset':'ultrafast', 'tune':'zerolatency'}
    frame = av.VideoFrame(width, height, 'yuv420p')
    for plane, fill in zip(frame.planes, (16,128,128)):
        plane.update(bytes([fill])*plane.buffer_size)
    stream = bytearray()
    for i in range(3):
        frame.pts = i
        for packet in encoder.encode(frame):
            stream.extend(bytes(packet))
    for packet in encoder.encode(None):
        stream.extend(bytes(packet))
    return bytes(stream)


class CameraDimensions(TestCase):
    def test_camera_and_scaled(self):
        node = Mock()
        node.tf_frame.side_effect = lambda s: s
        node.create_publisher.side_effect = lambda *args: Mock()
        media = Media(node)
        for w,h in ((1280,720),(640,360)):
            stream = annex_b(w,h)
            media.transport.publish.reset_mock()
            for index in range(0,len(stream),193):
                media.handle('camera/h264',stream[index:index+193],Time(sec=1))
            media.handle('camera/h264',b'',Time(sec=2))
            sent = [c.args[0] for c in media.transport.publish.call_args_list]
            self.assertEqual([(m.width,m.height) for m in sent],[(w,h)]*3)
            self.assertEqual(b''.join(bytes(m.data) for m in sent),stream)
