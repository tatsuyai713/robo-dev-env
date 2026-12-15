"""Map gimbal and blaster ROS topics to gateway commands without a node or router."""
from math import nan, radians
from unittest import TestCase
from unittest.mock import Mock

from robomaster_msgs.msg import BlasterLED, GimbalCommand
from std_msgs.msg import Empty

from s1_ros2.commands import Commands


class TestTurretCommands(TestCase):
    def setUp(self):
        self.node = Mock()
        self.callbacks = {}

        def subscribe(message, topic, callback, depth, raw=False):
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

    def test_gimbal_speed_signs_and_limit(self):
        # ROS +yaw is CCW (left) and +pitch lowers the barrel; the SDK is the opposite.
        call = self.publish('cmd_gimbal', GimbalCommand(yaw_speed=radians(30), pitch_speed=radians(-10)))
        self.assertEqual(call.args, ('gimbal',))
        self.assertAlmostEqual(call.kwargs['yaw'], -30, places=4)
        self.assertAlmostEqual(call.kwargs['pitch'], 10, places=4)
        call = self.publish('cmd_gimbal', GimbalCommand(yaw_speed=radians(-360), pitch_speed=radians(90)))
        self.assertAlmostEqual(call.kwargs['yaw'], 180, places=3)
        self.assertAlmostEqual(call.kwargs['pitch'], -45, places=3)
        self.assertEqual(self.publish('cmd_gimbal', GimbalCommand()).args, ('gimbal_stop',))
        self.assertEqual(self.publish('cmd_gimbal', GimbalCommand(yaw_speed=nan)).args, ('gimbal_stop',))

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
