import unittest
from shuttle import AMAX, VMAX, Shuttle


class TestShuttle(unittest.TestCase):
    def test_bounds_and_reversal(self):
        for shape in (-.25, .25):
            policy = Shuttle([.076, 1.3, 1.3, .004, shape])
            x = prev = now = 0.
            for i in range(1200):
                dt = (.05, .057, .062)[i%3]
                now += dt
                v = policy.step(now, x)
                self.assertLessEqual(abs(v), VMAX)
                self.assertLessEqual(abs(v-prev)/dt, AMAX)
                if len(policy.legs)==1 and prev==0. and x>1.:
                    self.assertLess(v,0.)
                x += dt*v
                prev = v
                if policy.stage == 4:
                    break
            self.assertEqual(policy.stage, 4)
            self.assertEqual(prev, 0.)
            for leg in policy.legs:
                self.assertLess(abs(leg['error_m']), .025)

    def test_invalid_profile(self):
        for weights in ([.08,1.3,1.3,.004,0], [.074,1.,1.3,.004,0],
                        [.073,1.3,1.3,.004,float('nan')]):
            with self.assertRaises(ValueError):
                Shuttle(weights)

    def test_no_progress(self):
        policy = Shuttle([.074,1.4,1.4,.004,0.])
        self.assertEqual(policy.step(29, 0.), policy.cruise)


if __name__ == '__main__':
    unittest.main()
