"""Pinhole camera for the S1 simulator. Pose is in metres and radians (REP 103)."""

from array import array
from fractions import Fraction

from robomaster_msgs.msg import H264Packet
from .media import FFMPEGPacket, publish_packet

try:
    import numpy as np
except ImportError:
    np = None

try:
    import av
    from av.error import FFmpegError
except (ImportError, OSError):
    av = None


class SimCamera:
    width, height, fps = 640, 360, 10

    def __init__(self, node):
        self.logger = node.get_logger()
        self.frame_id = getattr(node, 'tf_frame', str)('camera_optical_link')
        self.transport = self.video = self.encoder = None
        self.seq = 0
        if np is None:
            self.logger.warning('SIM camera needs NumPy. Robot simulation continues without video.')
            return
        self.transport = node.create_publisher(FFMPEGPacket, 'camera/image_color/ffmpeg', 10)
        if av is not None and 'libx264' in av.codecs_available:
            self.video = node.create_publisher(H264Packet, 'camera/image_h264', 1)
        else:
            self.logger.info('SIM H.264 needs PyAV with libx264. Camera disabled.')

    def _encode(self, pixels, stamp):
        if self.encoder is None:
            codec = av.CodecContext.create('libx264', 'w')
            codec.width, codec.height = self.width, self.height
            codec.pix_fmt = 'yuv420p'
            codec.time_base = Fraction(1, self.fps)
            codec.framerate = Fraction(self.fps, 1)
            codec.thread_count = 1
            codec.gop_size = self.fps
            codec.options = {'preset': 'ultrafast', 'tune': 'zerolatency',
                             'x264-params': 'repeat-headers=1:annexb=1:scenecut=0'}
            self.encoder = codec
        frame = av.VideoFrame.from_ndarray(pixels, format='bgr24')
        frame.pts = self.seq
        for packet in self.encoder.encode(frame):
            publish_packet(self.transport, packet, stamp, self.frame_id,
                           self.width, self.height, self.seq)
            msg = H264Packet()
            msg.header.stamp = stamp
            msg.header.frame_id = self.frame_id
            msg.seq = self.seq
            msg.data = array('B', bytes(packet))
            self.video.publish(msg)
            self.seq += 1

    def update(self, render, stamp):
        if self.video is None or not (self.transport.get_subscription_count()
                                      or self.video.get_subscription_count()):
            self.encoder = None
            return
        try:
            self._encode(render()[:, :, ::-1].copy(), stamp)
        except FFmpegError as exc:
            self.encoder = None
            self.logger.warning(f'SIM H.264 encoder failed ({exc})', throttle_duration_sec=5.0)
