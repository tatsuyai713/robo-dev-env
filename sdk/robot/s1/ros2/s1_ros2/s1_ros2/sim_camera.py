"""Pinhole camera for the S1 simulator. Pose is in metres and radians (REP 103)."""

from array import array
from fractions import Fraction
import os
import re
import threading
import time

import av
from av.error import FFmpegError
import numpy as np
from builtin_interfaces.msg import Time
from foxglove_msgs.msg import CompressedVideo
from robomaster_msgs.msg import H264Packet
from sensor_msgs.msg import Image
from . import lens
from .media import FFMPEGPacket, publish_packet


def camera_mode():
    """(width, height, fps) from S1_SIM_CAMERA=WIDTHxHEIGHT[@FPS]. The default equals the robot."""
    text = os.getenv('S1_SIM_CAMERA') or '1280x720@30'
    match = re.fullmatch(r'(\d{2,4})x(\d{2,4})(?:@(\d{1,2}))?', text)
    width, height, fps = (int(v or 30) for v in match.groups()) if match else (0, 0, 0)
    # NV12 and yuv420p share one chroma sample between 2x2 pixels.
    if (not (16 <= width <= 1920 and 16 <= height <= 1080 and 1 <= fps <= 50)
            or width % 2 or height % 2):
        raise ValueError(f'S1_SIM_CAMERA={text!r}: expected even WIDTHxHEIGHT up to 1920x1080 and 1-50 fps')
    return width, height, fps


class SimCamera:
    """camera/image_color and camera/image_raw match the publishers of onboard/preview.hpp."""
    def __init__(self, node, frame_id):
        self.logger = node.get_logger()
        self.width, self.height, self.fps = camera_mode()
        self.lens, text = lens.load(self.width, self.height)
        self.logger.info(text)
        self.next = 0.
        self.frame_id = frame_id
        self.thread = None
        self.stopping = threading.Event()
        self.encoder = None
        self.seq = 0
        self.raw = node.create_publisher(Image, 'camera/image_raw', 1)
        self.compressed = ()
        if 'libx264' in av.codecs_available:
            self.video = node.create_publisher(CompressedVideo, 'camera/image_color', 10)
            self.transport = node.create_publisher(FFMPEGPacket, 'camera/image_color/ffmpeg', 10)
            self.h264 = node.create_publisher(H264Packet, 'camera/image_h264', 1)
            self.compressed = self.video, self.transport, self.h264
        else:
            self.logger.warning('SIM H.264 needs PyAV with libx264. Only camera/image_raw is available.')

    def _encode(self, frame, stamp):
        if self.encoder is None:
            codec = av.CodecContext.create('libx264', 'w')
            codec.width, codec.height = self.width, self.height
            codec.pix_fmt = 'nv12'
            codec.time_base = Fraction(1, self.fps)
            codec.framerate = Fraction(self.fps, 1)
            codec.thread_count = 1
            # Same as the robot's H1 encoder: 2.4 Mbit/s at 720p, one IDR per second.
            codec.gop_size = self.fps
            codec.bit_rate = round(2_400_000*self.width*self.height/(1280*720))
            # One Annex B access unit per packet, SPS/PPS before each IDR.
            codec.options = {'preset': 'ultrafast', 'tune': 'zerolatency', 'profile': 'baseline',
                             'x264-params': 'repeat-headers=1:annexb=1:scenecut=0:bframes=0'}
            self.encoder = codec
        frame.pts = self.seq
        for packet in self.encoder.encode(frame):
            data = array('B', bytes(packet))
            self.video.publish(CompressedVideo(timestamp=stamp, frame_id=self.frame_id,
                                               data=data, format='h264'))
            publish_packet(self.transport, packet, stamp, self.frame_id,
                           self.width, self.height, self.seq)
            msg = H264Packet(seq=self.seq, data=data)
            msg.header.stamp, msg.header.frame_id = stamp, self.frame_id
            self.h264.publish(msg)
            self.seq += 1

    def _publish_raw(self, frame, stamp):
        pixels = frame.to_ndarray()
        msg = Image(width=self.width, height=self.height, step=self.width, encoding='nv12',
                    data=array('B', pixels.tobytes()))
        msg.header.stamp, msg.header.frame_id = stamp, self.frame_id
        self.raw.publish(msg)

    def demand(self):
        """(H.264, NV12) subscribed? Without a subscriber nothing is rendered, as on the robot."""
        encode = any(pub.get_subscription_count() for pub in self.compressed)
        if not encode:
            self.encoder = None  # The next subscriber starts on an IDR.
        return encode, self.raw.get_subscription_count() > 0

    def step(self, render, stamp, elapsed):
        """Lockstep: call on every physics tick. elapsed is simulation time in seconds."""
        if not any(self.demand()) or elapsed < self.next - 1e-6:
            return
        # Keep the average rate although a tick rarely falls on a frame boundary.
        self.next = max(self.next, elapsed - 1/self.fps) + 1/self.fps
        self.update(render, stamp)

    def start(self, physics):
        """Live: one frame every 1/fps of wall time, on a thread that owns the renderer."""
        self.thread = threading.Thread(target=self._run, args=(physics,), name='camera', daemon=True)
        self.thread.start()

    def _run(self, physics):
        from .physics import mj
        data = mj.MjData(physics.model)
        period = 1/self.fps
        due = time.monotonic()
        try:
            while not self.stopping.wait(max(0., due-time.monotonic())):
                if any(self.demand()):
                    physics.snapshot(data, due)
                    # The exposure times are exact, like those of the robot's sensor.
                    wall = time.time_ns()-round((time.monotonic()-due)*1e9)
                    self.update(lambda *size: physics.render(*size, data=data),
                                Time(sec=wall//10**9, nanosec=wall%10**9))
                late = time.monotonic()-due
                due += period*max(1, int(late/period))  # Skip frames on a slow PC.
        finally:
            physics.close_renderer()

    def close(self):
        self.stopping.set()
        if self.thread:
            self.thread.join()

    def update(self, render, stamp):
        """Publish one frame to the present subscribers."""
        encode, raw = self.demand()
        if not (encode or raw):
            return
        if self.lens:
            pixels = self.lens.distort(render(*self.lens.render_size, self.lens.fovy))
        else:
            pixels = np.ascontiguousarray(render(self.width, self.height))
        frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
        if raw:
            # libx264 accepts the same NV12 buffer as the raw image publisher.
            frame = frame.reformat(format='nv12')
            self._publish_raw(frame, stamp)
        if encode and self.lens:
            # Only apps on the robot use the distorted image. It is never encoded.
            frame = av.VideoFrame.from_ndarray(self.lens.correct(pixels), format='rgb24')
        if encode:
            try:
                self._encode(frame, stamp)
            except FFmpegError as exc:
                self.encoder = None
                self.logger.warning(f'SIM H.264 encoder failed ({exc})', throttle_duration_sec=5.0)
