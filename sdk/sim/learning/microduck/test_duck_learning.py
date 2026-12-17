"""The Microduck training runtime with its simulators: run.envs() API, the two engines against each other and the
robotd SIM measurements, randomization, and a whole `duck train` into a manifest.

Needs PyTorch and MuJoCo: run it in the training image, e.g.
  docker run --rm -v $PWD/dev-env:/robo-dev-env/dev-env -v $PWD/sdk:/sdk -w /sdk/sim/learning/microduck \
      robot-dev-microduck:cuda12.9 /robo-dev-env/dev-env/artifacts/microduck-training-env/bin/python -B -m unittest test_duck_learning
On the host python3 (no torch) it is reported as skipped. GPU tests run only when CUDA is available.
"""
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import torch  # noqa: E402  (a missing torch reports this file as skipped)
import duck_learning  # noqa: E402

IO = HERE.parents[2]/'policy/duck_app/examples/goal/io.yaml'
EXAMPLE = HERE.parents[2]/'policy/duck_app/examples/goal'


def run_for(engine='surrogate', device='cpu', count=8, randomize=None, seed=0):
    _, model = duck_learning.duck_app_io.require_model(IO)
    args = NS(engine=engine, seed=seed, parallel=count, device=device, randomize=randomize)
    return duck_learning.Run(args, model, io.StringIO())


def walk(envs, vx, wz=0., seconds=6.):
    """Distance and turn after seconds at a constant command (goal example outputs vx, wz, head, mouth)."""
    envs.reset(0., 0., 0.)
    envs.set('target', x=1., y=0.)
    y = np.zeros((envs.count, 4), np.float32)
    y[:, 0], y[:, 1] = vx, wz
    for _ in range(round(seconds/0.1)):
        envs.act(y)
        envs.step(0.1)
    return np.hypot(envs.x, envs.y), envs.yaw, envs.fallen


class Api(unittest.TestCase):
    def setUp(self):
        self.run = run_for()
        self.addCleanup(self.run.close)

    def test_shapes_and_errors(self):
        envs = self.run.envs('surrogate', 8)
        with self.assertRaises(ValueError):
            envs.observe()  # before reset
        envs.reset(np.zeros(8), 0., np.linspace(-1, 1, 8))
        with self.assertRaises(ValueError):
            envs.set('pose', x=1.)  # not a model input
        envs.set('target', x=np.arange(8), y=1.)
        x = envs.observe()
        self.assertEqual(x.shape, (8, 5))
        self.assertEqual(x.dtype, np.float32)
        np.testing.assert_allclose(x[:, 3], np.arange(8))
        np.testing.assert_allclose(x[:, 2], np.linspace(-1, 1, 8), atol=1e-5)  # odom yaw
        for bad in (np.zeros((8, 3)), np.zeros((7, 4)), np.full((8, 4), np.nan)):
            with self.assertRaises(ValueError):
                envs.act(bad)
        with self.assertRaises(ValueError):
            self.run.envs('isaac', 2)
        tensors = self.run.envs('surrogate', 8, tensors=True)
        tensors.reset()
        tensors.set('target', x=1., y=0.)
        self.assertIsInstance(tensors.observe(), torch.Tensor)

    def test_deadband_and_watchdog(self):
        envs = self.run.envs('surrogate', 4)
        still, _, _ = walk(envs, 0.15)
        moving, _, _ = walk(envs, 0.25)
        self.assertLess(float(still.max()), 0.05)   # robotd SIM: no walking below about 0.17 m/s
        self.assertGreater(float(moving.min()), 0.4)
        # An act() once, then nothing: duck_bridge's 300 ms watchdog stops the duck.
        envs.reset()
        envs.set('target', x=1., y=0.)
        envs.act(np.tile(np.float32([0.3, 0., 0., 0.]), (4, 1)))
        for _ in range(60):
            envs.step(0.1)
        self.assertLess(float(np.abs(envs.vx).max()), 0.02)

    def test_randomization_is_seeded(self):
        settings = dict(observation_noise=0.05, command_delay=[0, 3], response_gain=[0.8, 1.2], odometry_scale=[1.0, 1.2])
        out = []
        for _ in range(2):
            run = run_for(randomize=settings, seed=5)
            envs = run.envs('surrogate', 6)
            out.append((walk(envs, 0.3)[0], envs.observe()))
            run.close()
        np.testing.assert_allclose(out[0][0], out[1][0])
        np.testing.assert_allclose(out[0][1], out[1][1])
        plain = self.run.envs('surrogate', 6, randomize=False)
        walk(plain, 0.3)
        x = plain.observe()
        np.testing.assert_allclose(x[:, 0], plain.x, atol=1e-5)  # without randomization odom is the true pose


