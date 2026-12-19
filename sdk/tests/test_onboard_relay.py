"""Validate allowlist generation without starting any transport."""
from pathlib import Path
import runpy
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
build = runpy.run_path(str(HERE.parent/'robot/relay/build'))
generate = build['generate']
EXAMPLE = (HERE/'onboard_relay/io.yaml').read_text()
PORTS = EXAMPLE.split('relay:')[0]


class RelayTest(unittest.TestCase):
    def render(self, text, robot='s1'):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'io.yaml'
            path.write_text(text)
            return generate(path, robot)

    def test_explicit_routes(self):
        header, libs = self.render(EXAMPLE)
        self.assertIn('native_to_zenoh<std_msgs::msg::String>(ns + "/peer/first", rclcpp::QoS(4).reliable())', header)
        self.assertIn('zenoh_to_native<sensor_msgs::msg::Imu, Sensor::imu>(ns + "/imu", rclcpp::QoS(1).best_effort())', header)
        self.assertNotIn('ignored', header)
        self.assertIn('std_msgs', libs)

    def test_follow(self):
        # The relay of the drive version of the ball-follow plan node (sdk/tools/ball_pair.py io_yaml)
        header, libs = self.render("""robot: s1
inputs: {joints: /joint_states}
outputs: {led_color: /leds/color, follow_rates: /local/follow_rates}
relay: {zenoh_to_native: [joints], native_to_zenoh: [led_color, follow_rates]}
""")
        self.assertIn('#define ROBOT_FOLLOW 1', header)
        self.assertIn('relay.template follow<geometry_msgs::msg::TwistStamped>(ns)', header)
        self.assertNotIn('ns + "/local/follow_rates"', header)
        self.assertIn('robomaster_msgs/msg/gimbal_command.hpp', header)

    def test_raw_image(self):
        spec = """robot: s1
inputs: {camera_gray: /camera/image_gray}
outputs: {}
relay: {zenoh_to_native: [camera_gray]}
"""
        header, libs = self.render(spec)
        self.assertIn('raw_image<sensor_msgs::msg::Image>', header)
        self.assertIn('sensor_msgs', libs)
        compact = spec.replace('camera_gray', 'camera_patches').replace('image_gray', 'patches')
        self.assertIn('/camera/patches', self.render(compact)[0])
        app = build["app_io"]
        selected, _, timers = app.parse_all(HERE/"raw_vision/io.yaml")
        node = app.node_header(selected, timers)[0]
        for name in ("camera_gray", "camera_patches", "camera_small"):
            self.assertIn(f"if (on_{name}_) on_{name}_(*msg);", node)
        with self.assertRaises(ValueError):
            self.render(spec + 'relay_auth: hmac-sha256')
        with self.assertRaises(ValueError):
            self.render(spec.replace('/camera/image_gray', '/other'))

    def test_app_qos(self):
        app = build['app_io']
        selected, _, timers = app.parse_all(HERE/'onboard_relay/io.yaml')
        header = app.node_header(selected, timers)[0]
        self.assertIn('"imu", rclcpp::QoS(1).best_effort()', header)
        self.assertIn('"peer/first", rclcpp::QoS(4).reliable()', header)
        for invalid in ('{depth: 33}', '{depth: 0}', '{depth: true}', '{depth: 2.5}',
                        '{reliability: bogus}', '{other: 1}', '{}', '[]'):
            with self.subTest(qos=invalid), self.assertRaises(ValueError):
                self.render(EXAMPLE.replace('{depth: 4, reliability: reliable}', invalid))
        with self.assertRaises(ValueError):
            self.render(EXAMPLE.replace('raw: {depth:', 'unknown: {depth:'))

    def test_runtime(self):
        app = build['app_io']
        plain, _ = self.render(EXAMPLE)
        self.assertNotIn('ROBOT_IPC_GROUP', plain)
        grouped, _ = self.render(EXAMPLE + 'runtime: {ipc_group: ball-pair}\n')
        self.assertEqual(grouped.replace('#define ROBOT_IPC_GROUP "ball-pair"\n', ''), plain)

        def cmake(text):
            path = self.write(text)
            selected, _, timers = app.parse_all(path)
            return app._app_files(path.parent, selected, None, timers, False, 's1', app.TEMPLATE, None, None,
                                  None)[0]['signals.cmake']
        before = cmake(EXAMPLE)
        self.assertNotIn('ROBOT_IPC_GROUP', before)
        after = cmake(EXAMPLE + 'runtime: {ipc_group: ball-pair}\n')
        self.assertTrue(after.startswith(before) and after.endswith('set(ROBOT_IPC_GROUP ball-pair)\n'))
        for invalid in ('{}', 'pair', '{cpu_profile: vision}', '{ipc_group: Pair}', '{ipc_group: ../x}',
                        '{ipc_group: 1}', '{ipc_group: ""}', '{ipc_group: ' + 'a'*33 + '}',
                        '{ipc_group: pair, other: 1}'):
            with self.subTest(runtime=invalid), self.assertRaisesRegex(ValueError, 'runtime'):
                self.render(EXAMPLE + 'runtime: ' + invalid + '\n')
        # An app that talks only to its group needs no relay. The camera reaches the group directly.
        direct = 'robot: s1\ninputs: {camera_yuy2: /camera/image_yuy2}\noutputs: {}\nruntime: {ipc_group: pair}\n'
        self.assertEqual(app.parse_all(self.write(direct))[0].runtime, {'ipc_group': 'pair'})
        with self.assertRaisesRegex(ValueError, 'relay.zenoh_to_native から外して'):
            app.parse_all(self.write(direct + 'relay: {zenoh_to_native: [camera_yuy2]}\n'))
        # Without a group the io.yaml is still valid (Zenoh gets the frame directly); gray needs a relay.
        self.assertIn('camera_yuy2', app.parse_all(self.write(direct.replace('runtime: {ipc_group: pair}\n', '')))[0])
        with self.assertRaisesRegex(ValueError, r'relay: \{zenoh_to_native: \[camera_gray\]\}'):
            app.parse_all(self.write(direct.replace('camera_yuy2: /camera/image_yuy2', 'camera_gray: /camera/image_gray')))
        with self.assertRaisesRegex(ValueError, 'runtime'):
            path = HERE.parent/'policy/duck_app/examples/goal/io.yaml'
            self.render(path.read_text() + '\nrelay: {native_to_zenoh: [odom]}\nruntime: {ipc_group: pair}\n', 'microduck')

    def write(self, text):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, folder)
        (folder/'io.yaml').write_text(text)
        return folder/'io.yaml'

    def test_deny_untrusted_commands(self):
        for robot, folder, sensor, timeout in [('s1', 's1_app', 'pose', 200), ('microduck', 'duck_app', 'odom', 300)]:
            text = (HERE.parent/f'policy/{folder}/examples/goal/io.yaml').read_text()
            for name in ('velocity', 'target'):
                with self.subTest(robot=robot, name=name), self.assertRaisesRegex(ValueError, 'zenoh_to_native'):
                    self.render(text + '\nrelay: {zenoh_to_native: [' + name + ']}', robot)
            sensor_input = text + '\nrelay: {zenoh_to_native: [' + sensor + ']}'
            self.render(sensor_input, robot)
            with self.assertRaisesRegex(ValueError, 'timeout_ms'):
                self.render(sensor_input.replace(f'{sensor}: {timeout}', f'{sensor}: 6000'), robot)
        with self.assertRaisesRegex(ValueError, 'zenoh_to_native'):
            self.render(EXAMPLE.replace('imu: /imu', 'imu: /cmd_vel'))

    def test_model_project(self):
        path = HERE.parent/'policy/duck_app/examples/goal/io.yaml'
        header, libs = self.render(path.read_text() + '\nrelay: {native_to_zenoh: [odom]}', 'microduck')
        self.assertIn('DUCK_NAMESPACE', header)
        self.assertIn('nav_msgs::msg::Odometry', header)
        self.assertNotIn('cmd_vel', header)
        self.assertIn('geometry_msgs', libs)

    def test_reject_invalid(self):
        for spec in ['', 'relay: {}', 'relay: null', 'relay: {both: [raw]}',
                     'relay: {native_to_zenoh: raw}', 'relay: {native_to_zenoh: []}',
                     'relay: {native_to_zenoh: [unknown]}', 'relay: {native_to_zenoh: [raw, raw]}',
                     'relay: {native_to_zenoh: [raw], zenoh_to_native: [raw]}',
                     'relay: {native_to_zenoh: [raw], native_to_zenoh: [display]}']:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.render(PORTS + spec)
        for invalid in ['/peer/first', '/peer/*', '/sim/peer', '/**']:
            with self.subTest(topic=invalid), self.assertRaises(ValueError):
                self.render(EXAMPLE.replace('/imu', invalid))
        with self.assertRaises(ValueError):
            self.render(EXAMPLE.replace('raw', 'camera'))

    def test_bridge_gate(self):
        import subprocess
        path = HERE.parent/'policy/duck_app/examples/goal/io.yaml'
        header, _ = self.render(path.read_text() + '\nrelay: {native_to_zenoh: [velocity, head, mouth]}', 'microduck')
        self.assertEqual(header.count('observe_bridge<'), 1)
        self.assertEqual(header.count('Motion::auxiliary'), 2)
        self.assertIn('Motion::velocity', header)
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp)/'gate'
            subprocess.run(['c++', '-std=c++17', '-I', HERE.parent/'robot/relay', '-x', 'c++', '-', '-o', program],
                           check=True, text=True, input=r'''
#include "guard.hpp"
#include <cassert>
int main() {
    MotionGate gate;
    auto t = Monotonic::now();
    auto clear = R"({"motion_blocked":null,"bridge":{"connected":true,"port":1}})";
    assert(!gate.allow(t, 8, 6));
    gate.status(clear, t);
    assert(gate.allow(t, 8, 6));
    assert(!gate.allow(t, 8, 9));
    assert(!gate.allow(t, 100000003, 2));
    assert(!gate.allow(t + std::chrono::milliseconds(300), 8, 6));
    gate.status(R"({"motion_blocked":"hold_off","bridge":{"connected":true,"port":1}})", t);
    assert(!gate.allow(t, 8, 6));
    gate.status(clear, t);
    gate.status("{}", t);
    assert(!gate.allow(t, 8, 6));
}''')
            subprocess.run([program], check=True)

    def test_auth_requires_sensor_and_supported_device(self):
        header, libs = self.render(EXAMPLE+'\nrelay_auth: hmac-sha256\n')
        self.assertIn('authenticated<sensor_msgs::msg::Imu', header)
        self.assertNotIn('zenoh_to_native<', header)
        self.assertIn('ROBOT_AUTH_REQUIRED ON', libs)
        for spec in (EXAMPLE+'\nrelay_auth: disabled', PORTS+'relay_auth: hmac-sha256',
                     PORTS+'relay: {native_to_zenoh: [raw]}\nrelay_auth: hmac-sha256'):
            with self.assertRaisesRegex(ValueError, 'relay_auth'):
                self.render(spec)
