"""The SIM takes every drive command that the robot takes, at the robot's maximums.

cmd_vel and local/follow_rates go through the robot's own s1_onboard (controls.hpp, mecanum.hpp,
follow_rates.hpp), which sends wheel rates up to drive_wheel_rad_s on the bus. The simulated firmware
must accept them, and a command it cannot take must stop the wheels, never end robomaster_driver.
"""
from collections import deque
import math
import os
from pathlib import Path
import re
import signal
import struct
import subprocess
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
import uuid

import rclpy
from geometry_msgs.msg import Twist, TwistStamped
from nav_msgs.msg import Odometry
from sensor_msgs.msg import JointState

from s1_ros2 import duss, simulation
from s1_ros2.bridge import Driver
from s1_ros2.diagnostics import Watchdog

S1 = Path(__file__).resolve().parents[3]


def mecanum(name):
    return float(re.search(rf'{name} = ([\d.]+);', (S1/'mecanum.hpp').read_text()).group(1))


class Limits(TestCase):
    """Without ROS: the bus side of the simulated firmware."""
    def requests(self, *payloads, receiver=duss.CHASSIS, group=0x3f, op=0x20):
        fake = SimpleNamespace(requests=deque((time.monotonic(), receiver, group, op, p) for p in payloads),
                               robot=simulation.Simulation(), watchdog=Watchdog('test'),
                               logger=Mock(), text=Mock())
        fake.get_logger = lambda: fake.logger
        fake.apply_request = lambda *args: Driver.apply_request(fake, *args)
        Driver.apply_requests(fake)
        return fake

    @staticmethod
    def wheels(*rates):
        """The payload of subscription.hpp wheel_output: FR, -FL, -RL, RR in whole RPM."""
        fl, fr, rl, rr = rates
        return struct.pack('<4h', *(round(v*30/math.pi) for v in (fr, -fl, -rl, rr)))

    def test_robot_limit(self):
        self.assertEqual(simulation.WHEEL_OUTPUT_RAD_S, mecanum('drive_wheel_rad_s'))
        self.assertEqual(mecanum('drive_speed_mps'), 1.5)
        self.assertAlmostEqual(mecanum('drive_yaw_rad_s'), math.pi/2)
        peak = simulation.WHEEL_OUTPUT_RAD_S
        fake = self.requests(self.wheels(peak, -peak, peak, -peak))
        self.assertEqual(fake.robot._rates, tuple(duss.wheel_rates(self.wheels(peak, -peak, peak, -peak))))
        fake.logger.warning.assert_not_called()

    def test_rejected_is_a_stop(self):
        moving = self.wheels(2, 2, 2, 2)
        for bad in (struct.pack('<4h', 600, 0, 0, 0), b'\1\2'):  # Above 49 rad/s, and malformed.
            with self.subTest(payload=bad):
                fake = self.requests(moving, bad)
                self.assertEqual(fake.robot._rates, simulation._IDLE)
                fake.logger.warning.assert_called_once()
        fake = self.requests(b'\0', receiver=duss.GIMBAL, group=0x04, op=0x0c)
        fake.logger.warning.assert_called_once()
        fake = self.requests(struct.pack('<IHBBBBxH2x', 99, 0, 0x71, 1, 2, 3, 0), receiver=duss.SENSORS, op=0x33)
        fake.logger.warning.assert_called_once()

    def test_sdk_wheels_limit(self):
        sim = simulation.Simulation()
        with self.assertRaises(ValueError):
            sim.apply('wheels', rad_s=[4.1, 0, 0, 0])


class Router:
    def __init__(self):
        prefix = subprocess.check_output(['ros2', 'pkg', 'prefix', 'rmw_zenoh_cpp'], text=True).strip()
        port = os.environ['S1_ROS_PORT']
        self.process = subprocess.Popen([prefix+'/lib/rmw_zenoh_cpp/rmw_zenohd'], stdout=subprocess.DEVNULL,
            env=dict(os.environ, ZENOH_CONFIG_OVERRIDE=f'listen/endpoints=["tcp/127.0.0.1:{port}"]'))

    def close(self):
        self.process.terminate()
        self.process.wait()