class Engines(unittest.TestCase):
    """The surrogate is fitted to robotd SIM; the MuJoCo engine is physics with the stock walk policy."""

    def test_mujoco_cpu_against_surrogate_and_robotd(self):
        run = run_for('mujoco', 'cpu', 4)
        self.addCleanup(run.close)
        envs = run.envs('mujoco', 4)
        still, _, fallen = walk(envs, 0.15)
        moving, yaw, fallen2 = walk(envs, 0.25)
        self.assertFalse(fallen.any() or fallen2.any())
        self.assertLess(float(still.max()), 0.1)
        surrogate = run_for().envs('surrogate', 4)
        expected, _, _ = walk(surrogate, 0.25)
        # robotd SIM measured 0.133 m/s steady at vx 0.25: about 0.7 m in 6 s with the start-up delay
        self.assertGreater(float(moving.mean()), 0.45)
        self.assertLess(abs(float(moving.mean()) - float(expected.mean())), 0.3)

    def test_mujoco_cpu_is_deterministic(self):
        """The CPU engine (mujoco.rollout over threads) gives the same states for the same commands, run after run."""
        states = []
        for _ in range(2):
            run = run_for('mujoco', 'cpu', 6)
            self.addCleanup(run.close)
            envs = run.envs('mujoco', 6)
            distance, yaw, fallen = walk(envs, np.linspace(0.18, 0.35, 6).astype(np.float32), 0.3, 3.)
            states.append(np.concatenate([distance, yaw]))
            self.assertFalse(fallen.any())
        np.testing.assert_array_equal(states[0], states[1])

    @unittest.skipUnless(torch.cuda.is_available(), 'CUDA is not available')
    def test_mujoco_gpu_matches_cpu(self):
        gpu = run_for('mujoco', 'gpu', 64)
        self.addCleanup(gpu.close)
        distance, _, fallen = walk(gpu.envs('mujoco', 64), 0.25)
        self.assertFalse(fallen.any())
        self.assertGreater(float(distance.mean()), 0.45)
        self.assertLess(float(distance.mean()), 1.0)


class Devices(unittest.TestCase):
    def test_auto_keeps_the_surrogate_on_the_cpu(self):
        """device auto on a GPU: the surrogate below AUTO_SURROGATE_GPU ducks runs on the CPU (numpy in and out),
        tensors=True and an explicit gpu keep run.torch_device."""
        _, model = duck_learning.duck_app_io.require_model(IO)
        for requested, count, tensors, wanted in (('auto', 384, False, 'cpu'), ('auto', 384, True, 'cuda'),
                                                  ('gpu', 384, False, 'cuda'),
                                                  ('auto', duck_learning.AUTO_SURROGATE_GPU, False, 'cuda')):
            # device gpu as on a GPU machine: envs_device only decides, it needs no GPU
            args = NS(engine='mujoco', seed=0, parallel=64, device='gpu', requested_device=requested, randomize=None)
            run = duck_learning.Run(args, model, io.StringIO())
            self.assertEqual(run.envs_device('surrogate', count, tensors).type, wanted, (requested, count, tensors))
            self.assertEqual(run.envs_device('mujoco', 64).type, 'cuda')

    def test_throughput_per_engine(self):
        run = run_for('surrogate', 'cpu', 8)
        self.addCleanup(run.close)
        envs = run.envs('surrogate', 8)
        walk(envs, 0.25, seconds=1.)
        speed = run.throughput()
        self.assertEqual(set(speed), {'surrogate'})
        stat = speed['surrogate']
        self.assertEqual(stat['env_steps'], 8*50)  # 1 s of 20 ms ticks for 8 ducks
        self.assertEqual(stat['env_steps'], run.steps)  # run.steps leaves out the settling after reset
        self.assertGreater(stat['env_steps_per_second'], 0)
        self.assertEqual((stat['devices'], stat['counts']), (['cpu'], [8]))


class Training(unittest.TestCase):
    def test_goal_reports_the_device_of_each_engine(self):
        # A MuJoCo GPU run can start with a small CPU surrogate.
        with patch.dict(sys.modules, model=duck_learning._module(EXAMPLE/'model.py', 'model')):
            example = duck_learning._module(EXAMPLE/'train.py', 'train')
        run = run_for(engine='mujoco', device='gpu')
        run.requested_device = 'auto'
        self.addCleanup(run.close)
        envs = run.envs('surrogate', 8)
        self.assertEqual(envs.device.type, 'cpu')
        example.DURATION = 0.6
        rows = []
        run.log = lambda **row: rows.append(row)
        example.search(run, example.Model(), envs, 1, 4, 0.6, np.random.default_rng(3))
        self.assertEqual(rows[0]['device'], 'cpu')

    def test_duck_train_writes_a_manifest(self):
        """The whole runtime on a shortened goal example: train(), evaluate(), model.onnx, manifest.json."""
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)/'proj'
            shutil.copytree(EXAMPLE, project)
            train = project/'train.py'
            text = train.read_text()
            text = text.replace('generations=25, population=population', 'generations=1, population=population')
            text = text.replace('TRIALS = 48', 'TRIALS = 4').replace('EVALUATION = 64', 'EVALUATION = 8')
            text = text.replace('DURATION = 45.0', 'DURATION = 6.0')
            train.write_text(text)
            (project/'training.json').write_text(json.dumps(dict(engine='surrogate', randomize=dict(push=dict(speed=[0.05, 0.1])))))
            out = Path(tmp)/'out'
            duck_learning.main([str(project), '--output', str(out), '--engine', 'surrogate', '--device', 'cpu',
                                '--parallel', '16', '--seed', '3'])
            manifest = duck_learning.load(out)
            self.assertEqual((manifest['engine'], manifest['device'], manifest['seed']), ('surrogate', 'cpu', 3))
            self.assertEqual(manifest['randomize'], dict(push=dict(speed=[0.05, 0.1], interval=3.0)))
            self.assertGreater(manifest['train_env_steps'], 0)
            self.assertNotIn('env_steps_per_second', manifest)  # never one rate blended over the engines
            self.assertEqual(set(manifest['throughput']), {'surrogate'})
            self.assertEqual(manifest['evaluation']['episodes'], 8)
            self.assertEqual(manifest['parameters'], 60)
            for name in ('model.onnx', 'reference.npz', 'model.pt', 'metrics.jsonl', 'io.yaml', 'model.py', 'train.py'):
                self.assertTrue((out/name).is_file(), name)
            with self.assertRaises(FileExistsError):  # a result is never overwritten
                duck_learning.main([str(project), '--output', str(out), '--engine', 'surrogate', '--device', 'cpu'])


if __name__ == '__main__':
    unittest.main()
