import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'sim/learning'))
try:
    import torch
except ImportError:
    raise unittest.SkipTest('training environment requires torch')
import rl_core


class Training(unittest.TestCase):
    def test_dataset_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'demonstrations.npz'
            run = SimpleNamespace(demonstrations=path, iterations=2, log=lambda **kw: None)
            model = torch.nn.Linear(5, 2)
            for y in [np.zeros((3, 4), np.float32), np.full((3, 2), np.nan, np.float32)]:
                np.savez(path, x=np.zeros((3, 5), np.float32), y=y)
                with self.assertRaises(ValueError):
                    rl_core.learn_bc(run, model)

    def test_schedule(self):
        progress = []
        run = SimpleNamespace(task=SimpleNamespace(set_progress=progress.append), iterations=3)
        for i in range(3):
            rl_core.curriculum(run, i)
        self.assertEqual(progress, [0., .5, 1.])

    def test_bad_termination(self):
        env = SimpleNamespace(num_envs=3)
        values = torch.zeros(3)
        env.step = lambda x: ({'policy': x}, values, values, values.bool(), {})
        with self.assertRaisesRegex(ValueError, 'boolean'):
            rl_core.transition(env, torch.zeros(3, 2))

    def test_custom_learner(self):
        received = []
        run = SimpleNamespace(learner=lambda *a, **kw: received.append(kw))
        rl_core.train_policy(run, object(), None, None, actions=2, hidden=8, noise=.1)
        self.assertTrue(run.custom_learner)
        self.assertEqual(received[0]['actions'], 2)

    def test_other_observation_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'data.npz'
            np.savez(path, x=np.ones((8, 7), np.float32), y=np.zeros((8, 3), np.float32))
            run = SimpleNamespace(demonstrations=path, iterations=1, log=lambda **kw: None)
            rl_core.learn_bc(run, torch.nn.Linear(7, 3))
            with self.assertRaises(ValueError):
                rl_core.learn_bc(run, torch.nn.Linear(5, 3))

    def test_sac_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'policy.pt'
            logs = []
            run = SimpleNamespace(iterations=1, algorithm='sac', seed=17, sac_checkpoint=path,
                                  log=lambda **kw: logs.append(kw))
            env = SimpleNamespace(num_envs=4, reset=lambda: ({'policy': torch.ones(4, 7)}, {}))
            done = torch.zeros(4, dtype=torch.bool)
            env.step = lambda a: (env.reset()[0], -a.square().sum(1), done, done, {})

            def fit():
                net = torch.nn.Linear(7, 2)
                rl_core.train_policy(run, env, net, net, actions=2, hidden=8, noise=.3, steps=2)
                return net.weight.detach().clone()
            initial = fit()
            run.iterations, run.sac_resume = 2, path
            final = fit()
            self.assertFalse(torch.equal(initial, final))
            self.assertEqual([m['iteration'] for m in logs], [1, 2])
            self.assertNotEqual(logs[0]['alpha'], logs[1]['alpha'])
