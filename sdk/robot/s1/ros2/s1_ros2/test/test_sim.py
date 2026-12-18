import json
import math
import unittest

from s1_ros2.simulation import Simulation


class TestSimulation(unittest.TestCase):
    def setUp(self):
        self.sim = Simulation()

    def test_gimbal_speed_expires(self):
        self.sim.apply('gimbal', yaw=30., pitch=10.)
        value = self.sim.step(.1)
        self.assertAlmostEqual(value['gimbal_deg']['yaw'], 3.)
        self.assertAlmostEqual(value['gimbal_deg']['pitch'], 1.)
        value = self.sim.step(1.)  # The command expires 0.3 s after it was applied.
        self.assertAlmostEqual(value['gimbal_deg']['yaw'], 9.)
        self.assertAlmostEqual(self.sim.step(1.)['gimbal_deg']['yaw'], 9.)
        self.sim.apply('gimbal', yaw=-180., pitch=180.)
        for _ in range(20):
            self.sim.apply('gimbal', yaw=-180., pitch=180.)
            value = self.sim.step(.2)
        self.assertEqual(value['gimbal_deg'], dict(yaw=-250., pitch=35.))
        self.sim.apply('gimbal_stop')
        self.assertEqual(self.sim.step(.2)['gimbal_deg'], dict(yaw=-250., pitch=35.))
        for bad in (dict(yaw=181., pitch=0.), dict(yaw=math.nan, pitch=0.), dict(yaw='1', pitch=0.)):
            with self.assertRaises(ValueError):
                self.sim.apply('gimbal', **bad)

    def test_blaster_is_counted_only(self):
        self.sim.apply('fire', kind='ir', count=2)
        self.sim.apply('fire', kind='gel')
        self.assertEqual(self.sim.shots, dict(ir=2, gel=1))
        self.sim.apply('blaster_led', brightness=128)
        self.assertEqual(self.sim.blaster_led, 128)
        self.sim.apply('blaster_led', brightness=128, effect='off')
        self.assertEqual(self.sim.blaster_led, 0)
        for op, fields in (('fire', dict(kind='water')), ('fire', dict(kind='ir', count=6)),
                           ('blaster_led', dict(brightness=256))):
            with self.assertRaises(ValueError):
                self.sim.apply(op, **fields)

    def test_stationary(self):
        value = self.sim.step(.02)
        self.assertEqual(value['status_raw'], 1)
        self.assertEqual(value['esc']['time_raw'], [20]*4)
        self.assertEqual(value['imu']['accel_raw'], [0., 0., -1.])
        self.assertEqual(value['battery']['percent'], 100)
        self.assertLess(value['battery']['current_raw'], 0)
        json.dumps(value, allow_nan=False)

    def test_forward_stop(self):
        self.sim.apply('drive', vx=.1, vy=0., wz=0.)
        value = self.sim.step(1.)
        self.assertAlmostEqual(self.sim.x, .1)
        self.assertEqual(value['esc']['speed_raw'], [19, -19, -19, 19])
        self.assertEqual(value['velocity_raw'], [.1, 0., 0., .1, 0., 0.])
        self.assertGreater(value['imu']['accel_raw'][0], 0.)
        self.sim.apply('stop')
        stopped = self.sim.step(.1)
        self.assertEqual(stopped['esc']['angle_raw'], value['esc']['angle_raw'])
        self.assertLess(stopped['imu']['accel_raw'][0], 0.)
        self.assertEqual(stopped['status_raw'], 1)

    def test_lateral_wheels(self):
        self.sim.apply('wheels', rad_s=[-2., 2., 2., -2.])
        value = self.sim.step(1.)
        self.assertAlmostEqual(self.sim.y, .1)
        self.assertEqual(value['position_raw'], [0., -.1, 0.])
        self.assertEqual(value['esc']['speed_raw'], [19, 19, -19, -19])
        self.assertEqual(value['velocity_raw'][4], -.1)

    def test_arc_is_independent_of_timestep(self):
        other = Simulation()
        for sim in (self.sim, other):
            sim.apply('drive', vx=.1, vy=0., wz=.25)
        value = self.sim.step(2*math.pi)
        for _ in range(100):
            other.step(2*math.pi/100)
        self.assertAlmostEqual(self.sim.x, .4)
        self.assertAlmostEqual(self.sim.y, .4)
        self.assertAlmostEqual(self.sim.yaw, math.pi/2)
        self.assertAlmostEqual(value['yaw_pitch_roll_raw'][0], -90.)
        self.assertAlmostEqual(value['imu']['gyro_raw'][2], -.25)
        self.assertAlmostEqual(self.sim.x, other.x)
        self.assertAlmostEqual(self.sim.y, other.y)

    def test_collision_all_walls(self):
        for wall, dx, dy, bit in [('east',1,0,64), ('west',-1,0,64),
                                  ('north',0,1,128), ('south',0,-1,128)]:
            sim = Simulation()
            sim.apply('drive', vx=.1*dx, vy=.1*dy, wz=0.)
            value = sim.step(30.)
            self.assertEqual((sim.x, sim.y), (dx*sim.limit, dy*sim.limit))
            self.assertEqual(sim.contact['walls'], [wall])
            self.assertEqual(value['status_raw'], 1 | bit)
            self.assertEqual(value['esc']['speed_raw'], [0]*4)
            sim.apply('drive', vx=.1*dx, vy=.1*dy, wz=0.)
            self.assertEqual(sim.step(.05)['status_raw'], 1)
            self.assertIsNone(sim.contact)
            sim.apply('drive', vx=-.1*dx, vy=-.1*dy, wz=0.)
            sim.step(1.)
            sim.apply('drive', vx=.1*dx, vy=.1*dy, wz=0.)
            sim.step(1.)
            self.assertEqual(sim.contact['walls'], [wall])

    def test_corner_and_encoders_freeze(self):
        self.sim.apply('drive', vx=.1, vy=.1, wz=0.)
        first = self.sim.step(20.)
        self.assertEqual(self.sim.contact['axes'], ['x','y'])
        self.assertEqual(first['status_raw'], 193)
        second = self.sim.step(.2)
        self.assertEqual(second['esc']['angle_raw'], first['esc']['angle_raw'])
        self.assertEqual(second['velocity_raw'], [0.]*6)
        self.assertIsNone(self.sim.contact)

    def test_all_display_phases(self):
        for effect in ('on', 'flash', 'breathe', 'off'):
            self.sim.apply('led', zone='all', rgb=[60,180,245], effect=effect, flash_hz=2)
            for _ in range(100):
                self.sim.step(.02)
                colors = set(self.sim.leds.values())
                for strip in self.sim.segments.values():
                    self.assertEqual(len(strip), 8)
                    colors.update(strip)
                self.assertEqual(len(colors), 1)
        self.sim.apply('led', zone='upper_left', rgb=[40,50,30], effect='on', mask=129)
        self.assertEqual(self.sim.segments['upper_left'], [(40,50,30)]+[(0,0,0)]*6+[(40,50,30)])
        self.assertEqual(self.sim.segments['upper_right'], [(0,0,0)]*8)

    def test_led_and_tone(self):
        self.sim.apply('led', zone='chassis', rgb=[200,100,0], effect='flash', flash_hz=2)
        self.assertEqual(self.sim.leds['rear'], (200,100,0))
        self.sim.step(.25)
        self.assertEqual(self.sim.leds['front'], (0,0,0))
        self.sim.step(.25)
        self.assertEqual(self.sim.leds['front'], (200,100,0))
        self.sim.apply('led', zone='upper', rgb=[200,100,0], effect='on', mask=15)
        self.assertEqual(self.sim.leds['upper_left'], (100,50,0))
        self.sim.apply('tone', note='c')
        self.assertEqual(self.sim.note, 'c')

    def test_bad_inputs_stop_motion(self):
        self.sim.apply('wheels', rad_s=[2]*4)
        with self.assertRaises(ValueError):
            self.sim.apply('wheels', rad_s=[float('nan')]*4)
        self.assertEqual(self.sim.step(.1)['esc']['speed_raw'], [0]*4)
        component = 1.5 / math.sqrt(2)
        self.sim.apply('drive', vx=component, vy=component, wz=math.pi/2)
        self.assertGreater(max(self.sim._rates),48.)
        for x,y,w in [(1.1,1.1,0.),(0.,0.,1.58),(0.,float('nan'),0.)]:
            with self.assertRaises(ValueError):
                self.sim.apply('drive', vx=x, vy=y, wz=w)
            self.assertEqual(self.sim._rates, (0.,)*4)
        for value in (0., -.1, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                self.sim.step(value)


if __name__ == '__main__':
    unittest.main()
