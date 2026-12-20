"""実行ログの警告抑制と評価条件の照合を検証する。"""
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import duck_sim_output
import s1_results


class SimRecordIntegrity(unittest.TestCase):
    def test_stale_note_only_for_known_warning(self):
        stamp = '2026-12-19T00:38:35.999993Z  '
        message = 'duck_control::safety: intents went stale — the velocity command is zeroed'
        warning = f'{stamp}WARN {message} intent_age_ms=507\n'
        error = f'{stamp}ERROR {message}\n'
        app = '[INFO] [123] [app_test]: intents went stale\n'
        other = f'{stamp}WARN duck_control::safety: intents went stale during recovery\n'
        lines = [app, warning, error, warning, other]
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder)/'sim.log'
            terminal = io.StringIO()
            sink = duck_sim_output.SimOutput(log, out=terminal)
            try:
                for line in lines:
                    sink(line.encode())
            finally:
                sink.close()
            self.assertEqual(log.read_text(), ''.join(lines))
            self.assertEqual(terminal.getvalue(), app + duck_sim_output.STALE_NOTE + '\n' + error + other)

    def test_boolean_is_not_a_protocol_number(self):
        # JSON の true と数値の 1 は Python の等値比較だけでは区別できない。
        protocol = dict(seed=1, scenario='transfer', dt_s=1, timeout_s=1, success_radius_m=1)
        row = dict(protocol, engine='mujoco', episodes_per_condition=1, path='run',
                   nominal=dict(successes=1, mean_episode_s=1))
        record = dict(protocol, engine='isaac', episodes=1, successes=1, mean_seconds=1)
        training = dict(engine='isaac', algorithm='ppo', evaluation=record)
        self.assertIsNotNone(s1_results.transfer(training, row))
        for field in ('seed', 'episodes', 'dt_s', 'timeout_s', 'success_radius_m'):
            with self.subTest(field=field):
                training['evaluation'] = {**record, field: True}
                self.assertIsNone(s1_results.transfer(training, row))
