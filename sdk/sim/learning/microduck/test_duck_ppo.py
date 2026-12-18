"""Test synchronous PPO task hooks on CPU without Kit, MuJoCo, or RSL-RL."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import duck_learning
import duck_ppo


class Ducks:
    count = 3
    device = torch.device('cpu')

    def reset(self):
        self.x = self.y = torch.zeros(self.count)
        self.fallen = torch.zeros(self.count, dtype=torch.bool)

    def set(self, name, **fields):
        self.fields = fields

    def act(self, actions):
        self.actions = actions

    def step(self, dt):
        self.fallen = torch.tensor([False, True, False])

    def observe(self):
        return torch.zeros(self.count, 5)


class GoalTests(unittest.TestCase):
    def setUp(self):
        self.ducks = Ducks()
        task = SimpleNamespace(STEPS=2, goals=lambda envs, gen: (torch.tensor([.1, .5, .5]), torch.zeros(3)),
                               outcome=lambda envs, d, t: (d < .2, d < .2))
        reward = SimpleNamespace(reward=lambda *args: torch.ones(3))
        self.run = SimpleNamespace(task=task, reward=reward, seed=0, parallel=3,
                                   envs=lambda **kw: self.ducks, engine='mujoco')

    def test_masks_and_snapshots(self):
        env = duck_ppo.GoalEnv(self.run)
        obs, _ = env.reset()
        self.assertEqual(obs['policy'].shape, (3, 5))
        a = torch.ones(3, 4)
        _, r, end, timeout, first = env.step(a)
        self.assertEqual(end.tolist(), [True, True, False])
        self.assertFalse(timeout.any())
        self.assertEqual(r.tolist(), [1, 1, 1])
        _, r, _, timeout, _ = env.step(a)
        self.assertEqual(timeout.tolist(), [False, False, True])
        self.assertEqual(first['success'].tolist(), [True, False, False])
        self.assertEqual(r.tolist(), [0, 0, 1])
        self.assertEqual(self.ducks.actions.sum(dim=1).tolist(), [0, 0, 4])
        with self.assertRaises(RuntimeError):
            env.step(a)

    def test_fixed_eval(self):
        report = duck_ppo.evaluate(lambda x: torch.zeros(3, 4), self.run)
        self.assertEqual(report['duration_s'], 3.2)
        self.assertEqual(report['protocol'], 'sdk_holdout')
        self.assertEqual(report['successes'], 0)
        self.assertEqual(report['falls'], 1)

    def test_source_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertNotIn('task.py', duck_learning.training_sources(path, False))
            self.assertTrue(duck_learning.training_sources(path, True)['task.py'].is_file())
            (path/'task.py').write_text('STEPS=5')
            self.assertEqual(duck_learning.training_sources(path, True)['task.py'], path/'task.py')


if __name__ == '__main__':
    unittest.main()
