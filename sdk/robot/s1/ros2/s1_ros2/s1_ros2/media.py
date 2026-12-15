"""Zenoh camera and microphone payloads to robomaster_ros-compatible topics."""

from array import array
import json
import struct
import os
from pathlib import Path
import math
from sensor_msgs.msg import CameraInfo

from builtin_interfaces.msg import Time
from geometry_msgs.msg import PointStamped
from std_msgs.msg import Float32, UInt32
from robomaster_msgs.msg import AudioData, H264Packet
from ffmpeg_image_transport_msgs.msg import FFMPEGPacket

import av
from av.error import FFmpegError


def publish_packet(pub, packet, stamp, frame_id, width, height, seq):
    msg = FFMPEGPacket()
    msg.header.stamp = stamp
    msg.header.frame_id = frame_id
    msg.encoding = 'h264;yuv420p;bgr8;bgr8'
    msg.width, msg.height = width, height
    msg.pts = seq
    msg.flags = int(packet.is_keyframe)
    msg.data = array('B', bytes(packet))
    pub.publish(msg)


class Media:
    """Call handle in receive order, and flush before destroying the node."""

    def __init__(self, node):
        self.logger = node.get_logger()
        frame = getattr(node, 'tf_frame', None)
        self.frame_id = frame('camera_optical_link') if frame else 'camera_optical_link'
        self.camera_dir = os.getenv('S1_CAMERA_DIR')
        self.camera_info = node.create_publisher(CameraInfo, 'camera/camera_info', 2)
        self.profile_size = self.profile = None
        self.video = node.create_publisher(H264Packet, 'camera/image_h264', 1)
        self.audio = node.create_publisher(AudioData, 'camera/audio_raw', 10)
        self.transport = node.create_publisher(FFMPEGPacket, 'camera/image_color/ffmpeg', 10)
        self.bright_region = node.create_publisher(PointStamped, 'vision/bright_region', 10)
        self.confidence = node.create_publisher(Float32, 'vision/confidence', 10)
        self.inference_us = node.create_publisher(UInt32, 'vision/inference_us', 10)
        self.frame_index = node.create_publisher(UInt32, 'vision/frame_index', 10)
        self.seq = self.pts = 0
        self.parser = None
        self.previous_stamp = None
        self.synced = False

    def handle(self, key: str, data: bytes, stamp: Time) -> bool:
        """Return True for a published binary sample, False for other topics."""
        if key == 'camera/h264' and not data:
            self.flush()
            return True
        if not data:
            return False
        if key == 'vision/bright_region':
            info = json.loads(data)
            if (not isinstance(info, dict)
                    or not all(type(info.get(k)) in (int,float) and 0 <= info[k] <= 1
                               for k in ('x','y','confidence'))
                    or not all(type(info.get(k)) is int and 0 <= info[k] <= 0xffffffff
                               for k in ('frame_index','inference_us'))):
                raise ValueError('invalid bright-region metadata')
            point = PointStamped()
            point.header.stamp, point.header.frame_id = stamp, self.frame_id
            point.point.x, point.point.y = float(info['x']), float(info['y'])
            point.point.z = 0.0
            self.bright_region.publish(point)
            self.confidence.publish(Float32(data=float(info['confidence'])))
            self.inference_us.publish(UInt32(data=info['inference_us']))
            self.frame_index.publish(UInt32(data=info['frame_index']))
            return True
        if key == 'audio/pcm/48000/2':
            if len(data) % 4:
                raise ValueError('incomplete S16_LE stereo sample')
            # AudioData is mono. Widen to Python integers before downmixing.
            msg = AudioData()
            msg.header.stamp = stamp
            msg.header.frame_id = self.frame_id
            msg.data = array('h', ((left + right) // 2
                                   for left, right in struct.iter_unpack('<hh', data)))
            self.audio.publish(msg)
            return True
        if key != 'camera/h264':
            return False
        packet = H264Packet()
        packet.header.stamp = stamp
        packet.header.frame_id = self.frame_id
        packet.seq = self.seq
        packet.data = array('B', data)
        self.video.publish(packet)
        self.seq += 1
        self._parse(data, stamp)
        return True

    def publish_intrinsics(self, width, height, stamp):
        if not self.camera_dir:
            return
        if self.profile_size != (width, height):
            self.profile_size, self.profile = (width, height), None
            root = Path(self.camera_dir)
            path = root/f'{width}x{height}'/'camera.json'
            try:
                data = json.loads(path.read_text())
                k, d = data['k'], data['d']
                if (data['serial'] != root.parent.name or data['width'] != width
                        or data['height'] != height or data['distortion_model'] != 'plumb_bob'
                        or len(k) != 9 or len(d) != 5 or not all(math.isfinite(x) for x in k+d)
                        or min(k[0], k[4]) <= 0):
                    raise ValueError('incompatible calibration')
                msg = CameraInfo(width=width, height=height, distortion_model='plumb_bob')
                msg.header.frame_id = self.frame_id
                msg.k, msg.d = list(map(float, k)), list(map(float, d))
                if os.getenv('S1_CAMERA_RECTIFIED') == '1':
                    msg.d = [0.0]*5  # The onboard encoder received an already rectified image.
                msg.r = [1.,0.,0., 0.,1.,0., 0.,0.,1.]
                msg.p = [float(x) for x in (k[0],0,k[2],0, 0,k[4],k[5],0, 0,0,1,0)]
                self.profile = msg
            except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
                self.logger.warning(f'CameraInfo disabled for {path}: {exc}')
        if self.profile is not None:
            self.profile.header.stamp = stamp
            self.camera_info.publish(self.profile)

    def _parse(self, data, stamp):
        # Zenoh chunks may split NALs. Only image_transport decodes the pixels.
        try:
            if self.parser is None:
                self.parser = av.CodecContext.create('h264', 'r')
            start = self.previous_stamp or stamp
            for packet in self.parser.parse(data):
                w, h = self.parser.width, self.parser.height
                if packet.is_keyframe and w > 0 and h > 0:
                    self.synced = True
                if self.synced and w > 0 and h > 0:
                    publish_packet(self.transport, packet, start, self.frame_id, w, h, self.pts)
                    self.publish_intrinsics(w, h, start)
                    self.pts += 1
                start = stamp
            self.previous_stamp = start
        except FFmpegError as exc:
            self.logger.warning(f'H.264 parser reset ({exc})', throttle_duration_sec=5.0)
            self.parser = self.previous_stamp = None
            self.synced = False

    def flush(self):
        if self.parser is not None:
            self._parse(None, self.previous_stamp)
            self.parser = self.previous_stamp = None
            self.synced = False
