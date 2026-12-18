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
        header, libs = self.render((HERE.parent/'examples/s1-ball-follow/motion.yaml').read_text())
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
