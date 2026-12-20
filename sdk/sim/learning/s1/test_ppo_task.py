import unittest
import numpy as np

import ppo_task


class Scene(unittest.TestCase):
    def setUp(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch

        class InteractiveSceneCfg(SimpleNamespace):
            pass

        self.scene_type = InteractiveSceneCfg
        self.cfg = SimpleNamespace(scene=InteractiveSceneCfg(num_envs=128),
                                   robot=SimpleNamespace(prim_path='/World/envs/env_.*/Base'))
        modules = patch.dict(sys.modules, fake_scene=SimpleNamespace(Scene=InteractiveSceneCfg))
        modules.start()
        self.addCleanup(modules.stop)

    def configure(self, source):
        ppo_task.configure_scene(self.cfg, source, 8, self.scene_type)

    def test_default(self):
        original = self.cfg.scene
        self.configure(None)
        self.assertIs(self.cfg.scene, original)
        self.assertEqual(original.num_envs, 8)
        self.assertFalse(hasattr(original, 'chassis'))

    def test_custom(self):
        self.configure(b'from fake_scene import Scene\ndef make_scene(count): return Scene(num_envs=count, wall=42)')
        self.assertEqual(self.cfg.scene.wall, 42)
        self.assertIs(self.cfg.scene.chassis, self.cfg.robot)

    def test_invalid_scene(self):
        for expression in ('None', 'Scene(num_envs=7)', 'Scene(num_envs=8, chassis=1)',
                           'Scene(num_envs=8, wall=Scene(prim_path="{ENV_REGEX_NS}/Base"))'):
            with self.subTest(expression), self.assertRaises(ValueError):
                self.configure('from fake_scene import Scene\ndef make_scene(count): return ' + expression)
        with self.assertRaisesRegex(ValueError, 'make_scene'):
            self.configure(b'')


class Navigation(unittest.TestCase):
    def test_terminal_success_does_not_bootstrap(self):
        done, timeout = ppo_task.terminations(np.array([.05, .051, .051]) <= .05, np.array([120, 120, 119]), 120)
        np.testing.assert_array_equal(done, [True, False, False])
        np.testing.assert_array_equal(timeout, [False, True, False])

    def test_evaluation_radius_and_scenarios(self):
        self.assertFalse(.075 <= ppo_task.RADIUS)
        trials = ppo_task.transfer_tasks(64)
        self.assertEqual(trials.shape, (3, 64))
        np.testing.assert_array_equal(trials, ppo_task.transfer_tasks(64, 20261214))

    def test_actor_contract(self):
        import torch
        import runpy
        from pathlib import Path
        src = Path(__file__).resolve().parents[3]/'policy/s1_app/examples/ppo/model.py'
        ns = runpy.run_path(str(src))
        model = ns['Model']()
        self.assertIs(ppo_task.checked_actor(torch, model, .08, .2, .05, 'cpu'), model.actor)
        with self.assertRaisesRegex(ValueError, 'forward'):
            ppo_task.checked_actor(torch, model, .04, .2, .05, 'cpu')
        model.actor = torch.nn.Linear(2, 3)
        with self.assertRaisesRegex(ValueError, 'actor'):
            ppo_task.checked_actor(torch, model, .08, .2, .05, 'cpu')

    def test_actor_rechecked_after_learning(self):
        import torch
        class Negated(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.actor = torch.nn.Linear(2, 2, bias=False)
                self.actor.weight.data.zero_()

            def forward(self, x):
                delta = x[:, 3:] - x[:, :2]
                return -.08 * self.actor(delta).tanh()
        model = Negated()
        ppo_task.checked_actor(torch, model, .08, .2, .05, 'cpu')
        model.actor.weight.data.fill_(1.)
        with self.assertRaisesRegex(ValueError, 'forward'):
            ppo_task.checked_actor(torch, model, .08, .2, .05, 'cpu')

    def test_task_contract_and_legacy_defaults(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import torch
        import s1_learning
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            sources = s1_learning.ppo_sources(path)
            task = ppo_task.Task(sources)
            self.assertEqual(task.horizon, 120)
            _, r = task.targets(8, 'cpu')
            self.assertTrue(((r >= .1) & (r <= .3)).all())
            d = torch.tensor([.05, .06])
            hit = task.terminated(d, .05)
            torch.testing.assert_close(task.reward(d, d, hit, .08, .05), torch.tensor([2., 0.]))
            (path/'project.json').write_text('{"task_api":1}')
            with self.assertRaisesRegex(ValueError, 'task.py'):
                s1_learning.ppo_sources(path)
            (path/'task.py').write_bytes(sources['task.py'])
            with self.assertRaisesRegex(ValueError, 'reward.py'):
                s1_learning.ppo_sources(path)
            (path/'reward.py').write_text('def reward(*args): return 0')
            task = ppo_task.Task(s1_learning.ppo_sources(path))
            with self.assertRaisesRegex(ValueError, 'reward.reward'):
                task.reward(d, d, hit, .08, .05)

    def test_task_manifest_integrity(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import s1_learning
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name, data in s1_learning.ppo_sources(path).items():
                (path/name).write_bytes(data)
            hashes = {n: s1_learning._digest(path/n) for n in s1_learning.PPO_SOURCES}
            manifest = dict(version=s1_learning.VERSION, task_api=1, files=hashes)
            (path/'manifest.json').write_text(json.dumps(manifest))
            self.assertEqual(s1_learning.load(path), manifest)
            (path/'reward.py').write_text('# changed')
            with self.assertRaisesRegex(ValueError, 'reward.py'):
                s1_learning.load(path)
            del hashes['reward.py']
            (path/'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, 'reward.py'):
                s1_learning.load(path)
