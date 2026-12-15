"""Regression tests for the shared navigation weights. Does not load Isaac Sim."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
from goal import command, export, pose, episode, check_motion


class GoalTest(unittest.TestCase):
    def test_export_and_cpp(self):
        source = Path(__file__).resolve().parents[2] / "learning/s1/policy.hpp"
        weights = np.random.default_rng(123).normal(size=32).astype(np.float32)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            export(weights, root / "weights.hpp")
            (root / "policy.hpp").write_text(source.read_text())
            app = root / "infer"
            subprocess.run(["c++", "-std=c++17", "-x", "c++", "-", "-o", app], cwd=root, input="""
                #include "policy.hpp"
                #include <iostream>
                int main() {
                    float x, y, yaw;
                    while (std::cin >> x >> y >> yaw) {
                        auto v = s1_policy::infer(s1_policy::observe(0, 0, yaw, x, y));
                        std::cout << v[0] << " " << v[1] << "\\n";
                    }
                }
                """, text=True, check=True)
            samples = [(.2, -.01, .2), (.38, .1, -.4), (0., 0., 1.), (-.14, .08, .2)]
            actual = subprocess.check_output([app], text=True,
                                             input="".join(f"{x} {y} {a}\n" for x, y, a in samples))
            expected = [command(weights, np.array([x, y]), a) for x, y, a in samples]
            np.testing.assert_allclose(np.fromstring(actual, sep=" ").reshape(-1, 2), expected, atol=1.e-6)

    def test_settling_after_arrival(self):
        class Robot:
            def reset(self):
                self.tick = 0
                return np.zeros(2), 0., False

            def step(self, velocity):
                self.tick += 1
                x = 0. if self.tick <= 350 else .2 if self.tick < 600 else .30
                return np.array([x, 0.]), 0., False

        trial = check_motion(Robot(), np.ones(32))
        self.assertTrue(trial['active'] and trial['reached'])
        self.assertFalse(trial['passed'])
        self.assertAlmostEqual(trial['final_distance_m'], .10)

    def test_fall(self):
        class Robot:
            def reset(self):
                return pose([1., 2., .12], [1., 0., 0., 0.])

            def step(self, velocity):
                return pose([1.2, 2., .03], [1., 0., 0., 0.])

        trial = episode(Robot(), np.zeros(32), np.array([.2, 0.]), 2)
        self.assertTrue(trial["fallen"])
        self.assertFalse(trial["reached"])
        self.assertEqual(trial["seconds"], .02)

    def test_lateral_cap(self):
        class Robot:
            def reset(self):
                return np.zeros(2), 0., False

            def step(self, velocity):
                self.v = velocity
                return self.reset()

        sim = Robot()
        episode(sim, np.ones(32), np.array([.2, 0.]), 1)
        self.assertAlmostEqual(sim.v[1], .05)
        self.assertLessEqual(sim.v[0], .2)

    def test_invalid_weights(self):
        with self.assertRaises(ValueError):
            export(np.full(32, np.nan), None)


if __name__ == "__main__":
    unittest.main()
