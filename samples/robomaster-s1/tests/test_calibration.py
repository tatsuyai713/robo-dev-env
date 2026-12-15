import unittest

from robot.s1.calibration import analyze_wheel


def trial(slot=2, step=64, count=40, period=1024):
    result = []
    for i in range(count):
        row = dict(time_raw=[(0xffffff00 + 20*i) % (1 << 32)] * 4,
                   angle_raw=[5, 16, 27, 38], speed_raw=[0]*4)
        row["angle_raw"][slot] = (500 + step*i) % period
        row["speed_raw"][slot] = 20 if step > 0 else -20
        result.append(row)
    return result


class CalibrationTest(unittest.TestCase):
    def test_slots_sign_and_wrap(self):
        for slot in range(4):
            for sign in (-1, 1):
                rows = trial(slot, sign*64)
                rows.insert(3, rows[2])
                out = analyze_wheel(iter(rows))
                self.assertEqual((out["slot"], out["sign"]), (slot, sign))
                self.assertEqual(out["counts_per_rev"], 1024)
                self.assertEqual(out["fresh_samples"], 40)
                self.assertFalse(out["physical_verified"])

    def test_limited_travel(self):
        for n in (8, 16):
            result = analyze_wheel(trial(count=n))
            self.assertIsNone(result["counts_per_rev"])

    def test_missing_conflicting_and_stale(self):
        for key, value in (("time_raw", 1), ("time_raw", 0xffffff00),
                           ("speed_raw", True), ("angle_raw", -1)):
            rows = trial()
            rows[1][key][2] = value
            with self.assertRaises(ValueError):
                analyze_wheel(rows)
        for rows in ([], trial(count=5), trial()[:1]*50, trial(step=0)):
            with self.assertRaises(ValueError):
                analyze_wheel(rows)

    def test_ambiguous(self):
        for key in ("angle_raw", "speed_raw"):
            rows = trial()
            for row in rows:
                row[key][1] = row[key][2]
            with self.assertRaises(ValueError):
                analyze_wheel(rows)
        rows = trial()
        for row in rows[20:]:
            row["speed_raw"][2] *= -1
        with self.assertRaises(ValueError):
            analyze_wheel(rows)


if __name__ == "__main__":
    unittest.main()
