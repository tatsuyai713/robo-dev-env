"""Map ROS topics to gateway commands without a node or router."""
from math import inf, nan
from unittest import TestCase
from unittest.mock import Mock

from robomaster_msgs.msg import BlasterLED, WheelSpeeds
from std_msgs.msg import Empty

from s1_ros2.commands import Commands


class TestCommands(TestCase):
    def setUp(self):
        self.node = Mock()
        self.callbacks = {}

        def subscribe(message, topic, callback, depth):
            self.callbacks[topic] = (message, callback)
            return Mock()

        self.node.create_subscription.side_effect = subscribe
        self.send = Mock()
        Commands(self.node, self.send)

    def publish(self, topic, msg):
        message, callback = self.callbacks[topic]
        self.assertIsInstance(msg, message)
        callback(msg)
        return self.send.call_args

    def test_blaster_topics(self):
        call = self.publish('blaster_led', BlasterLED(brightness=.5))
        self.assertEqual(call.kwargs, dict(brightness=128, effect='on'))
        call = self.publish('blaster_led', BlasterLED(brightness=-1.))
        self.assertEqual(call.kwargs, dict(brightness=0, effect='off'))
        self.send.reset_mock()
        self.publish('blaster_led', BlasterLED(brightness=nan))
        self.send.assert_not_called()  # Rejected, and never a chassis or gimbal stop.
        call = self.publish('blaster/fire_ir', Empty())
        self.assertEqual((call.args, call.kwargs), (('fire',), dict(kind='ir', count=1)))
        call = self.publish('blaster/fire_gel', Empty())
        self.assertEqual((call.args, call.kwargs), (('fire',), dict(kind='gel', count=1)))

    def test_only_sim_commands(self):
        # The robot's own code receives its commands. See test_contract.py.
        self.assertFalse({'cmd_vel', 'sdk/cmd_wheels', 'leds/color', 'cmd_gimbal'} & self.callbacks.keys())

    def test_wheel_speeds(self):
        call = self.publish('cmd_wheels', WheelSpeeds(front_left=.1, front_right=.1, rear_left=.1, rear_right=.1))
        self.assertEqual(call.args, ('wheels',))
        self.assertAlmostEqual(call.kwargs['rad_s'][0], 2., places=5)
        for speed in (0., inf):
            self.assertEqual(self.publish('cmd_wheels', WheelSpeeds(front_left=speed)).args, ('stop',))
