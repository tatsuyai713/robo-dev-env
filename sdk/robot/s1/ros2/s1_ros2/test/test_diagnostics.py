"""Exercise S1 telemetry without a running router, a device or a ROS node."""
from math import tau
from unittest import TestCase
from unittest.mock import Mock, patch

from builtin_interfaces.msg import Time
from diagnostic_msgs.msg import DiagnosticStatus

from s1_ros2.diagnostics import Diagnostics, Watchdog
from s1_ros2.telemetry import Telemetry


def fake_node():
    node = Mock()
    node.tf_frame.side_effect = lambda name: 's1/'+name
    node.get_fully_qualified_name.return_value = '/s1/driver'
    node.create_publisher.side_effect = lambda *args: Mock()
    node.get_clock().now().to_msg.return_value = Time(sec=8)
    node.pending, node.inbox, node.sim = {}, [], False
    node.watchdog = Watchdog('bench')
    return node


class TestWatchdog(TestCase):
    def test_stale_and_recovery(self):
        watch = Watchdog('bench')
        status = watch.status(10, 'S1')
        self.assertEqual(status.level, DiagnosticStatus.STALE)
        self.assertEqual(status.message, 'waiting_for_motion')
        self.assertFalse(watch.arm(10))
        self.assertEqual(watch.trips, 1)
        watch.last_motion = 10
        self.assertTrue(watch.arm(10.01))
        self.assertFalse(watch.expired(10.14))
        self.assertTrue(watch.expired(10.151))
        self.assertEqual(watch.last_trip, 'stale_motion')
        self.assertFalse(watch.expired(10.4))
        self.assertEqual(watch.trips, 2)
        self.assertTrue(watch.online(10.49))
        self.assertFalse(watch.online(10.50))
        watch.last_motion = 11
        self.assertEqual(watch.status(11, 'S1').level, DiagnosticStatus.WARN)
        self.assertTrue(watch.arm(11))
        self.assertEqual(watch.status(11, 'S1').level, DiagnosticStatus.OK)

    def test_command_timeout(self):
        for mode in ('simulation', 'preview', 'bench'):
            with self.subTest(mode=mode):
                watch = Watchdog(mode)
                watch.last_motion = 30
                self.assertTrue(watch.arm(30))
                watch.last_motion = 30.17
                self.assertFalse(watch.expired(30.179))
                self.assertTrue(watch.expired(30.181))
                self.assertFalse(watch.expired(30.182))
                self.assertEqual(watch.trips, 1)
                self.assertEqual(watch.status(30.182, 'S1').message, 'command_timeout')

    def test_stale_diagnostic_array(self):
        node = fake_node()
        diagnostics = Diagnostics(node)
        diagnostics.last_buttons = node.watchdog.last_motion = 2.
        diagnostics.publish(node, 2.)
        diagnostics.publish(node, 2.01)
        diagnostics.all.publish.assert_called_once()
        healthy = diagnostics.all.publish.call_args.args[0]
        self.assertTrue(all(s.level == DiagnosticStatus.OK for s in healthy.status))
        diagnostics.publish(node, 4.)
        stale = diagnostics.all.publish.call_args.args[0]
        self.assertTrue(all(s.level == DiagnosticStatus.STALE for s in stale.status))
        self.assertEqual([stale.status[0]], diagnostics.watchdog.publish.call_args.args[0].status)
        self.assertEqual(stale.header.stamp.sec, 8)


