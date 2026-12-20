import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import robot_config as cfg


class ConfigUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = patch.object(cfg, 'WORK', Path(tmp.name))
        work.start()
        self.addCleanup(work.stop)

    def command(self, robot, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cfg.main(robot, args)

    def test_empty_key_preserves_settings(self):
        for robot in ('s1', 'duck'):
            with self.subTest(robot=robot):
                self.command(robot, 'set', 'sim.live', 'true')
                with self.assertRaises(SystemExit) as error:
                    self.command(robot, 'reset', '')
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(cfg.read(robot), {'sim.live': True})

    def test_reset_one_and_recover_invalid_file(self):
        self.command('s1', 'set', 'sim.live', 'true')
        self.command('s1', 'set', 'train.seed', '0')
        self.command('s1', 'reset', 'sim.live')
        self.assertEqual(cfg.read('s1'), {'train.seed': 0})
        cfg.path('s1').write_text('{')
        self.command('s1', 'reset')
        self.assertEqual(cfg.read('s1'), {})

    def test_failed_update_removes_temporary_file(self):
        self.command('duck', 'set', 'train.seed', '1')
        folder = cfg.path('duck').parent
        before = set(folder.iterdir())
        for operation in ('json.dump', 'os.replace'):
            with self.subTest(operation=operation), patch(operation, side_effect=OSError('失敗')):
                with self.assertRaisesRegex(OSError, '失敗'):
                    self.command('duck', 'set', 'train.seed', '2')
                self.assertEqual(set(folder.iterdir()), before)
                self.assertEqual(cfg.read('duck'), {'train.seed': 1})
