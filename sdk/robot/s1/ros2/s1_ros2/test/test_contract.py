"""The SIM must offer the robot's topics exactly as the robot does.

The robot side is never written down here. Topics, types, queue depths and node names are
read from sdk/robot/s1/onboard, the JSON layout comes from its headers compiled on this PC,
and the conversions are checked on the real C++ with synthetic bus frames. Run lwrcl_contract.sh
to repeat the last part on the unmodified LWRCL program.
"""
from collections import deque
import importlib
import json
from math import isnan, nan, pi, radians, tau
import os
from pathlib import Path
import re
import signal
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest import TestCase
import uuid

import rclpy
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy

from s1_ros2 import duss
from s1_ros2.onboard import Onboard

S1 = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(S1))
from feedback import decode_feedback
LWRCL = os.getenv('S1_ONBOARD_BINARY')  # The robot's own build. It has no ROS arguments and one bus name.
# Endpoints of the robot's s1-zenoh build that the SIM does not offer, each one named here.
# The signed copies of imu and odom need the robot's telemetry key (#ifdef S1_TELEMETRY_AUTH).
# The camera's Native IPC groups (preview.hpp, S1_NATIVE_CAMERA, topic_) are not ROS topics.
ROBOT_ONLY = {
    ('publisher', 'sdk/auth/imu'): ('s1_telemetry', 'std_msgs/msg/ByteMultiArray', 1),
    ('publisher', 'sdk/auth/odom'): ('s1_telemetry', 'std_msgs/msg/ByteMultiArray', 1),
    ('native publisher', 'camera/image_yuy2'): ('s1_camera', 'fixedsized_msgs/msg/FixedImage360pYuy2', 1),
}


def robot_endpoints():
    """{(kind, topic): (node, ROS type, depth)} from the onboard C++ sources."""
    files = {path.name: path.read_text() for path in sorted((S1/'onboard').glob('*.[hc]pp'))}
    everything = '\n'.join(files.values())
    roles = {function: role for role, function in
             re.findall(r'role=="(\w+)"\) (?:onboard::)?(\w+)\(', files['main.cpp'])}
    owner = {'preview.hpp': 'preview', 'sensors.hpp': 'telemetry', 'controls.hpp': 'telemetry'}
    # Types that LWRCL lacks are declared in the sources with their DDS name.
    wire = {name.split('::')[-1]: f'{package}/msg/{message}' for name, package, message in re.findall(
        r'get_dds_type_name<([\w:]+)>\(\) \{\s*return "(\w+)::msg::dds_::(\w+)_"', everything)}

    def ros_type(name, before):
        alias = re.findall(rf'using {name}=([\w:]+);', before)
        name = alias[-1] if alias else name
        if '::' not in name:
            full = re.search(rf'using (\w+::msg::{name});', everything)
            if full:
                name = full.group(1)
            elif name in wire:
                return wire[name]
            else:
                name, = [f'{package}::msg::{name}' for package in re.findall(r'using namespace (\w+)::msg;', everything)
                         if hasattr(importlib.import_module(package+'.msg'), name)]
        return name.replace('::', '/')

    result, robot_only = {}, {}
    for file, text in files.items():
        found = 0
        signed = [m.span() for m in re.finditer(r'#ifdef S1_TELEMETRY_AUTH\n.*?#(?:else|endif)\n', text, re.S)]
        for match in re.finditer(r'create_(publisher|subscription)<([\w:]+)>\((?:"([^"]+)"|(topic_)),(?:rclcpp::QoS\()?(\d+)'
                                 r'|zero_copy::Image(Publisher) \w+\(node,"([^"]+)",rclcpp::QoS\((\d+)\)\)', text):
            kind, name, topic, native, depth, image, image_topic, image_depth = match.groups()
            before = text[:match.start()]
            function = owner.get(file) or re.findall(r'static void (\w+)\(', before)[-1]
            if image:
                kind, name, topic, depth = 'publisher', 'sensor_msgs::msg::Image', image_topic, image_depth
            into = result
            if native:
                kind, topic, into = 'native '+kind, re.search(r'topic_\(ns\+"/([^"]+)"\)', text).group(1), robot_only
            elif any(start <= match.start() < end for start, end in signed):
                into = robot_only
            into[kind, topic] = roles[function], ros_type(name, before), int(depth)
            found += 1
        # A new way to create an endpoint must not slip through: every one is understood, and one
        # that only the robot's build has is in ROBOT_ONLY.
        declared = len(re.findall(r'create_(?:publisher|subscription|service|client|timer)\b|ImagePublisher ', text))
        if declared != found:
            raise AssertionError(f'{file}: {declared} endpoints, {found} understood')
    if robot_only != ROBOT_ONLY:
        raise AssertionError(f'robot-only endpoints {robot_only}, expected {ROBOT_ONLY}')
    return result


