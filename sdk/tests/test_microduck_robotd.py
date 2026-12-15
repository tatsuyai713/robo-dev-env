import io
import json
import unittest

from robot.microduck.robotd import JOINTS, notifications


def frame(**fields):
    state = dict(joints=[0.] * len(JOINTS), targets=[0.] * len(JOINTS))
    state.update(fields)
    return json.dumps(dict(method="robot.state", params=state)).encode() + b"\n"


class RobotdFrames(unittest.TestCase):
    def test_optional_measurements(self):
        stream = io.BytesIO(frame() + frame(velocities=[], currents_ma=[]))
        states = notifications(stream)
        self.assertNotIn("velocities", next(states))
        self.assertEqual(next(states)["currents_ma"], [])
        with self.assertRaises(ConnectionError):
            next(states)

    def test_invalid_measurements(self):
        for fields in [
            dict(velocities=False), dict(currents_ma=None), dict(joints="a" * 15),
            dict(targets=[float("nan")] * 15), dict(joints=[True] * 15),
            dict(imu=dict(quat=[1, 0, 0, 0], gyro=[1, 2])),
            dict(odom=dict(position=[1, 2, 3], yaw=float("inf"))),
        ]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                next(notifications(io.BytesIO(frame(**fields))))

    def test_unterminated_frame(self):
        with self.assertRaises(ValueError):
            next(notifications(io.BytesIO(frame().rstrip())))
