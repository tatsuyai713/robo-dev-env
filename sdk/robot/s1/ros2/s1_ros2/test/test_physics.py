from pathlib import Path
import unittest
import numpy as np
from s1_ros2.physics import Physics, mj


class TestPhysics(unittest.TestCase):
    def setUp(self):
        self.sim = Physics(path=Path(__file__).resolve().parents[1]/'models/s1.xml')
        self.addCleanup(self.sim.close)

    def test_imu_and_roller_forces(self):
        imu = self.sim.step(.02)['imu']
        np.testing.assert_allclose(imu['accel_raw'], [0, 0, -1], atol=1e-6)
        self.sim.apply('drive', vx=0., vy=.12, wz=0.)
        self.assertLess(self.sim.step(.02)['imu']['accel_raw'][1], -.01)
        self.sim.step(.5)
        self.assertGreater(self.sim.y, .05)
        self.assertAlmostEqual(self.sim.x, 0., places=4)
        self.assertEqual(np.sign(self.sim.data.qvel[3:7]).tolist(), [-1, 1, 1, -1])

    def test_render_size(self):
        # Larger than the offscreen buffer in models/s1.xml.
        self.assertEqual(self.sim.render(1280, 720).shape, (720, 1280, 3))

    def test_wall_contact(self):
        self.sim.data.qpos[0] = 1.82
        self.sim.apply('drive', vx=.14, vy=0., wz=0.)
        events = []
        for _ in range(35):
            self.sim.step(.02)
            if self.sim.contact:
                events.append(self.sim.contact['walls'])
        self.assertEqual(events, [['east']])
        self.assertLess(abs(self.sim.data.qvel[0]), .001)

    def test_optical_axis_tracks_pose_and_rate_expires(self):
        initial = self.sim.data.cam_xmat.copy()
        self.sim.apply('gimbal', yaw=30., pitch=10.)
        self.sim.step(.6)
        self.assertFalse(np.allclose(initial, self.sim.data.cam_xmat))
        np.testing.assert_allclose(self.sim.gimbal, [9., 3.], atol=.15)
        self.sim.step(.5)
        np.testing.assert_allclose(self.sim.gimbal, [9., 3.], atol=.15)

    def test_snapshot_moves_on_from_the_last_step(self):
        # A 30 Hz camera falls between the 50 Hz steps.
        self.sim.apply('drive', vx=.14, vy=0., wz=0.)
        self.sim.step(1.)
        data, start = mj.MjData(self.sim.model), self.sim.data.qpos[0]
        for age, distance in ((0., 0.), (.01, .0014), (9., .0056), (-1., 0.)):
            self.sim.snapshot(data, self.sim.stepped+age)
            self.assertAlmostEqual(data.qpos[0]-start, distance, places=4)
        self.assertEqual(self.sim.data.qpos[0], start)
