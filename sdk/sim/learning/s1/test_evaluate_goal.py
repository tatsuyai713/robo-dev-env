"""Run in s1-sim. Independent evaluation must run only the saved ONNX."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np

import batch
import evaluate_goal as goal
import s1_learning as learning


class GoalEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch

        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.path = Path(scratch.name)
        source = learning.app_io.TEMPLATE/'examples/goal'
        shutil.copyfile(source/'io.yaml', cls.path/'io.yaml')
        _, model = learning.app_io.require_model(cls.path/'io.yaml')
        actor = learning._module(source/'model.py', 'goal_model').Model()
        with torch.no_grad():
            for layer in (actor.hidden, actor.out):
                torch.nn.init.eye_(layer.weight)
                layer.weight.mul_(3.)
        learning.export_onnx(actor, model, cls.path)
        (cls.path/'train.py').write_text("raise AssertionError('never load project code')")
        files = {p.name: learning._digest(p) for p in cls.path.iterdir()}
        manifest = dict(version=learning.VERSION, engine='isaac', io=learning.app_io.describe(model), files=files)
        (cls.path/'manifest.json').write_text(json.dumps(manifest))

    def test_isaac_onnx_reference(self):
        _, infer, meta = goal.load_goal(self.path, 'isaac')
        self.assertIn('onnx_reference', meta)
        with np.load(self.path/'reference.npz') as ref:
            np.testing.assert_allclose(infer(ref['x']), ref['y'], atol=learning.TOLERANCE)

    def test_repeated_evaluation_and_cross_engine(self):
        _, infer, _ = goal.load_goal(self.path)
        traces = []
        for engine in ['planar', 'planar', 'mujoco']:
            output, report = goal.evaluate(self.path, engine, 4, 123, self.path/str(len(traces)))
            self.assertEqual(json.loads((output/'summary.json').read_text()), report)
            self.assertEqual(report['scenario'], 'transfer')
            self.assertEqual(report['nominal']['successes'], 4)
            self.assertEqual(report['training_engine'], 'isaac')
            self.assertLess(report['reference_max_error'], learning.TOLERANCE)
            with np.load(output/'trajectory.npz', allow_pickle=False) as saved:
                trace = dict(saved)
            self.assertEqual(report['trajectory_sha256'], hashlib.sha256((output/'trajectory.npz').read_bytes()).hexdigest())
            traces.append(trace)
            for label in ('nominal', 'stress'):
                result = report[label]
                self.assertEqual(result['successes'] + result['contacts'] + result['timeouts'], 4)
                steps = trace[label+'_steps']
                observed = trace[label+'_observation']
                mask = np.arange(len(observed))[:, None] < steps
                np.testing.assert_array_equal(infer(observed[mask]), trace[label+'_command'][mask])
                if label == 'stress':
                    self.assertFalse(np.allclose(observed[0, :, :3], trace[label+'_pose'][0]))
                end = trace[label+'_pose'][steps, np.arange(4), :2]
                distance = np.linalg.norm(trace['target'] - end, axis=1)
                self.assertAlmostEqual(result['mean_terminal_distance_m'], distance.mean())
                self.assertEqual(trace[label+'_command'].shape, (steps.max(), 4, 2))
        for key in traces[0]:
            np.testing.assert_array_equal(traces[0][key], traces[1][key])
        np.testing.assert_array_equal(traces[0]['target'], traces[2]['target'])

    def test_transfer_matches_isaac_and_extended_has_translated_starts(self):
        seed, n = 20261214, 64
        x, y, yaw, gx, gy = goal.scenarios(seed, n, 'transfer')
        rng = np.random.default_rng(seed)
        heading, angle = rng.uniform(-np.pi, np.pi, (2, n))
        radius = rng.uniform(.10, .30, n)
        np.testing.assert_array_equal((x, y), np.zeros((2, n)))
        np.testing.assert_array_equal(yaw, heading)
        np.testing.assert_array_equal((gx, gy), (radius*np.cos(angle), radius*np.sin(angle)))
        x, y, yaw, gx, gy = goal.scenarios(seed, n, 'extended')
        self.assertTrue(x.any() and y.any())
        self.assertGreater(float(np.hypot(gx-x, gy-y).max()), .3)

    def test_corruption_and_reference_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in self.path.iterdir():
                if path.is_file():
                    shutil.copy(path, root)
            ref = root/'reference.npz'
            np.savez(ref, x=np.zeros((64, 5), np.float32), y=np.ones((64, 2), np.float32))
            with self.assertRaisesRegex(ValueError, '変更'):
                goal.load_goal(root)
            manifest = root/'manifest.json'
            data = json.loads(manifest.read_text())
            data['files'][ref.name] = learning._digest(ref)
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'PyTorch'):
                goal.load_goal(root)

    def test_fail_nonfinite_and_report_timeout(self):
        model, _, _ = goal.load_goal(self.path)
        env = learning.Envs(batch.PlanarBodies(2), model, 'planar')
        starts = goal.scenarios(77, 2)
        with self.assertRaisesRegex(ValueError, 'ONNX'):
            goal.rollout(env, lambda x: np.full((len(x), 2), np.nan), starts)
        metrics, _ = goal.rollout(env, lambda x: np.zeros((len(x), 2)), starts)
        self.assertEqual(metrics['timeouts'], 2)
        self.assertIsNone(metrics['mean_time_to_goal_s'])


if __name__ == '__main__':
    unittest.main()
