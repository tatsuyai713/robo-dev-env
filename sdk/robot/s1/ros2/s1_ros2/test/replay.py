"""Loopback-only Annex B -> Zenoh -> ROS 2 ffmpeg transport -> raw smoke test."""
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import uuid

import av
import rclpy
import zenoh
from sensor_msgs.msg import Image
from ffmpeg_image_transport_msgs.msg import FFMPEGPacket


def replay(path):
    with av.open(str(path), format='h264') as source:
        expected = sum(1 for _ in source.decode(video=0))
    assert expected > 0
    ns = 'replay_' + uuid.uuid4().hex
    cfg = zenoh.Config()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1",0))
        endpoint = "tcp/127.0.0.1:" + str(probe.getsockname()[1])
    cfg.insert_json5("listen/endpoints", f'["{endpoint}"]')
    cfg.insert_json5('scouting/multicast/enabled', 'false')
    cfg.insert_json5('scouting/gossip/enabled', 'false')
    with zenoh.open(cfg) as local:
        assert endpoint.startswith('tcp/127.0.0.1:')
        pub = local.declare_publisher(ns+'/camera/h264')
        launch = subprocess.Popen(['ros2','launch','s1_ros2','s1.launch.py','sim:=false',
            'namespace:='+ns,'prefix:='+ns,'endpoint:='+endpoint], start_new_session=True)
        node = None
        try:
            rclpy.init()
            node = rclpy.create_node('video_probe', namespace=ns)
            packets, images = [], []
            node.create_subscription(FFMPEGPacket, 'camera/image_color/ffmpeg',
                                     lambda m: packets.append((m.pts,m.flags,m.width,m.height)), 50)
            node.create_subscription(Image, 'camera/image_color',
                                     lambda m: images.append((m.width,m.height,m.encoding)), 50)

            def spin(seconds):
                end = time.monotonic()+seconds
                while time.monotonic()<end:
                    rclpy.spin_once(node, timeout_sec=.005)

            for _ in range(150):
                if (pub.matching_status.matching and node.count_publishers('camera/image_color')
                        and node.count_subscribers('camera/image_color/ffmpeg') >= 2):
                    break
                spin(.1)
            else:
                raise RuntimeError('video endpoints unavailable')
            spin(.5)
            with path.open('rb') as stream:
                while chunk := stream.read(4093):
                    pub.put(chunk)
                    spin(.02)
            pub.put(b'')
            for _ in range(60):
                if len(images)>=expected:
                    break
                spin(.05)
            print(f'input={expected} packets={len(packets)} decoded={len(images)}', images[:1])
            assert [p[0] for p in packets] == list(range(expected))
            assert packets[0][1] & 1
            assert images == [(w,h,'bgr8') for _,_,w,h in packets]
        finally:
            launch.send_signal(signal.SIGINT)
            launch.wait(timeout=15)
            if node:
                node.destroy_node()
            rclpy.try_shutdown()


if __name__ == '__main__':
    replay(Path(sys.argv[1]))
