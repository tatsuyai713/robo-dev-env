"""Read each sample, decode every H.264 packet and check the recorded motion.

/camera/image_color is CompressedVideo, as on the robot. Samples recorded before
that change hold decoded bgr8 images there, which are compared with the H.264.
They also have no /sim prefix in topic and frame names.
"""
import json
import av
import numpy as np
import rosbag2_py as bag
from rclpy.serialization import deserialize_message
from rosidl_runtime_py.utilities import get_message
from samples import ROOT, SCENES


def check(name):
    reader = bag.SequentialReader()
    reader.open(bag.StorageOptions(uri=str(ROOT/'samples/s1'/(name+'.mcap')), storage_id='mcap'),
                bag.ConverterOptions('', ''))
    types = {t.name: get_message(t.type) for t in reader.get_all_topics_and_types()}
    decoder = av.CodecContext.create('h264', 'r')
    images, raw, packets, poses, joints, imu, colors = [], [], [], [], [], [], set()
    seen, frames = set(), set()
    new = any(name.startswith('/sim/sdk/') for name in types)
    annex_b, compressed = [], []
    while reader.has_next():
        topic, data, _ = reader.read_next()
        msg = deserialize_message(data, types[topic])
        key = topic.removeprefix('/sim')
        seen.add(key)
        if hasattr(msg, 'header') and msg.header.frame_id:
            frames.add(msg.header.frame_id)
        if key == '/camera/image_color/ffmpeg':
            assert msg.encoding.startswith('h264;')
            packets.append(bytes(msg.data))
            for frame in decoder.decode(av.Packet(packets[-1])):
                assert (frame.width, frame.height) == (640, 360)
                images.append(frame.to_ndarray(format='bgr24')[::12, ::12].copy())
        elif key == '/camera/image_h264':
            annex_b.append(bytes(msg.data))
        elif key == '/camera/image_color' and hasattr(msg, 'format'):
            assert msg.format == 'h264'
            compressed.append(bytes(msg.data))
        elif key == '/camera/image_color':
            assert msg.encoding == 'bgr8'
            raw.append(np.frombuffer(msg.data, np.uint8).reshape(360,640,3)[::12, ::12].copy())
        elif key == '/sdk/encoders':
            value = json.loads(msg.data)['value']
            assert value['order'] == ['FL','FR','RL','RR'] and len(value['rad_s']) == 4
        elif key == '/odom':
            pose = msg.pose.pose
            poses.append((pose.position.x, pose.position.y, pose.orientation.z))
        elif key == '/joint_states' and 'gimbal_joint' in msg.name:
            joints.append(tuple(msg.position[msg.name.index(joint)] for joint in ('gimbal_joint', 'blaster_joint')))
        elif key == '/imu':
            a = msg.linear_acceleration
            imu.append((a.x, a.y, a.z, msg.angular_velocity.z))
        elif key == '/markers':
            assert len(msg.markers) == 24
            colors.add(tuple((m.action, m.color.r, m.color.g, m.color.b) for m in msg.markers[4:]))
    assert {'/tf_static','/tf','/sdk/wheels','/sdk/encoders','/sdk/watchdog','/battery'} <= seen
    assert frames and all(name.startswith('sim/') == new for name in frames), frames
    if new:
        assert {'/sdk/raw','/sdk/system','/sdk/services','/sdk/inputs','/sim/state'} <= seen
        assert raw == []
    assert packets == annex_b
    assert len(images) >= 35 and len(images) == len(packets)
    if raw:
        assert len(images) == len(raw) and not compressed
        assert np.abs(np.subtract(images, raw, dtype=float)).mean() < 2
    else:
        assert compressed == packets
    assert len(imu) >= 4*len(images) and np.allclose(np.array(imu)[:,2], 9.81, atol=.01)
    assert len(colors) >= 2
    span = np.ptp(poses, axis=0)
    if name in ('tour','camera-sweep'):
        assert min(np.ptp(joints, axis=0)) > .15
        assert np.abs(np.subtract(images[0], images[len(images)//4], dtype=float)).mean() > 5
    if name in ('forward','tour'):
        assert span[0] > .2 and np.ptp(imu, axis=0)[0] > .2
    if name in ('strafe','tour'):
        assert span[1] > .2 and np.ptp(imu, axis=0)[1] > .2
    if name in ('turn','tour'):
        assert span[2] > .25 and np.ptp(imu, axis=0)[3] > .25
    print(name, len(images), 'frames', len(imu), 'IMU', len(colors), 'LED states', span.round(3))


if __name__ == '__main__':
    for scene in SCENES:
        check(scene)
