"""実機や学習環境を使わずに、評価結果の取り違えと不正値を検出する。"""
from argparse import Namespace
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import duck_workflow as duck
import s1_workflow as s1


class ResultValidation(unittest.TestCase):
    def test_s1_invalid_rate_blocks_export(self):
        manifest = dict(files={'model.onnx': 'digest'})
        with tempfile.TemporaryDirectory() as root, patch.object(s1, 'WORK', Path(root)), \
                patch.object(s1, 'verified_result', return_value=manifest), patch('sys.stdout', io.StringIO()):
            for rate, options in [(True, ['--min-success', '1']), (1.1, []), (float('nan'), []), (-1, [])]:
                with self.subTest(rate=rate), patch.object(s1.subprocess, 'run') as run:
                    run.return_value.stdout = json.dumps(dict(model_sha256='digest', nominal=dict(success_rate=1),
                                                              stress=dict(success_rate=rate)))
                    with self.assertRaisesRegex(ValueError, 'stress'):
                        s1.workflow(s1.parse(['pilot', *options]))
                    self.assertEqual([call.args[0][1] for call in run.call_args_list], ['project', 'train', 'evaluate'])

    def test_duck_rejects_unrelated_recording(self):
        args = Namespace(name='pilot', engine='mujoco', x=.8, y=0., seconds=30., live=False)
        with tempfile.TemporaryDirectory() as root, patch.object(duck, 'record') as record, \
                patch.object(duck, 'binary', return_value=Path(__file__)):
            bag = Path(root)/'run'
            bag.mkdir()
            (bag/'other.mcap').write_bytes(b'other')
            bag.with_suffix('.goal.json').write_text(json.dumps(dict(goal=[.8, 0], success=True,
                                                                     ended_early=True, fallen=False)))
            result = dict(recording=str(bag), mcap=str(bag/'run.mcap'), app='pilot-app', exit_code=0)

            def simulate(command, env):
                Path(env['DUCK_SIM_RESULT']).write_text(json.dumps(result))
                return Namespace(returncode=0)

            with patch.object(duck.subprocess, 'run', side_effect=simulate):
                for change in ({}, {'app': 'other-app'}, {'exit_code': 1}):
                    with self.subTest(change=change):
                        if change:
                            (bag/'run.mcap').touch()
                        with patch.dict(result, change), self.assertRaises(ValueError):
                            duck.trial(args, dict(app='pilot-app'))
                        self.assertFalse(record.call_args.args[1]['success'])


if __name__ == '__main__':
    unittest.main()
