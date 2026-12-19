"""Small helpers behind the S1 CLI messages and cleanups.

- cli_guard.build_failed: a failed build ends with one Japanese line, not a Python CalledProcessError.
- batch.limit_text / for_output: the wheel-limit message names the model's real drive output.
- sim_graph: `s1|duck topic|node list --sim` hide the other robot's entries.
- build_caches.native_folder: only folders that hold nothing but Native build folders are removed.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SDK/'tools'), str(SDK/'sim/learning/s1')]

import batch  # noqa: E402
import build_caches  # noqa: E402
import cli_guard  # noqa: E402


class BuildFailedTest(unittest.TestCase):
    def test_one_japanese_line(self):
        text = cli_guard.build_failed('myapp', 'SIM 用', 2)
        self.assertIn('myapp（SIM 用）のビルドに失敗しました（終了コード 2）', text)
        self.assertNotIn('\n', text)
        self.assertNotIn('Command', text)


class WheelLimitTest(unittest.TestCase):
    def test_names_output(self):
        error = ValueError(batch.limit_text(5.5))
        self.assertIn('velocity か cmd_vel', str(error))
        for output in ('velocity', 'cmd_vel'):
            text = str(batch.for_output(error, output))
            self.assertIn(f'出力 {output} は', text)
            self.assertIn('最大 5.50 rad/s', text)
            self.assertNotIn('wheel_rates', text)
        self.assertIn('出力 wheel_rates の各車輪', str(batch.for_output(error, 'wheel_rates')))

    def test_other_errors_unchanged(self):
        error = ValueError('something else')
        self.assertIs(batch.for_output(error, 'velocity'), error)
        self.assertIs(batch.for_output(ValueError(batch.limit_text(5.)), None).__class__, ValueError)


class SimGraphTest(unittest.TestCase):
    def filter(self, robot, kind, lines):
        result = subprocess.run([sys.executable, '-B', str(SDK/'tools/sim_graph.py'), robot, kind],
                                input=''.join(f'{line}\n' for line in lines), capture_output=True, text=True, check=True)
        return result.stdout.split(), result.stderr

    def test_s1_hides_microduck(self):
        shown, note = self.filter('s1', 'topic', ['/sim/odom', '/sim/microduck/joint_states', '/sim/local/my_imu'])
        self.assertEqual(shown, ['/sim/odom', '/sim/local/my_imu'])
        self.assertIn('1 件', note)
        shown, _ = self.filter('s1', 'node', ['/sim/s1_driver', '/sim/microduck_lwrcl_observer'])
        self.assertEqual(shown, ['/sim/s1_driver'])

    def test_microduck_hides_s1(self):
        shown, note = self.filter('microduck', 'topic', ['/sim/camera/image_color', '/sim/tf', '/sim/microduck/imu'])
        self.assertEqual(shown, ['/sim/tf', '/sim/microduck/imu'])
        self.assertIn('S1', note)

    def test_nothing_hidden_no_note(self):
        shown, note = self.filter('s1', 'topic', ['/sim/odom'])
        self.assertEqual((shown, note), (['/sim/odom'], ''))


class NativeFolderTest(unittest.TestCase):
    def setUp(self):
        self.art = Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, self.art)

    def test_only_build_folders(self):
        folder = self.art/'bin/native/s1/proj-node'
        (folder/'sil/build.Ab3dE5gH').mkdir(parents=True)
        (folder/'android/build.12345678').mkdir(parents=True)
        self.assertEqual(build_caches.native_folder(self.art, 's1', 'proj-node'), folder)
        self.assertIsNone(build_caches.native_folder(self.art, 's1', 'missing'))

    def test_foreign_content_kept(self):
        folder = self.art/'bin/native/s1/other'
        (folder/'sil/build.Ab3dE5gH').mkdir(parents=True)
        (folder/'notes.txt').write_text('mine')
        self.assertIsNone(build_caches.native_folder(self.art, 's1', 'other'))

    def test_human_size(self):
        self.assertTrue(build_caches.human(3*1024**3).startswith('3'))


if __name__ == '__main__':
    unittest.main()