class Drive(TestCase):
    """The launched SIM at the maximums of cmd_vel and local/follow_rates."""
    @classmethod
    def setUpClass(cls):
        router = Router()
        cls.addClassCleanup(router.close)
        rclpy.init()
        cls.addClassCleanup(rclpy.try_shutdown)
        cls.ns = 'drive_'+uuid.uuid4().hex[:8]
        cls.node = rclpy.create_node('drive', namespace=cls.ns)
        cls.addClassCleanup(cls.node.destroy_node)
        cls.launch = subprocess.Popen(['ros2', 'launch', 's1_ros2', 's1.launch.py', 'router:=false', 'namespace:='+cls.ns],
                                      start_new_session=True, env=dict(os.environ, S1_SIM_LENS='pinhole'))

        def stop():
            cls.launch.send_signal(signal.SIGINT)
            cls.launch.wait(timeout=20)
        cls.addClassCleanup(stop)
        cls.odom, cls.joints = deque(maxlen=400), deque(maxlen=400)
        cls.node.create_subscription(Odometry, 'odom', lambda m: cls.odom.append(m), 50)
        cls.node.create_subscription(JointState, 'joint_states', lambda m: cls.joints.append(m), 50)
        cls.velocity = cls.node.create_publisher(Twist, 'cmd_vel', 1)
        cls.follow = cls.node.create_publisher(TwistStamped, 'local/follow_rates', 1)
        if not cls.wait(lambda: cls.odom and cls.joints and cls.velocity.get_subscription_count()
                        and cls.follow.get_subscription_count(), 30):
            raise AssertionError('the SIM did not start')

    @classmethod
    def wait(cls, done, timeout):
        end = time.monotonic()+timeout
        while not done():
            if time.monotonic() > end:
                return False
            rclpy.spin_once(cls.node, timeout_sec=.02)
        return True

    def alive(self):
        self.assertIsNone(self.launch.poll())
        nodes = self.node.get_node_names_and_namespaces()
        self.assertIn(('robomaster_driver', '/'+self.ns), nodes)
        self.odom.clear()
        self.assertTrue(self.wait(lambda: len(self.odom) > 10, 3), 'odom stopped')

    def drive(self, publish, seconds=1.):
        """Send at 20 Hz, then stop. Return the largest planar speed and yaw rate, and the moved gimbal."""
        self.odom.clear()
        self.joints.clear()
        self.wait(lambda: self.joints, 2)
        start = self.joints[-1].position[4:6]
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            publish()
            self.wait(lambda: False, .05)
        self.velocity.publish(Twist())
        twists = [m.twist.twist for m in self.odom]
        gimbal = [abs(a-b) for a, b in zip(self.joints[-1].position[4:6], start)]
        self.wait(lambda: False, .5)
        return (max(math.hypot(t.linear.x, t.linear.y) for t in twists), max(abs(t.angular.z) for t in twists), gimbal)

    def test_cmd_vel(self):
        for x, y in ((1.5, 0.), (1.5/math.sqrt(2), 1.5/math.sqrt(2))):  # The second needs 48.7 rad/s.
            with self.subTest(x=x, y=y):
                msg = Twist()
                msg.linear.x, msg.linear.y, msg.angular.z = x, y, math.pi/2
                speed, turn, _ = self.drive(lambda: self.velocity.publish(msg))
                self.alive()
                self.assertGreater(speed, .3)
                self.assertGreater(turn, .3)

    def test_follow_rates(self):
        msg = TwistStamped()
        msg.twist.linear.x = 1.5
        msg.twist.angular.x = math.pi/2   # chassis
        msg.twist.angular.z = math.pi/2   # gimbal yaw
        msg.twist.angular.y = -math.pi/2  # gimbal pitch

        def publish():
            msg.header.stamp = self.node.get_clock().now().to_msg()  # wall clock, as follow_rates.hpp expects
            self.follow.publish(msg)
        speed, turn, gimbal = self.drive(publish)
        self.alive()
        self.assertGreater(speed, .3)
        self.assertGreater(turn, .3)
        self.assertGreater(min(gimbal), .2, gimbal)