def keys(value):
    """Nested JSON keys, without the values."""
    return {key: keys(item) for key, item in value.items()} if isinstance(value, dict) else None


class Router:
    """A private router. The test nodes and the SIM under test connect to it."""
    def __init__(self):
        prefix = subprocess.check_output(['ros2', 'pkg', 'prefix', 'rmw_zenoh_cpp'], text=True).strip()
        port = os.environ['S1_ROS_PORT']
        self.process = subprocess.Popen([prefix+'/lib/rmw_zenoh_cpp/rmw_zenohd'], stdout=subprocess.DEVNULL,
            env=dict(os.environ, ZENOH_CONFIG_OVERRIDE=f'listen/endpoints=["tcp/127.0.0.1:{port}"]'))

    def close(self):
        self.process.terminate()
        self.process.wait()


class Case(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.router = Router()
        cls.addClassCleanup(cls.router.close)
        rclpy.init()
        cls.addClassCleanup(rclpy.try_shutdown)
        cls.ns = 'contract_'+uuid.uuid4().hex[:8]
        cls.node = rclpy.create_node('contract', namespace=cls.ns)
        cls.addClassCleanup(cls.node.destroy_node)
        cls.messages = {}

    @classmethod
    def wait(cls, done, timeout=15):
        end = time.monotonic()+timeout
        while not done():
            if time.monotonic() > end:
                return False
            rclpy.spin_once(cls.node, timeout_sec=.02)
        return True

    @classmethod
    def listen(cls, topics):
        for topic, name in topics.items():
            package, _, message = name.split('/')
            # Camera frames: keep the newest only. A fixed-size image stays CDR (rclpy is slow on byte[460800]).
            image = name in ('sensor_msgs/msg/Image', 'fixedsized_msgs/msg/FixedImage360pYuy2')
            store = cls.messages[topic] = deque(maxlen=5) if image else []
            cls.node.create_subscription(getattr(importlib.import_module(package+'.msg'), message), topic,
                                         lambda m, store=store: store.append(m), 50,
                                         raw=package == 'fixedsized_msgs')


class Graph(Case):
    """The launched SIM."""
    @classmethod
    def setUpClass(cls):
        if LWRCL:
            raise cls.skipTest(cls, 'not a SIM')
        super().setUpClass()
        launch = subprocess.Popen(['ros2', 'launch', 's1_ros2', 's1.launch.py', 'router:=false', 'namespace:='+cls.ns],
                                  start_new_session=True, env=dict(os.environ, S1_SIM_LENS='pinhole'))

        def stop():
            launch.send_signal(signal.SIGINT)
            launch.wait(timeout=20)
        cls.addClassCleanup(stop)
        cls.robot = robot_endpoints()
        published = {topic: kind for (side, topic), (_, kind, _) in cls.robot.items() if side == 'publisher'}
        cls.listen({**published, 'tf_static': 'tf2_msgs/msg/TFMessage', 'markers': 'visualization_msgs/msg/MarkerArray',
                    'sdk/buttons': 'sensor_msgs/msg/Joy', 'state': 'robomaster_msgs/msg/ChassisStatus'})
        for topic in ('tf_static',):  # Latched.
            cls.node.create_subscription(importlib.import_module('tf2_msgs.msg').TFMessage, topic,
                cls.messages[topic].append, rclpy.qos.QoSProfile(depth=9, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        commands = {topic: kind for (side, topic), (_, kind, _) in cls.robot.items() if side == 'subscription'}
        cls.wait(lambda: all(cls.node.count_subscribers(topic) for topic in commands))
        package, _, message = commands['leds/color'].split('/')
        color = getattr(importlib.import_module(package+'.msg'), message)
        cls.node.create_publisher(color, 'leds/color', 1).publish(color(g=1.))
        if not cls.wait(lambda: len(cls.messages['sdk/system']) > 1 and len(cls.messages['odom']) > 100 and
                        all(cls.messages.values())):
            raise AssertionError({k: len(v) for k, v in cls.messages.items()})

    def test_endpoints(self):
        self.assertGreaterEqual(len(self.robot), 19)
        for (side, topic), (role, kind, depth) in self.robot.items():
            with self.subTest(topic=topic, side=side):
                info = (self.node.get_publishers_info_by_topic if side == 'publisher' else
                        self.node.get_subscriptions_info_by_topic)(topic)
                info = [i for i in info if i.node_name != 'contract']
                peers = [i for i in info if i.node_name != 'robot_state_publisher']
                self.assertEqual([i.node_name for i in peers], [role])
                # robot_state_publisher reads joint_states and adds the links to tf, also next to a real S1.
                self.assertLessEqual({i.node_name for i in info}-{role}, {'robot_state_publisher'})
                if len(info) > 1:
                    self.assertIn(topic, ('tf', 'joint_states'))
                actual, = peers
                self.assertEqual((actual.node_namespace, actual.topic_type, actual.qos_profile.depth), ('/'+self.ns, kind, depth))
                self.assertEqual((actual.qos_profile.reliability, actual.qos_profile.durability),
                                 (ReliabilityPolicy.RELIABLE, DurabilityPolicy.VOLATILE))

    def test_frames(self):
        def frames(message):
            if hasattr(message, 'get_fields_and_field_types'):
                for field in message.get_fields_and_field_types():
                    value = getattr(message, field)
                    if field in ('frame_id', 'child_frame_id'):
                        yield value
                    elif field != 'texture':  # An unused image inside Marker.
                        yield from frames(value)
            elif isinstance(message, (list, tuple)):
                for item in message:
                    yield from frames(item)
        for topic, messages in self.messages.items():
            for name in set(frames(list(messages)[-5:])):
                with self.subTest(topic=topic):
                    self.assertTrue(name.startswith(self.ns+'/'), name)
        links = {t.child_frame_id for m in self.messages['tf']+self.messages['tf_static'] for t in m.transforms}
        for link in ('base_link', 'gimbal_link', 'camera_optical_link', 'front_left_wheel_link'):
            self.assertIn(f'{self.ns}/{link}', links)

    def test_json(self):
        with TemporaryDirectory() as folder:
            subprocess.run(['g++', '-std=c++17', f'-I{S1}', f'-I{S1}/ros2/s1_ros2/onboard', '-o', folder+'/probe',
                            str(Path(__file__).with_name('contract_probe.cpp'))], check=True)
            raw, system, services, inputs = map(json.loads, subprocess.check_output([folder+'/probe'], text=True).splitlines())
        sim = {topic: json.loads(self.messages[topic][-1].data) for topic in
               ('sdk/raw', 'sdk/system', 'sdk/services', 'sdk/inputs')}
        self.assertEqual(list(sim['sdk/system']), list(system))
        for name, value in sim['sdk/system'].items():
            if name != 'mem_available_kib' and 'freq' not in name:
                self.assertIsNotNone(value, name)
        self.assertIsNone(sim['sdk/system']['mem_available_kib'])  # The robot's kernel lacks it.
        self.assertEqual(list(sim['sdk/services']), list(services))
        self.assertLessEqual(set(sim['sdk/services'].values()), {'running', 'stopped'})
        self.assertEqual(list(sim['sdk/inputs']), list(inputs))
        for name, value in inputs.items():
            self.assertEqual(list(sim['sdk/inputs'][name]), list(value))
        self.assertEqual(list(sim['sdk/raw']), list(raw))
        for name, value in raw.items():
            actual = sim['sdk/raw'][name]
            if isinstance(value, dict):
                self.assertEqual(list(actual), list(value))
                self.assertEqual((actual['source'], actual['unit']), (value['source'], value['unit']))
                if value['value'] and actual['value'] and value['unit'] != 'per_channel':
                    self.assertEqual(keys(actual['value']), keys(value['value']))
        self.assertEqual(json.loads(self.messages['sdk/ack'][0].data), {'led_status': 0})

    def test_audio(self):
        for message in self.messages['audio'][:20]:
            self.assertEqual((len(message.data), list(message.layout.dim), message.layout.data_offset), (960, [], 0))
        self.assertTrue(any(self.messages['audio'][-1].data))

    def test_camera(self):
        preview = (S1/'onboard/preview.hpp').read_text()
        image, video = self.messages['camera/image_raw'][-1], self.messages['camera/image_color'][-1]
        self.assertEqual(image.encoding, re.search(r'image\.encoding="(\w+)"', preview).group(1))
        self.assertEqual(image.step, image.width)
        self.assertEqual(len(image.data), image.width*image.height*3//2)
        self.assertEqual(video.format, re.search(r'msg\.format="(\w+)"', preview).group(1))
        frame = self.ns+re.search(r'msg\.frame_id=ns\.substr\(1\)\+"(/\w+)"', preview).group(1)
        self.assertEqual((image.header.frame_id, video.frame_id), (frame, frame))
        source = (S1/'camera_frame.hpp').read_text()
        size = [int(re.search(rf'\b{name}\s*=\s*(\d+)', source).group(1)) for name in ('width', 'height')]
        if not os.getenv('S1_SIM_CAMERA'):
            self.assertEqual([image.width, image.height], size)
        # The GPU-scaled frames, with the encodings and sizes that preview.hpp writes.
        color, gray = self.messages['camera/gal_yuy2'][-1], self.messages['camera/gal_gray'][-1]
        self.assertEqual((color.encoding, color.width, color.height, color.step, len(color.data)),
                         (re.search(r'yuy2\.encoding="(\w+)"', preview).group(1), 640, 360, 1280, 640*360*2))
        self.assertEqual((gray.encoding, gray.width, gray.height, gray.step, len(gray.data)), ('mono8', 640, 360, 640, 640*360))
        self.assertEqual((color.header.frame_id, gray.header.frame_id), (frame, frame))
        # camera/image_yuy2: fixedsized_msgs/msg/FixedImage360pYuy2 in CDR.
        data = self.messages['camera/image_yuy2'][-1]
        sec, nanosec, size = struct.unpack_from('<iII', data, 4)
        self.assertEqual(data[16:16+size].decode(), frame)
        size, = struct.unpack_from('<I', data, 88)
        encoding = data[92:92+size].decode()
        height, width, = struct.unpack_from('<II', data, 80)
        step, = struct.unpack_from('<I', data, 128)
        self.assertEqual((width, height, step, encoding, len(data)), (640, 360, 1280, 'yuv422_yuy2', 132+640*360*2))
        self.assertLess(abs(time.time()-sec-nanosec*1e-9), 5)

    def test_rates(self):
        hz = int(re.search(r'unsigned hz = (\d+)', (S1/'subscription.hpp').read_text()).group(1))

        def stamps(topic):
            # The time of the robot, so a busy PC does not disturb the measurement.
            return [m.header.stamp.sec+m.header.stamp.nanosec*1e-9 for m in self.messages[topic]]
        for topic in ('imu', 'odom', 'battery', 'joint_states', 'sdk/wheels'):
            times = stamps(topic)
            self.assertAlmostEqual((len(times)-1)/(times[-1]-times[0]), hz, delta=.1*hz, msg=topic)


class Telemetry(Case):
    """The robot's s1_telemetry between a synthetic bus and ROS."""
    ANGLES = [100, -200, 300, -400]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sent, cls.status = [], 0
        cls.robot = Onboard('/'+cls.ns, cls.record, executable=LWRCL, roles=('s1_telemetry',),
                            suffix='' if LWRCL else None)
        cls.addClassCleanup(cls.robot.close)
        endpoints = robot_endpoints()
        cls.listen({topic: kind for (side, topic), (role, kind, _) in endpoints.items()
                    if side == 'publisher' and role == 's1_telemetry'})
        cls.commands = {}
        for (side, topic), (_, kind, _) in endpoints.items():
            if side == 'subscription':
                package, _, message = kind.split('/')
                cls.commands[topic] = cls.node.create_publisher(
                    getattr(importlib.import_module(package+'.msg'), message), topic, 1)
        if not cls.wait(lambda: all(p.get_subscription_count() for p in cls.commands.values()) and
                        all(cls.node.count_publishers(topic) for topic in cls.messages)):
            raise AssertionError('s1_telemetry endpoints are missing')

    @classmethod
    def record(cls, receiver, group, op, payload):
        cls.sent.append((time.monotonic(), receiver, group, op, payload))
        return cls.status

    def packet(self, ms=0, gimbal=ANGLES, voltage=12100, percent=83, x=1.5, speed=(60, -120, 180, -240)):
        return struct.pack('<2x4h4h4I4B18fI4hBB17xHhiBB', *speed, 8192, 16384, 0, 4096, *[ms]*4, *[0]*4,
                           x, 2., 0., .1, .2, 0., .3, .4, 0., .01, .02, -1., .5, .6, .7, 10., 20., -30.,
                           0x42, *gimbal, 0, 0, voltage, 265, -900, percent, 0)

    def push(self, *payloads, gap=.02):
        """Publish frames and return the messages that each topic received."""
        for messages in self.messages.values():
            messages.clear()
        for payload in payloads:
            # Only the SIM build reports that it has published.
            self.assertEqual(self.robot.bus.push(payload, 0 if LWRCL else 1), not LWRCL)
            self.wait(lambda: False, gap)
        self.wait(lambda: len(self.messages['sdk/wheels']) >= len(payloads), 2)
        self.wait(lambda: False, .1)
        return {topic: list(messages) for topic, messages in self.messages.items()}

    def setUp(self):
        self.robot.authorized = True
        self.sent.clear()
        self.wait(lambda: False, .25)  # The lease line and a new window for the gimbal rate.

    def test_conversion(self):
        result = self.push(self.packet())
        self.assertEqual({topic: len(m) for topic, m in result.items() if topic != 'sdk/ack'},
                         {topic: 1 for topic in result if topic != 'sdk/ack'})
        value = decode_feedback('vbus', self.packet())
        wheels, joints = result['sdk/wheels'][0], result['joint_states'][0]
        names = [side+'_wheel_joint' for side in ('front_left', 'front_right', 'rear_left', 'rear_right')]
        self.assertEqual(wheels.name, names)
        self.assertEqual(wheels.header.frame_id, self.ns+'/base_link')
        speed = value['esc']['speed_raw']  # FR, -FL, -RL, RR
        for actual, rpm in zip(wheels.velocity, (-speed[1], speed[0], -speed[2], speed[3])):
            self.assertAlmostEqual(actual, rpm*tau/60)
        self.assertEqual(joints.name, names+['gimbal_joint', 'blaster_joint'])
        self.assertEqual((joints.header, joints.position[:4], joints.velocity[:4]),
                         (wheels.header, wheels.position, wheels.velocity))
        # raw2 and raw3 are relative to the chassis. raw0 and raw1 are relative to the ground.
        gimbal = value['gimbal']
        self.assertAlmostEqual(joints.position[4], -radians(gimbal['raw2']/10))
        self.assertAlmostEqual(joints.position[5], -radians(gimbal['raw3']/10))
        self.assertEqual(list(joints.velocity[4:]), [0., 0.])
        self.assertEqual((len(wheels.effort), len(joints.effort)), (0, 0))
        odom, imu, battery = result['odom'][0], result['imu'][0], result['battery'][0]
        self.assertEqual((odom.header.frame_id, odom.child_frame_id), (self.ns+'/odom', self.ns+'/base_link'))
        self.assertEqual((odom.pose.pose.position.x, odom.pose.pose.position.y), (1.5, -2.))
        self.assertAlmostEqual(odom.twist.twist.linear.y, -.4, places=6)
        self.assertEqual(odom.pose.pose.orientation, imu.orientation)
        self.assertAlmostEqual(imu.linear_acceleration.z, 9.81, places=5)
        self.assertAlmostEqual(imu.angular_velocity.z, -.7, places=5)
        for covariance in (odom.pose.covariance, odom.twist.covariance, imu.orientation_covariance,
                           imu.linear_acceleration_covariance, imu.angular_velocity_covariance):
            self.assertFalse(any(covariance))
        self.assertAlmostEqual(battery.voltage, 12.1, places=5)
        self.assertAlmostEqual(battery.percentage, .83, places=5)
        self.assertAlmostEqual(battery.current, -.9, places=5)
        self.assertAlmostEqual(battery.temperature, 26.5, places=5)
        self.assertTrue(isnan(battery.charge) and isnan(battery.capacity) and battery.present)
        self.assertEqual(result['sdk/chassis_flags'][0].data, 0x42)
        transform, = result['tf'][0].transforms
        self.assertEqual((transform.header, transform.child_frame_id), (odom.header, odom.child_frame_id))

    def test_missing_values(self):
        for change, missing in ((dict(voltage=0), {'battery'}), (dict(percent=101), {'battery'}),
                                (dict(x=nan), {'imu', 'odom', 'tf'})):
            with self.subTest(change=change):
                result = self.push(self.packet(**change))
                self.assertEqual({topic for topic, m in result.items() if not m}-{'sdk/ack'}, missing)

    def test_gimbal_without_chassis(self):
        # A restarted bus: the wheels report zero, as before this joint was added.
        blank = bytes(2+112)+struct.pack('<4h', *self.ANGLES)+bytes(29)
        result = self.push(blank)
        joints, = result['joint_states']
        self.assertEqual(list(joints.velocity[:4]), [0.]*4)
        self.assertAlmostEqual(joints.position[4], -radians(30))
        self.assertFalse(result['battery'])
        # And the reverse: the gimbal reads as centred.
        joints, = self.push(self.packet(gimbal=[0]*4))['joint_states']
        self.assertEqual([abs(v) for v in joints.position[4:]], [0., 0.])
        self.assertNotEqual(joints.velocity[0], 0)

    def test_gimbal_rate(self):
        frames = [self.packet(gimbal=[0, 0, 20*i, -10*i]) for i in range(8)]
        joints = self.push(*frames)['joint_states']
        self.assertEqual(len(joints), 8)
        times = [m.header.stamp.sec+m.header.stamp.nanosec*1e-9 for m in joints]
        rate = (joints[-1].position[4]-joints[-6].position[4])/(times[-1]-times[-6])
        self.assertLess(rate, -1)
        self.assertAlmostEqual(joints[-1].velocity[4], rate, delta=.02*abs(rate))
        self.assertAlmostEqual(joints[-1].velocity[5], -rate/2, delta=.02*abs(rate))

    # Commands. The lease line arrives every 100 ms, as from the robot's Launcher.

    def commands_to(self, receiver):
        return [(t, group, op, payload) for t, to, group, op, payload in self.sent if to == receiver]

    def replies(self):
        return [json.loads(m.data) for m in self.messages['sdk/ack']]

    def turret(self, yaw, pitch):
        from robomaster_msgs.msg import GimbalCommand
        self.commands['cmd_gimbal'].publish(GimbalCommand(yaw_speed=yaw, pitch_speed=pitch))

    def speeds(self):
        return [(t, *struct.unpack('<3h', payload[:6])) for t, group, op, payload in self.commands_to(duss.GIMBAL)
                if (group, op) == (0x04, 0x0c) and payload[6:] == b'\xdc\0']

    def modes(self):
        return [payload for _, group, op, payload in self.commands_to(duss.SENSORS) if (group, op) == (0x3f, 0x46)]

    def test_gimbal_command(self):
        for yaw, pitch, expected in ((radians(30), radians(-10), (-300, 0, 100)),
                                     (radians(-360), radians(90), (1800, 0, -450))):  # Scaled together to 180 deg/s.
            with self.subTest(yaw=yaw):
                self.sent.clear()
                self.messages['sdk/ack'].clear()
                self.turret(yaw, pitch)
                self.assertTrue(self.wait(lambda: len(self.speeds()) > 1, 2))
                self.assertLessEqual(len(self.modes()), 1)  # Free mode, once per lease.
                (start, *speed), (stop, *zero) = self.speeds()[:2]
                self.assertEqual(tuple(speed), expected)
                self.assertEqual(zero, [0]*3)
                self.assertAlmostEqual(stop-start, .3, delta=.06)  # The gimbal's own time limit.
                self.wait(self.replies, 1)
                self.assertEqual(self.replies()[-1],
                    {'backend': 'stock', 'applied': True, 'status': 0, 'error': None, 'enabled': True})
        self.assertFalse(self.commands_to(duss.CHASSIS))

    def test_gimbal_stop(self):
        self.turret(.2, 0.)
        self.assertTrue(self.wait(self.speeds, 2))
        for bad in ((0., 0.), (nan, .1), (.1, float('inf'))):
            with self.subTest(command=bad):
                self.wait(lambda: False, .15)
                self.turret(.2, 0.)
                self.assertTrue(self.wait(lambda: self.speeds()[-1][1] == -115, 1), self.speeds())
                self.turret(*bad)
                self.assertTrue(self.wait(lambda: self.speeds()[-1][1:] == (0, 0, 0), .25), self.speeds())

    def test_gimbal_needs_the_lease(self):
        self.robot.authorized = False
        self.wait(lambda: False, .25)
        self.sent.clear()
        self.messages['sdk/ack'].clear()
        self.turret(.2, 0.)
        self.assertTrue(self.wait(self.replies, 1))
        self.assertEqual(self.replies(), [{'applied': False, 'error': 'bench session required'}])
        self.assertEqual(self.sent, [])
        # With the lease back, a stop does not switch the robot's mode.
        self.robot.authorized = True
        self.wait(lambda: False, .25)
        self.turret(0., 0.)
        self.wait(lambda: False, .3)
        self.assertEqual(self.sent, [])
        # Losing the lease while moving stops the gimbal before its 300 ms limit.
        self.turret(.2, 0.)
        self.assertTrue(self.wait(self.speeds, 1))
        self.assertEqual(self.modes(), [b'\0'])
        start = self.speeds()[0][0]
        self.robot.authorized = False
        self.assertTrue(self.wait(lambda: len(self.speeds()) > 1, 1))
        self.assertEqual(self.speeds()[1][1:], (0, 0, 0))
        self.assertLess(self.speeds()[1][0]-start, .25)

    def test_gimbal_does_not_delay_the_wheels(self):
        from geometry_msgs.msg import Twist
        robot, sent = self.robot, self.sent
        robot.authorized = False
        self.wait(lambda: False, .25)
        robot.authorized = True
        self.wait(lambda: False, .25)
        drive = Twist()
        drive.linear.x = .1

        def handle(receiver, group, op, payload):
            sent.append((time.monotonic(), receiver, group, op, payload))
            return None if op == 0x46 else 0  # The mode change is never acknowledged.
        robot.bus.handle = handle
        self.addCleanup(setattr, robot.bus, 'handle', self.record)
        tick = 0

        def wheels():
            return [(t, struct.unpack('<4h', payload)) for t, group, op, payload in self.commands_to(duss.CHASSIS) if op == 0x20]
        start = time.monotonic()
        while time.monotonic() < start+1.5:
            tick += 1
            robot.bus.push(self.packet(ms=tick*20, speed=[0]*4), 0)
            self.commands['cmd_vel'].publish(drive)
            self.turret(.2, 0.)
            self.wait(lambda: False, .02)
        moving = [t for t, speed in wheels() if any(speed)]
        self.assertGreater(len(moving), 8)
        self.assertLess(max(b-a for a, b in zip(moving, moving[1:])), .15)  # No gap from the mode's 65 ms wait.
        self.assertFalse([1 for t, speed in wheels() if not any(speed) and t > moving[0]])  # And no watchdog stop.
        self.assertGreater(len(self.modes()), 3)
        self.assertFalse([s for s in self.speeds() if any(s[1:])])
        self.assertIn({'backend': 'stock', 'applied': False, 'status': -3, 'error': 'free mode not acknowledged',
                       'enabled': False}, self.replies())

    def test_wheels(self):
        from std_msgs.msg import Float64MultiArray
        rates = self.commands['sdk/cmd_wheels']
        tick = 0

        def run(data, seconds):
            nonlocal tick
            end = time.monotonic()+seconds
            while time.monotonic() < end:
                tick += 1
                self.robot.bus.push(self.packet(ms=tick*20), 0)
                if data is not None and tick % 2:
                    rates.publish(Float64MultiArray(data=data))
                self.wait(lambda: False, .02)

        def sent():
            return [(t, duss.wheel_rates(payload)) for t, group, op, payload in self.commands_to(duss.CHASSIS) if op == 0x20]
        run([1., 2., 3., -4.], .8)
        self.assertEqual([op for _, _, op, _ in self.commands_to(duss.CHASSIS)][:2], [0x19, 0x20])
        for actual, expected in zip(sent()[-1][1], (1., 2., 3., -4.)):
            self.assertAlmostEqual(actual, expected, delta=pi/60+1e-6)  # Whole RPM.
        run(None, .5)
        self.assertEqual(sent()[-1][1], [0.]*4)
        self.assertAlmostEqual(sent()[-1][0]-sent()[-2][0], .2, delta=.06)
        for bad in ([1.]*3, [1., 1., 1., 4.1], [nan, 1., 1., 1.]):
            run([1.]*4, .4)
            self.assertTrue(any(sent()[-1][1]))
            run(bad, .25)
            self.assertFalse(any(sent()[-1][1]), bad)

    def test_resident_app(self):
        """The motion of an app started with s1 project start: taken without a session, not during one, not when stopped."""
        publisher = os.getenv('S1_RESIDENT_BINARY')
        if not publisher:
            self.skipTest('needs the LWRCL publisher of lwrcl_contract.sh')
        from std_msgs.msg import Float64MultiArray
        rates = self.commands['sdk/cmd_wheels']
        session = [False]
        tick = 0

        def run(seconds, other=None):
            nonlocal tick
            self.sent.clear()
            self.messages['sdk/ack'].clear()
            end = time.monotonic()+seconds
            while time.monotonic() < end:
                tick += 1
                self.robot.bus.push(self.packet(ms=tick*20), 0)
                if other and tick % 2:
                    rates.publish(Float64MultiArray(data=[other]*4))
                self.wait(lambda: False, .02)
            return [duss.wheel_rates(payload) for _, _, op, payload in self.commands_to(duss.CHASSIS) if op == 0x20]

        def errors():
            return {r.get('error') for r in self.replies()}

        def near(speeds, value):
            return [s for s in speeds if all(abs(x-value) < .06 for x in s)]
        self.robot._session_open = lambda folder: session[0]
        self.addCleanup(self.robot.__dict__.pop, '_session_open', None)
        self.addCleanup(setattr, self.robot, 'authorized', True)
        os.environ['S1_SIM_LEASE_DIR'] = '/nonexistent'
        self.addCleanup(os.environ.pop, 'S1_SIM_LEASE_DIR', None)
        # The lease thread reads the folder once, at its start: restart it in the shared SIM's mode.
        self.robot.stopping.set()
        self.robot.lease.join()

        def restart():
            self.robot.stopping.clear()
            self.robot.lease = threading.Thread(target=self.robot._authorize, daemon=True)
            self.robot.lease.start()

        def restore():
            self.robot.stopping.set()
            self.robot.lease.join()
            os.environ.pop('S1_SIM_LEASE_DIR', None)
            restart()
            self.wait(lambda: False, .3)  # the change to BENCH releases the chassis before the next test
        restart()
        self.addCleanup(restore)
        marked = '53315241'  # "S1RA"; written backwards, as Zenoh prints an id
        ident = '1'+uuid.uuid4().hex[1:24]+bytes(reversed(bytes.fromhex(marked))).hex()
        app = subprocess.Popen([publisher, '/'+self.ns], env=dict(os.environ, ZENOH_CONFIG_OVERRIDE=
            f'mode="client";connect/endpoints=["tcp/127.0.0.1:{os.environ["S1_ROS_PORT"]}"];id="{ident}"'))
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        run(2.)
        with self.subTest('no session: the resident app drives'):
            self.assertGreater(len(near(run(1.), 1.)), 5)
        with self.subTest('an unpaired peer neither drives nor stops it'):
            speeds = run(1., other=2.)
            self.assertGreater(len(near(speeds, 1.)), 5)
            self.assertEqual(len(near(speeds, 1.)), len([s for s in speeds if any(s)]))
            self.assertIn('bench session required', errors())
        with self.subTest('a session drives alone'):
            session[0] = True
            run(.5)
            speeds = run(1.5, other=2.)
            self.assertGreater(len(near(speeds, 2.)), 5)
            self.assertFalse(near(speeds, 1.))
            self.assertIn('resident app: motion stopped or another session is driving', errors())
            session[0] = False
        with self.subTest('stopped'):
            run(.5)
            self.robot.authorized = False
            run(.3)
            self.assertFalse([s for s in run(1.2) if any(s)])
            self.assertIn('resident app: motion stopped or another session is driving', errors())
        with self.subTest('the app ended: the wheels stop by themselves'):
            self.robot.authorized = True
            self.assertTrue(near(run(1.), 1.))
            app.kill()
            speeds = run(2.)
            self.assertFalse([s for s in speeds[len(speeds)//2:] if any(s)])
            self.assertFalse(any(speeds[-1]))
            # A second later the chassis is given back: one change of the SDK mode, and nothing after it.
            self.assertEqual(len([1 for _, _, op, _ in self.commands_to(duss.CHASSIS) if op == 0x19]), 1)
            run(.5)
            self.assertFalse(self.commands_to(duss.CHASSIS))
