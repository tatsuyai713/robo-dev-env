"""Read-only S1 result summary and matching. Does not require Docker."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class Results(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tool = Path(tmp.name)/'sdk/tools/s1_results.py'
        self.tool.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1]/'tools/s1_results.py', self.tool)
        self.root = Path(tmp.name)/'workspace/s1'
        self.digest = hashlib.sha256(b'example').hexdigest()

    def invoke(self, *args, ok=True):
        result = subprocess.run([sys.executable, '-B', self.tool, *args, '--json'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        if ok:
            return json.loads(result.stdout)

    def write(self, name, data):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def make(self, key, seed=5):
        self.write(f'results/training/{key}/manifest.json', dict(files={'model.onnx': self.digest}))
        (self.root/f'results/training/{key}/model.onnx').write_bytes(b'example')
        stats = dict(successes=4, mean_episode_s=2.3)
        row = dict(seed=seed, model_sha256=self.digest, episodes_per_condition=4, engine='mujoco',
                   scenario='transfer', nominal=stats, stress=stats, stress_settings=dict(mass=[1, 2]),
                   dt_s=.05, timeout_s=16, success_radius_m=.05)
        self.write(f'results/evaluation/{key}/run/summary.json', row)
        return row

    def test_verified_model_only(self):
        self.make('a')
        for i, digest in enumerate((self.digest, 'other')):
            self.write(f'results/sessions/a/verify-{i}/report.json', dict(model_sha256=digest, drive=False))
        checks = self.invoke('a')['runs'][0]['verification']
        self.assertEqual([c['model_sha256'] for c in checks], [self.digest])

    def test_matched_conditions_only(self):
        self.make('a')
        self.make('b')
        self.assertEqual(len(self.invoke('a', '--compare', 'b')['comparison']['pairs']), 1)
        for key, value in [('seed', 6), ('scenario', 'extended'), ('episodes_per_condition', 5),
                           ('engine', 'planar'), ('stress_settings', {}), ('dt_s', .1)]:
            row = self.make('b')
            row[key] = value
            self.write('results/evaluation/b/run/summary.json', row)
            comparison = self.invoke('a', '--compare', 'b')['comparison']
            self.assertFalse(comparison['pairs'])
            self.assertEqual(comparison['unmatched'], 2)

    def test_isaac_only(self):
        row = self.make('a')
        self.write('results/training/a/manifest.json', dict(engine='isaac', algorithm='ppo', files={'model.onnx': self.digest}))
        self.write('results/evaluation/a/run/summary.json', dict(row, engine='isaac'))
        run = self.invoke('a')['runs'][0]
        self.assertEqual(run['evaluations'][0]['engine'], 'isaac')
        self.assertFalse(run['warnings'])
        self.assertIsNone(run['transfer'])

    def test_transfer_requires_complete_matching_protocol(self):
        row = self.make('a')
        meta = dict(engine='isaac', algorithm='ppo', files={'model.onnx': self.digest})
        record = dict(seed=5, engine='isaac', episodes=4, successes=3, mean_seconds=2.,
                      scenario='transfer', dt_s=.05, timeout_s=16, success_radius_m=.05)
        manifest = 'results/training/a/manifest.json'
        self.write(manifest, dict(meta, evaluation=record))
        pair = self.invoke('a')['runs'][0]['transfer']
        self.assertEqual(pair['delta_successes'], 1)
        self.assertAlmostEqual(pair['delta_mean_episode_s'], .3)
        for field, value in [('seed', 8), ('episodes', 8), ('engine', 'planar'), ('timeout_s', None),
                             ('scenario', 'extended'), ('dt_s', .1), ('success_radius_m', .1)]:
            self.write(manifest, dict(meta, evaluation={**record, field: value}))
            self.assertIsNone(self.invoke('a')['runs'][0]['transfer'])
        self.write(manifest, dict(meta, evaluation=record))
        self.write('results/evaluation/a/z/summary.json', dict(row, scenario='extended', trajectory_sha256=self.digest))
        mismatch = subprocess.run([sys.executable, '-B', self.tool, '--compare-c', 'a', '--json'],
                                  text=True, capture_output=True)
        self.assertEqual(mismatch.returncode, 1)
        self.assertIn('transfer', json.loads(mismatch.stdout)['runs'][0]['warnings'][-1])
        row['trajectory_sha256'] = self.digest
        self.write('results/evaluation/a/run/summary.json', row)
        self.write('results/evaluation/a/run/trajectory.npz', 'changed')
        result = subprocess.run([sys.executable, '-B', self.tool, '--compare-c', 'a', '--json'],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        run = json.loads(result.stdout)['runs'][0]
        self.assertIsNone(run['c_parity'])
        self.assertIn('trajectory.npz', run['warnings'][-1])

    def test_history_and_integrity(self):
        self.make('a')
        self.write('app/live/model.json', dict(training='a', onnx_sha256=self.digest))
        self.write('results/sessions/live/sil-1/report.json', dict(success=True))
        self.write('results/sessions/live/sil-1/recording/test.mcap', {})
        sil = self.invoke('a')['runs'][0]['apps'][0]['sil'][0]
        self.assertTrue(sil['success'])
        self.assertFalse(sil['verified'])
        self.write('results/sessions/live/sil-2/report.json', dict(success=True, training='a', onnx_sha256=self.digest))
        self.write('results/sessions/live/sil-3/report.json', dict(success=True, training='b', onnx_sha256=self.digest))
        sessions = self.invoke('a')['runs'][0]['apps'][0]['sil']
        self.assertEqual([s['verified'] for s in sessions], [False, True])
        self.assertTrue(sil['mcap'][0].endswith('/test.mcap'))
        (self.root/'results/training/a/model.onnx').write_bytes(b'changed')
        run = self.invoke('a')['runs'][0]
        self.assertTrue(run['warnings'])
        self.assertFalse(run['evaluations'])
        self.assertFalse(run['apps'])

    def test_incomplete_and_invalid_names(self):
        self.assertEqual(self.invoke()['runs'], [])
        self.write('results/training/a/manifest.json', [])
        self.write('results/evaluation/a/run/summary.json', dict(nominal=[]))
        self.assertTrue(self.invoke()['runs'][0]['warnings'])
        for args in [('..',), ('missing',), ('--compare', 'a')]:
            self.invoke(*args, ok=False)


if __name__ == '__main__':
    unittest.main()
