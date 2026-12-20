import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import s1_sim_units as sim


class SimReadyTest(unittest.TestCase):
    def test_hold_lifetime(self):
        with tempfile.TemporaryDirectory() as directory:
            holds = Path(directory)
            own = holds / str(os.getpid())
            other = holds / str(os.getpid() + 1)
            other.write_text('123')
            once = Mock()
            with patch.object(sim, 'HOLDS', holds), patch.object(sim, 'driver_running', return_value=True), \
                    patch.object(sim, 'spawn_driver') as spawn, patch.dict(sys.modules, s1_once=once):
                spawn.side_effect = OSError('spawn failed')
                with self.assertRaisesRegex(OSError, 'spawn failed'):
                    sim.ready()
                self.assertFalse(own.exists())

                spawn.side_effect = None
                for failure in (TimeoutError, KeyboardInterrupt):
                    once.wait_sim.side_effect = failure
                    with self.assertRaises(failure):
                        sim.ready()
                    self.assertFalse(own.exists())

                # 成功時はアプリ登録まで呼び出し側が保持する。
                once.wait_sim.side_effect = None
                once.wait_sim.return_value = 0.1
                self.assertEqual(sim.ready(), own)
                self.assertTrue(own.is_file())
                self.assertEqual(other.read_text(), '123')


if __name__ == '__main__':
    unittest.main()
