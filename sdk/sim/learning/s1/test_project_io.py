import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import project_io


class ProjectIOTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.io = self.root/'io.yaml'
        self.example = project_io.DEFAULT.read_text()

    def test_invalid_contract(self):
        for source in ('', 'inputs: []', 'inputs: [', self.example.replace('/odom', '/rl/goal'),
                       self.example.replace('/odom', '/sim/odom'),
                       self.example.replace('/odom', 'relative'),
                       self.example.replace('Odometry', 'Point'),
                       self.example.replace('linear.x, linear.y', 'linear.y, linear.x'),
                       self.example.replace('s1_goal_mlp_v1', 'unknown')):
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.io.write_text(source)
                project_io.bindings(self.io)

    def test_export(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy is required to export weights")
        np.save(self.root/'policy.npy', np.zeros(32, dtype=np.float32))
        digest = hashlib.sha256((self.root/'policy.npy').read_bytes()).hexdigest()
        (self.root/'manifest.json').write_text(json.dumps(dict(version=1, sha256=digest)))
        self.io.write_text(self.example.replace('/rl/', '/custom/'))
        tool = project_io.TEMPLATE.parents[1]/'tools/s1-export-app'
        for name, prefix, options in [('legacy', '/rl/', []), ('custom', '/custom/', ['--io', self.io])]:
            dest = self.root/name
            dest.mkdir()
            subprocess.run([sys.executable, '-B', tool, self.root, dest, *options], check=True)
            topics = project_io.verify(dest)
            self.assertEqual(topics['target'], prefix+'goal')
            self.assertEqual(topics['velocity'], prefix+'cmd_vel')
            model = json.loads((dest/'model.json').read_text())
            self.assertEqual(model['postprocessing']['topic'], topics['velocity'])
            self.assertIn('RobotSDK::rclcpp', (dest/'CMakeLists.txt').read_text())
            self.assertIn('create_subscription<Odometry>', (dest/'main.cpp').read_text())
            self.assertIn('robot_io::velocity_relative', (dest/'main.cpp').read_text())
            self.assertEqual(list(dest.glob('*.cpp')), [dest/'main.cpp'])
            self.assertFalse((dest/'android.cmake').exists())
            self.assertIn('s1-zenoh', (dest/'CMakeLists.txt').read_text())
            self.assertTrue((dest/'run').stat().st_mode & 0o111)
            (dest/'io.hpp').write_text('')
            with self.assertRaises(ValueError):
                project_io.verify(dest)

    def test_commented_catalog(self):
        signals = project_io.signal_io
        for robot, catalog in signals.CATALOG.items():
            text = signals.template(robot)
            self.io.write_text(text)
            self.assertEqual(signals.read(self.io, robot)[1], {})
            if robot == 's1':
                self.io.write_text(signals.template(robot, legacy=True))
                self.assertEqual(project_io.bindings(self.io), project_io.bindings(project_io.DEFAULT))
            every = text.replace('\n  # ', '\n  ')
            sent = len(catalog['outputs'])
            if robot == 's1':
                # ball is in both lists: a node either sends it or receives it.
                head, tail = every.rsplit('\noutputs:', 1)
                every = head + '\noutputs:' + tail.replace('\n  ball:', '\n  # ball:', 1)
                sent -= 1
                # These camera signals reach an app through the on-robot relay only.
                every += '\nrelay:\n  zenoh_to_native: [camera_gray, camera_patches, camera_small]\n'
            self.io.write_text(every)
            selected = signals.read(self.io, robot)[1]
            self.assertEqual(set(selected), set(catalog['inputs']) | set(catalog['outputs']))
            files, adapters = signals.render(selected)
            self.assertEqual(files['signals.hpp'].count('create_subscription<'), len(catalog['inputs']))
            self.assertEqual(files['signals.hpp'].count('create_publisher<'), sent)
            if robot == 's1':
                self.assertEqual(adapters['state'][1], '/state')

    def test_select_imu_only(self):
        signals = project_io.signal_io
        for robot in signals.CATALOG:
            text = signals.template(robot).replace('  # imu:', '  imu:')
            self.io.write_text(text)
            selected = signals.read(self.io, robot)[1]
            self.assertEqual(list(selected), ['imu'])
            files, _ = signals.render(selected)
            self.assertIn('create_subscription<sensor_msgs::msg::Imu>', files['signals.hpp'])
            self.assertNotIn('>("/', files['signals.hpp'])
            self.io.write_text(text.replace('  imu: /', '  imu: /sim/'))
            with self.assertRaises(ValueError):
                signals.read(self.io, robot)
            self.assertNotIn('create_publisher', files['signals.hpp'])
            self.assertIn('sensor_msgs', files['signals.cmake'])
            self.io.write_text(text.replace('  imu:', '  imu: /duplicate\n  imu:'))
            with self.assertRaises(ValueError):
                signals.read(self.io, robot)

    def test_reject_unknown_and_mismatched_signals(self):
        signals = project_io.signal_io
        text = signals.template('microduck')
        for source in (text.replace('  # imu:', '  unknown:'),
                       text.replace('  # imu:', '  imu:').replace('/microduck/imu', 'relative'),
                       signals.template('s1')):
            self.io.write_text(source)
            with self.assertRaises(ValueError):
                signals.read(self.io, 'microduck')
