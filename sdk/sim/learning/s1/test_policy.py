import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import numpy as np

import train


class PolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        values = re.findall(r'([-+0-9.]+e[-+]\d+)f', (train.HERE/'weights.hpp').read_text())
        cls.theta = np.array(values, dtype=np.float32)

    def test_batch_reward_matches_scalar(self):
        from engines import evaluate_batch
        scenarios = list(train.tasks(np.random.default_rng(12), 3))
        candidates = np.stack([self.theta, self.theta*.5, -self.theta])
        state = np.tile(scenarios, (len(candidates), 1))
        c, s = np.cos(state[:, 2]), np.sin(state[:, 2])
        def advance(command):
            x, y = command.T
            state[:, 0] += .25*(c*x - s*y)
            state[:, 1] += .25*(s*x + c*y)
            return state[:, :2]
        scores = evaluate_batch(candidates, scenarios, advance)
        scalar = [np.mean([train.rollout(theta, t)['score'] for t in scenarios]) for theta in candidates]
        np.testing.assert_allclose(scores, scalar, atol=1.e-6)

    def test_physics_seed_and_reset(self):
        from importlib.util import find_spec
        if find_spec("mujoco") is None:
            self.skipTest("Run in s1-sim to test MuJoCo")
        from engines import make_engine
        scenarios = list(train.tasks(np.random.default_rng(14), 2))
        candidates = np.stack([self.theta, np.zeros_like(self.theta)])
        with make_engine('mujoco') as sim:
            scores = sim.score(candidates, scenarios)
            self.assertGreater(scores[0], scores[1])
            np.testing.assert_allclose(sim.score(candidates[::-1], scenarios)[::-1], scores)

    def test_seed(self):
        runs = [train.optimize(42, 3, 8, 4, io.StringIO()) for _ in range(2)]
        np.testing.assert_array_equal(*runs)
        self.assertGreater(train.evaluate(runs[0], 8)['mean_score'],
                           train.evaluate(np.zeros_like(runs[0]), 8)['mean_score'])

    def test_success_and_stop(self):
        result = train.evaluate(self.theta)
        self.assertEqual(result['contacts'], 0)
        self.assertGreaterEqual(result['successes'], 60)
        commands = []
        train.rollout(self.theta, (0., 0., 1., .1, .2),
                      callback=lambda *args: commands.append(args[-2:]))
        self.assertEqual(commands[-1], (0., 0.))

    def test_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            np.save(path/'policy.npy', self.theta)
            (path/'manifest.json').write_text(json.dumps({'version': train.VERSION, 'sha256': ''}))
            with self.assertRaises(ValueError):
                train.load(path)
        with self.assertRaises(ValueError):
            train.matrices(np.full(32, np.nan))

    def test_cpp(self):
        poses = np.random.default_rng(0).uniform(-2, 2, size=(150, 5)).astype('f')
        poses[0] = [0, 0, 1, .02, .02]
        poses[1] = [0, 0, np.pi/2, .1, 0]
        inputs = '\n'.join(' '.join(str(float(v)) for v in row) for row in poses)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copy(train.HERE/'policy.hpp', directory)
            train.export(self.theta, directory/'weights.hpp')
            exe = directory/'check'
            subprocess.run(['g++', '-std=c++17', '-O2', '-x', 'c++', '-', '-o', exe],
                           cwd=tmp, check=True, text=True, input=r"""
#include "policy.hpp"
#include <iostream>
using namespace s1_policy;
int main() {
    if (infer({NAN, 0.f}) != Vec{} || observe(0,0,INFINITY,1,1) != Vec{}) return 1;
    float x,y,a,gx,gy;
    std::cout.precision(10);
    while (std::cin >> x >> y >> a >> gx >> gy) {
        auto v = infer(observe(x,y,a,gx,gy));
        std::cout << v[0] << " " << v[1] << "\n";
    }
}
""")
            actual = subprocess.check_output([exe], input=inputs, text=True)
        expected = [train.infer(train.matrices(self.theta), train.observe(*row)) for row in poses]
        np.testing.assert_allclose(np.loadtxt(io.StringIO(actual)), expected, atol=1e-6)
        self.assertLessEqual(np.abs(expected).max(), train.SPEED)


if __name__ == '__main__':
    unittest.main()