class TestTypedTelemetry(TestCase):
    def setUp(self):
        with patch('s1_ros2.telemetry.TransformBroadcaster'):
            self.telemetry = Telemetry(fake_node())
        self.stamp = Time(sec=7)

    def test_motion_order_signs_and_chassis(self):
        value = {'chassis_valid': True, 'status_raw': 0x42,
                 'esc': {'angle_raw': [8192,16384,0,4096], 'speed_raw':[60,-120,180,-240]}}
        self.telemetry.handle('sensors/motion', {'value':value,'mono_ns':123}, self.stamp)
        wheels = self.telemetry.wheels.publish.call_args.args[0]
        self.assertEqual(wheels.header.stamp, self.stamp)
        self.assertEqual(wheels.name[0], 'front_left_wheel_joint')
        self.assertAlmostEqual(wheels.position[0], -tau/2)
        self.assertAlmostEqual(wheels.position[1], tau/4)
        for actual, expected in zip(wheels.velocity, (2,1,-3,-4)):
            self.assertAlmostEqual(actual, tau*expected)
        speeds = self.telemetry.speeds.publish.call_args.args[0]
        self.assertAlmostEqual(speeds.front_left, tau*.1)
        self.assertAlmostEqual(speeds.rear_right, -tau*.2)
        self.assertEqual(self.telemetry.flags.publish.call_args.args[0].data, 0x42)
        status = self.telemetry.chassis.publish.call_args.args[0]
        self.assertTrue(status.up_hill and status.impact_x)
        self.assertFalse(status.is_static)

    def test_invalid_motion_not_published(self):
        value = {'chassis_valid': False, 'status_raw': 0,
                 'esc': {'angle_raw':[0]*4,'speed_raw':[0]*4}}
        self.telemetry.handle('sensors/motion', {'value':value}, self.stamp)
        self.telemetry.wheels.publish.assert_not_called()
        self.telemetry.flags.publish.assert_not_called()

    def test_buttons_absence_and_values(self):
        gpio = {'value':None, 'reason':'permission_denied'}
        inputs = {'comip-gpio-keys': gpio}
        self.assertEqual(self.telemetry.buttons(inputs,self.stamp), 'permission_denied')
        gpio.update(value={'9999999':True})
        self.assertEqual(self.telemetry.buttons(inputs,self.stamp), 'invalid_gpio')
        self.telemetry.keys.publish.assert_not_called()
        gpio.update(value={'264':True,'265':False})
        self.assertIsNone(self.telemetry.buttons(inputs,self.stamp))
        msg = self.telemetry.keys.publish.call_args.args[0]
        self.assertEqual(list(msg.buttons[263:]), [-1,1,0])
        self.assertEqual(msg.header.frame_id, 's1/base_link')


class TestPackageGraph(TestCase):
    def test_unique_links(self):
        from s1_sensors.package_graph import links
        node = Mock()
        node.get_subscriber_names_and_types_by_node.return_value = [
            ('/sim/a', ['T']), ('/sim/b', ['T']), ('/sim/clock', ['Time'])]
        node.get_publisher_names_and_types_by_node.return_value = [
            ('/sim/c', ['T']), ('/sim/diagnostics', ['DiagnosticArray'])]
        peer = Mock(node_namespace='/sim', node_name='peer', topic_type='T')
        node.get_publishers_info_by_topic.return_value = [
            peer, Mock(node_namespace='/sim', node_name='self', topic_type='T'),
            Mock(node_namespace='/sim', node_name='wrong_type', topic_type='Other')]
        node.get_subscriptions_info_by_topic.return_value = [
            peer, Mock(node_namespace='/', node_name='recorder', topic_type='T')]
        sources, sinks = links(node, 'self', '/sim')
        self.assertEqual(sources, {'/sim/peer'})
        self.assertEqual(sources | sinks, {'/sim/peer', '/recorder'})
        self.assertEqual(node.get_publishers_info_by_topic.call_count, 2)
        node.get_subscriptions_info_by_topic.assert_called_once_with('/sim/c')

    def test_watchdog_during_sim_pause(self):
        from s1_sensors.package_graph import PackageGraph
        node = fake_node()
        node.context.ok.return_value = False
        node.get_node_names_and_namespaces.return_value = []
        health = PackageGraph(node, (), monitor_frames=True, monitor_output=True)
        self.addCleanup(health.close)
        with patch('s1_sensors.package_graph.time.monotonic', return_value=42):
            health.received()
            health.sent()
            self.assertEqual(health.sample().status[0].level, DiagnosticStatus.OK)
        with patch('s1_sensors.package_graph.time.monotonic', return_value=43):
            health.received()
            self.assertEqual(health.sample().status[0].level, DiagnosticStatus.STALE)
            health.sent()
            self.assertEqual(health.sample().status[0].level, DiagnosticStatus.OK)
