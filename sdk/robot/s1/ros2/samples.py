"""Record the isolated MuJoCo ROS graph; never connect to a robot gateway."""
import argparse
from collections import Counter
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
import time

import rclpy
from rclpy.serialization import deserialize_message
from rclpy.qos import QoSProfile, DurabilityPolicy
from rosidl_runtime_py.utilities import get_message
import rosbag2_py as bag
from geometry_msgs.msg import Twist
from robomaster_msgs.msg import GimbalCommand, LEDEffect
from std_msgs.msg import ColorRGBA

ROOT = Path(__file__).resolve().parents[4]
# Duration, forward/left m/s, CCW rad/s, camera pan/tilt rad/s, RGB, display effect.
REST = (.6, 0., 0., 0., 0., 0., (0., .8, .75), 1)
SCENES = {
    'forward': [(3., .14, 0., 0., 0., 0., (.1, 1., .2), 1)],
    'strafe': [(3., 0., .13, 0., 0., 0., (.3, .2, 1.), 2)],
    'turn': [(3., 0., 0., .36, 0., 0., (1., .4, .05), 3)],
    'camera-sweep': [(1., 0., 0., 0., k*.55, k*.19, (.2, .6, 1.), 4)
                     for k in (1, -1, -1, 1)],
    'light-show': [(1.5, 0., 0., 0., 0., 0., rgb, effect)
                   for effect, rgb in enumerate([(1., .15, .05), (.1, .9, .35),
                                                 (.1, .4, 1.), (1., .5, .1)], 1)],
    'tour': [(2., .13, 0., 0., .25, .1, (0., 1., .55), 1),
             (2., 0., .13, 0., -.5, -.17, (.6, .1, 1.), 2),
             (2., .1, 0., .35, .25, .07, (1., .5, .05), 4),
             (1., -.12, 0., 0., 0., 0., (.1, .55, 1.), 3)],
}
TOPICS = """odom joint_states imu battery state diagnostics connected sdk/watchdog sdk/wheels
sdk/wheel_speeds sdk/buttons sdk/chassis sdk/chassis_flags sdk/raw sdk/inputs sdk/system sdk/services
sdk/ack sdk/encoders sdk/display sim/state sim/ack tf tf_static
camera/image_color/ffmpeg camera/image_color camera/image_h264 markers
cmd_vel cmd_gimbal leds/effect""".split()


