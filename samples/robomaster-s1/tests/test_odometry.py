"""Offline checks against the vectors in mecanum.cpp."""
import math
import unittest

from robot.s1.odometry import chassis_velocity


class OdometryTests(unittest.TestCase):
    def test_basis(self):
        for wheels, vx, vy, wz in (
            ([0, 0, 0, 0], 0, 0, 0),
            ([2, 2, 2, 2], .1, 0, 0),
            ([-2, 2, 2, -2], 0, .1, 0),
            ([-4, 4, -4, 4], 0, 0, 1),
            ([-40] * 4, -2, 0, 0),
        ):
            with self.subTest(wheels=wheels):
                self.assertEqual(chassis_velocity(wheels), dict(vx=vx, vy=vy, wz=wz))

    def test_mixed_rates(self):
        result = chassis_velocity((4.8, -.8, -3.2, 7.2))
        self.assertAlmostEqual(result["vx"], .1)
        self.assertAlmostEqual(result["vy"], -.2)
        self.assertAlmostEqual(result["wz"], .3)

    def test_custom_geometry(self):
        self.assertEqual(chassis_velocity([6, 10, 6, 10], radius=.125, k=.5),
                         dict(vx=1.0, vy=0.0, wz=.5))

    def test_invalid_geometry(self):
        for field in ("radius", "k"):
            for value in (0, -1, math.inf, math.nan, True, ".05", None):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    chassis_velocity([0] * 4, **{field: value})

    def test_invalid_rates(self):
        for rates in (None, [], [0] * 3, [0] * 5, "1234", bytes(4), set(range(4)),
                      [0, None, 0, 0], [0, True, 0, 0], [0, 0, math.nan, 0],
                      [math.inf, 0, 0, 0], [1e308] * 4, [10**400] * 4):
            with self.subTest(rates=rates), self.assertRaises(ValueError):
                chassis_velocity(rates)


if __name__ == "__main__":
    unittest.main()
