"""Motion of resident apps (sdk/robot/s1/motion_source.hpp): the S1 Launcher gives a resident app a marked Zenoh id
(sdk/tools/robot_units.py resident_id), and the hardware node takes its motion while no session
drives and no stop is latched. Every other publisher needs the bench lease. Apps of a session keep an ordinary id."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
import robot_units  # noqa: E402

HEADER = (SDK/'robot/s1/motion_source.hpp').read_text()
CONTROLS = (SDK/'robot/s1/onboard/controls.hpp').read_text()


class ResidentId(unittest.TestCase):
    def test_marker_in_the_lowest_bytes(self):
        for _ in range(200):
            text = robot_units.resident_id()
            self.assertRegex(text, '^[1-9a-f][0-9a-f]{31}$')  # Zenoh refuses a leading zero
            # Zenoh reads the id as one hex number: byte 0 is the last two digits.
            self.assertEqual(bytes(reversed(bytes.fromhex(text)))[:4], robot_units.RESIDENT_MARKER)
        self.assertNotEqual(robot_units.resident_id(), robot_units.resident_id())

    def test_same_marker_as_the_header(self):
        values = re.search(r'resident_marker\[4\]=\{([^}]*)\}', HEADER)[1]
        self.assertEqual(bytes(int(v, 16) for v in values.split(',')), robot_units.RESIDENT_MARKER)

    def test_zenoh_keeps_the_id(self):
        try:
            import zenoh
        except ImportError:
            self.skipTest('zenoh (Python) is not installed')
        text = robot_units.resident_id()
        config = zenoh.Config()
        config.insert_json5('id', '"%s"' % text)
        for key in ('scouting/multicast/enabled', 'scouting/gossip/enabled'):
            config.insert_json5(key, 'false')
        session = zenoh.open(config)
        try:
            self.assertEqual(str(session.info.zid()), text)
        finally:
            session.close()

    def test_added_to_an_existing_override(self):
        env = robot_units.resident_env({'ZENOH_CONFIG_OVERRIDE': 'mode="peer"', 'A': '1'})
        self.assertRegex(env['ZENOH_CONFIG_OVERRIDE'], r'^mode="peer";id="[0-9a-f]{32}"$')
        self.assertEqual(env['A'], '1')
        self.assertRegex(robot_units.resident_env({})['ZENOH_CONFIG_OVERRIDE'], r'^id="[0-9a-f]{32}"$')


class Launch(unittest.TestCase):
    """start() (resident) gives the marked id; once() (a session, S1_ONESHOT=1) does not."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'app'
        self.folder.mkdir()

    def launched(self, call):
        seen = {}

        class Child:
            pid, returncode = 4242, 0

            def __init__(self, args, env, **kwargs):
                seen.update(env)

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

        runtime = lambda folder: {'S1_NAMESPACE': '/sim'}  # noqa: E731  as the shared SIM passes it
        with mock.patch.object(robot_units.subprocess, 'Popen', Child), \
             mock.patch.object(robot_units, 'executable', return_value='/bin/true'), \
             mock.patch.object(robot_units, 'identity', return_value='1'), \
             mock.patch.object(robot_units.time, 'sleep'):
            try:
                call(runtime)
            except Exception:
                pass
        return seen

    def test_resident(self):
        env = self.launched(lambda runtime: robot_units.start(str(self.folder), [], None, runtime))
        override = env.get('ZENOH_CONFIG_OVERRIDE', '')
        self.assertRegex(override, r'id="[0-9a-f]{32}"')
        text = re.search(r'id="([0-9a-f]{32})"', override)[1]
        self.assertEqual(bytes(reversed(bytes.fromhex(text)))[:4], robot_units.RESIDENT_MARKER)

    def test_session_app(self):
        source = Path(robot_units.__file__).read_text()
        once = source[source.index('def once('):source.index('\ndef reply(')]
        self.assertIn("env['S1_ONESHOT'] = '1'", once)
        self.assertNotIn('resident_env', once)
        self.assertNotIn('resident_id', once)


class HardwareNode(unittest.TestCase):
    def test_every_motion_subscription_checks_the_publisher(self):
        for topic in ('cmd_vel', 'local/follow_rates', 'sdk/cmd_wheels', 'cmd_gimbal'):
            start = CONTROLS.index(f'("{topic}",1,')
            body = CONTROLS[start:CONTROLS.index('});', start)]
            self.assertIn('const rclcpp::MessageInfo& info', body, topic)
            self.assertRegex(body, r'\{\s*if\(refused\(info\)\) return;', topic)
        # The LED is not motion: resident apps keep it.
        start = CONTROLS.index('("leds/color",1,')
        self.assertNotIn('refused(', CONTROLS[start:CONTROLS.index('});', start)])

    @unittest.skipUnless(shutil.which('docker') and subprocess.run(
        ['docker', 'image', 'inspect', 'robot-dev-lwrcl-native:local'], capture_output=True).returncode == 0,
        'the robot-dev-lwrcl-native:local image is not available')
    def test_over_zenoh(self):
        subprocess.run(['bash', SDK/'tests/motion_source/run.sh'], check=True, env=dict(os.environ))


if __name__ == '__main__':
    unittest.main()