def record(node, name, directory):
    drive = node.create_publisher(Twist, 'cmd_vel', 5)
    pan = node.create_publisher(GimbalCommand, 'cmd_gimbal', 5)
    led = node.create_publisher(LEDEffect, 'leds/effect', 5)
    # The names and frames of a live SIM: /sim/odom with sim/odom, like /s1_SERIAL/odom on the robot.
    paths = {key: node.resolve_topic_name(key) for key in TOPICS}
    limit = time.monotonic()+15
    while True:
        types = dict(node.get_topic_names_and_types())
        if all(path in types for path in paths.values()) and all(
                pub.get_subscription_count() for pub in (drive, pan, led)):
            break
        if time.monotonic() > limit:
            raise RuntimeError([path for path in paths.values() if path not in types])
        rclpy.spin_once(node, timeout_sec=.05)

    writer = bag.SequentialWriter()
    writer.open(bag.StorageOptions(uri=str(directory), storage_id='mcap',
                storage_config_uri=str(ROOT/'dev-env/config/mcap.yaml')), bag.ConverterOptions('', ''))
    counts = Counter()
    # The three video topics join independently. Only commit complete
    # triplets, starting on the first independently decodable keyframe.
    pending = {}
    started = False
    def callback(key, path, cls):
        def receive(raw):
            nonlocal started
            if key.startswith('camera/'):
                msg = deserialize_message(raw, cls)
                # CompressedVideo has no std_msgs/Header.
                stamp = msg.timestamp if key == 'camera/image_color' else msg.header.stamp
                group = pending.setdefault((stamp.sec, stamp.nanosec), {})
                group[key] = raw
                if len(group) == 3:
                    pending.pop((stamp.sec, stamp.nanosec))
                    packet = 'camera/image_color/ffmpeg'
                    if not started:
                        started = bool(deserialize_message(group[packet], get_message(types[paths[packet]][0])).flags & 1)
                    if started:
                        now = time.time_ns()
                        for topic, data in group.items():
                            writer.write(paths[topic], data, now)
                            counts[topic] += 1
                if len(pending) > 10:
                    pending.pop(next(iter(pending)))
                return
            writer.write(path, raw, time.time_ns())
            counts[key] += 1
        return receive

    for i, (key, path) in enumerate(paths.items()):
        typ, = types[path]
        writer.create_topic(bag.TopicMetadata(id=i, name=path, type=typ, serialization_format='cdr'))
        qos = QoSProfile(depth=30)
        if key in ('tf_static', 'connected'):
            qos.durability = DurabilityPolicy.TRANSIENT_LOCAL
        node.create_subscription(get_message(typ), path, callback(key, path, get_message(typ)), qos, raw=True)

    def spin_until(t):
        while time.monotonic() < t:
            rclpy.spin_once(node, timeout_sec=max(0., min(.02, t-time.monotonic())))

    try:
        while not all(counts[k] for k in ('tf_static','tf','imu','camera/image_color','markers')):
            if time.monotonic() > limit:
                raise RuntimeError(counts)
            spin_until(time.monotonic()+.05)
        for duration, x, y, w, yaw, pitch, color, effect in [REST, *SCENES[name], REST]:
            cmd = Twist()
            cmd.linear.x, cmd.linear.y, cmd.angular.z = x, y, w
            led.publish(LEDEffect(mask=63, submask=255, effect=effect, t1=.25, t2=.25,
                                  color=ColorRGBA(r=color[0], g=color[1], b=color[2], a=1.)))
            start = time.monotonic()
            for tick in range(round(20*duration)):
                drive.publish(cmd)
                pan.publish(GimbalCommand(yaw_speed=yaw, pitch_speed=pitch))
                spin_until(start+(tick+1)/20)
        spin_until(time.monotonic()+.2)
        # A scene without motion sends only stops, and the robot does not answer those.
        missing = set(paths)-counts.keys()-{'sdk/ack'}
        if missing:
            raise RuntimeError(missing)
    finally:
        writer.close()
    print(name, counts['imu'], 'IMU samples,', counts['camera/image_color'], 'H.264 frames')


def main(name, dest):
    # s1 ros2 samples selects a free port, so this graph is separate from a running SIM.
    # Keep the bundled files small, and independent of the selected robot's calibration.
    env = dict(os.environ, S1_SIM_CAMERA='640x360@10', S1_SIM_LENS='pinhole')
    launch = subprocess.Popen(['ros2','launch','s1_ros2','s1.launch.py','sim:=true',
                               'router:=true'], start_new_session=True, env=env)
    node = None
    try:
        rclpy.init()
        node = rclpy.create_node('example_recorder', namespace='sim')
        with TemporaryDirectory(dir=dest) as tmp:
            directory = Path(tmp)/name
            record(node, name, directory)
            file, = directory.glob('*.mcap')
            file.replace(dest/(name+'.mcap'))
    finally:
        if node:
            node.destroy_node()
        rclpy.try_shutdown()
        launch.send_signal(signal.SIGINT)
        launch.wait(timeout=15)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('scene', choices=[*SCENES, 'all'], default='all', nargs='?')
    args = parser.parse_args()
    dest = ROOT/'samples/s1'
    dest.mkdir(exist_ok=True)
    if args.scene == 'all':
        for scene in SCENES:
            subprocess.run([ROOT/'sdk/s1', 'ros2', 'samples', scene], check=True)
    else:
        main(args.scene, dest)
