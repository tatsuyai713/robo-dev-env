"""Pinhole camera for the S1 simulator. Pose is in metres and radians (REP 103).

At the robot's resolution (the default), the camera topics come from the robot's own s1_camera
(onboard/preview.hpp, compiled into s1_onboard): camera/image_raw, camera/image_color,
camera/gal_gray, camera/gal_yuy2 and camera/image_yuy2, with the robot's types, QoS, frame and
demand rules. This module then plays the robot's camera HAL broker (wifi/capture.hpp broker and
live_frames) on the other end of S1_PREVIEW_FD: it renders a frame only for a demand of s1_camera,
writes it into the shared s1::camera::Frame and hands it over with 'F'.

With another S1_SIM_CAMERA size the robot's code cannot take the frame. Then this module publishes
camera/image_raw and camera/image_color itself, as before, and the GPU-scaled topics are absent.
camera/image_color/ffmpeg and camera/image_h264 are SIM-only and always published from here.
"""

from array import array
from fractions import Fraction
import functools
import json
import mmap
import os
import re
import select
import socket
import struct
import subprocess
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


@functools.lru_cache(maxsize=None)
def frame_layout():
    """Offsets and sizes of s1::camera::Frame (camera_frame.hpp), printed by the C++ compiler's s1_camera_layout."""
    from ament_index_python.packages import get_package_prefix
    tool = os.path.join(get_package_prefix('s1_ros2'), 'lib/s1_ros2/s1_camera_layout')
    return json.loads(subprocess.check_output([tool], text=True))


def robot_camera():
    """Can the robot's s1_camera publish this camera mode? Only at the robot's size."""
    layout = frame_layout()
    return camera_mode()[:2] == (layout['width'], layout['height'])


def gc320_yuy2(nv12, width, height):
    """640x360 YUY2 of a 1280x720 NV12 frame, as the robot's GC320 2D engine scales it (gal/scale.hpp).

    The Vivante FilterBlit kernel is not documented. This takes the mean of each 2x2 luma block and of
    each two horizontal chroma samples, and keeps the video range of the source (no RGB round trip).
    """
    y = nv12[:height].reshape(height//2, 2, width//2, 2).astype(np.uint16)
    y = ((y.sum(axis=(1, 3))+2) >> 2).astype(np.uint8)
    uv = nv12[height:].reshape(height//2, width//4, 2, 2).astype(np.uint16)
    uv = ((uv.sum(axis=2)+1) >> 1).astype(np.uint8)  # rows, pairs, (U, V)
    out = np.empty((height//2, width//4, 4), np.uint8)
    out[..., 0], out[..., 2] = y[:, 0::2], y[:, 1::2]
    out[..., 1], out[..., 3] = uv[..., 0], uv[..., 1]
    return out.reshape(height//2, width)


class Broker:
    """The robot's camera HAL broker for one s1_camera, over the socket in its S1_PREVIEW_FD.

    s1_camera sends 'V' every 500 ms while it has subscribers. The first 'V' starts a session: a
    SOCK_SEQPACKET pair and the frame memory (ashmem on the robot, a memfd here) go to s1_camera
    with SCM_RIGHTS. s1_camera answers each 'F' with its next demand byte. Without a 'V' for 2 s,
    or when s1_camera closes its end, the session ends, as in capture.hpp.
    """
    def __init__(self, layout, logger):
        self.layout, self.logger = layout, logger
        self.control, self.child = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.control.setblocking(False)
        self.sync = self.memory = None
        self.demand = 0      # The pending demand of s1_camera: 0 until it has returned the frame.
        self.viewed = 0.
        self.sessions = self.frames = 0

    def close_child(self):
        """After s1_camera has started with the other end."""
        if self.child:
            self.child.close()
            self.child = None

    def poll(self, now):
        """Take the requests of s1_camera. now: time.monotonic()."""
        while True:
            try:
                data = self.control.recv(256)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                return
            if data != b'V':
                continue
            self.viewed = now
            if self.sync is None:
                self._start()
        if self.sync is None:
            return
        if now-self.viewed > 2:
            return self.end()
        if not self.demand:
            self._receive()

    def wait(self, timeout):
        """Wait up to timeout s for s1_camera to return the frame. True with a demand."""
        if self.sync is not None and not self.demand:
            if select.select([self.sync], [], [], timeout)[0]:
                self._receive()
        return bool(self.demand)

    def _receive(self):
        try:
            data = self.sync.recv(1)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b''
        mask = self.layout['Video'] | self.layout['Raw'] | self.layout['Gray'] | self.layout['Color']
        if not data or not data[0] or data[0] & ~mask:
            return self.end()  # live_frames returns: s1_camera closed its source.
        self.demand = data[0]

    def _start(self):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        fd = os.memfd_create('s1-camera-frame', os.MFD_CLOEXEC)
        try:
            os.ftruncate(fd, self.layout['size'])
            memory = mmap.mmap(fd, self.layout['size'])
            socket.send_fds(self.control, [b'F'], [theirs.fileno(), fd], socket.MSG_DONTWAIT)
        except OSError as exc:
            self.logger.warning(f'camera hand-over failed ({exc})', throttle_duration_sec=5.)
            ours.close()
            return
        finally:
            os.close(fd)
            theirs.close()
        ours.setblocking(False)
        self.sync, self.memory, self.demand = ours, memory, 0
        self.sessions += 1

    def end(self):
        if self.sync is not None:
            self.sync.close()
            self.memory.close()
        self.sync = self.memory = None
        self.demand = 0

    def deliver(self, stamp_ns, nv12=None, yuy2=None, packet=b''):
        """Fill the frame for the pending demand and hand it over. Only demanded parts are written."""
        L, demand = self.layout, self.demand
        if self.sync is None or not demand:
            return False
        memory = self.memory
        raw, gray, color = (bool(demand & L[key]) for key in ('Raw', 'Gray', 'Color'))
        if not demand & L['Video'] or len(packet) > L['capacity']:
            packet = b''
        struct.pack_into('<Q', memory, L['stamp'], stamp_ns)
        struct.pack_into('<I', memory, L['packet_size'], len(packet))
        for key, value in (('raw', raw), ('gray', gray), ('color', color)):
            memory[L[key]] = value
        if packet:
            memory[L['packet']:L['packet']+len(packet)] = packet
        if raw:
            memory[L['pixels']:L['pixels']+L['nv12']] = nv12.tobytes()
        if color:
            memory[L['yuy2']:L['yuy2']+L['yuy2_size']] = yuy2.tobytes()
        if gray:
            memory[L['scaled']:L['scaled']+L['gray_size']] = yuy2[:, 0::2].tobytes()
        self.demand = 0
        try:
            self.sync.send(b'F')
        except OSError:
            self.end()
            return False
        self.frames += 1
        return True

    def close(self):
        self.end()
        self.close_child()
        self.control.close()


class SimCamera:
    """The robot's camera for the simulation. robot: let s1_camera publish (see the module text).

    robot=None decides by the camera mode: the robot's s1_camera at the robot's resolution.
    """
    def __init__(self, node, frame_id, robot=None):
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
        if robot is None:
            robot = robot_camera()
        self.broker = Broker(frame_layout(), self.logger) if robot else None
        # s1_camera publishes camera/image_raw and camera/image_color itself.
        self.raw = self.video = None
        if not robot:
            self.raw = node.create_publisher(Image, 'camera/image_raw', 1)
        self.compressed = ()
        if 'libx264' in av.codecs_available:
            if not robot:
                self.video = node.create_publisher(CompressedVideo, 'camera/image_color', 10)
            self.transport = node.create_publisher(FFMPEGPacket, 'camera/image_color/ffmpeg', 10)
            self.h264 = node.create_publisher(H264Packet, 'camera/image_h264', 1)
            self.compressed = tuple(pub for pub in (self.video, self.transport, self.h264) if pub)
        else:
            self.logger.warning('SIM H.264 needs PyAV with libx264. Only uncompressed camera topics are available.')

    def _encode(self, frame, stamp):
        """Encode one frame. Publish the SIM-only packets and return the Annex B bytes for s1_camera."""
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
        result = b''
        for packet in self.encoder.encode(frame):
            data = bytes(packet)
            result += data
            data = array('B', data)
            if self.video:
                self.video.publish(CompressedVideo(timestamp=stamp, frame_id=self.frame_id,
                                                   data=data, format='h264'))
            publish_packet(self.transport, packet, stamp, self.frame_id,
                           self.width, self.height, self.seq)
            msg = H264Packet(seq=self.seq, data=data)
            msg.header.stamp, msg.header.frame_id = stamp, self.frame_id
            self.h264.publish(msg)
            self.seq += 1
        return result

    def _publish_raw(self, frame, stamp):
        pixels = frame.to_ndarray()
        msg = Image(width=self.width, height=self.height, step=self.width, encoding='nv12',
                    data=array('B', pixels.tobytes()))
        msg.header.stamp, msg.header.frame_id = stamp, self.frame_id
        self.raw.publish(msg)

    def demand(self):
        """(H.264, NV12, demand of s1_camera). Without a subscriber nothing is rendered, as on the robot."""
        robot = self.broker.demand if self.broker else 0
        encode = any(pub.get_subscription_count() for pub in self.compressed)
        if self.broker:
            encode = encode or bool(robot & self.broker.layout['Video'])
        if not encode:
            self.encoder = None  # The next subscriber starts on an IDR.
        raw = bool(self.raw) and self.raw.get_subscription_count() > 0
        return encode, raw, robot

    def wanted(self):
        """Is any frame wanted: a subscriber here, or a session of s1_camera?"""
        return (any(pub.get_subscription_count() for pub in self.compressed)
                or (self.raw is not None and self.raw.get_subscription_count() > 0)
                or (self.broker is not None and self.broker.sync is not None))

    def step(self, render, stamp, elapsed):
        """Lockstep: call on every physics tick. elapsed is simulation time in seconds."""
        if self.broker:
            self.broker.poll(time.monotonic())
        if not self.wanted() or elapsed < self.next - 1e-6:
            return
        # Keep the average rate although a tick rarely falls on a frame boundary.
        self.next = max(self.next, elapsed - 1/self.fps) + 1/self.fps
        if self.broker:
            self.broker.wait(.2)  # s1_camera returns the previous frame after publishing it.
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
                if self.broker:
                    self.broker.poll(time.monotonic())
                    self.broker.wait(period/2)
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
        """Stop rendering. The broker stays open until s1_camera has stopped (close_broker)."""
        self.stopping.set()
        if self.thread:
            self.thread.join()

    def close_broker(self):
        if self.broker:
            self.broker.close()

    def update(self, render, stamp):
        """Publish one frame to the present subscribers."""
        encode, raw, robot = self.demand()
        if not (encode or raw or robot):
            return
        if self.lens:
            pixels = self.lens.distort(render(*self.lens.render_size, self.lens.fovy))
        else:
            pixels = np.ascontiguousarray(render(self.width, self.height))
        frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
        nv12 = yuy2 = None
        if robot:
            L = self.broker.layout
            pixels_wanted = robot & (L['Raw'] | L['Gray'] | L['Color'])
        if raw or (robot and pixels_wanted):
            # libx264 accepts the same NV12 buffer as the raw image publisher.
            frame = frame.reformat(format='nv12')
            if raw:
                self._publish_raw(frame, stamp)
            if robot:
                nv12 = frame.to_ndarray()
                if robot & (L['Gray'] | L['Color']):
                    yuy2 = gc320_yuy2(nv12, self.width, self.height)
        if encode and self.lens:
            # Only apps on the robot use the distorted image. It is never encoded.
            frame = av.VideoFrame.from_ndarray(self.lens.correct(pixels), format='rgb24')
        packet = b''
        if encode:
            try:
                packet = self._encode(frame, stamp)
            except FFmpegError as exc:
                self.encoder = None
                self.logger.warning(f'SIM H.264 encoder failed ({exc})', throttle_duration_sec=5.0)
        if robot:
            self.broker.deliver(stamp.sec*10**9+stamp.nanosec, nv12, yuy2, packet)
