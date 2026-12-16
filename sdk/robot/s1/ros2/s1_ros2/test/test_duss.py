"""Bus frames of the simulated robot, against the decoder for the real one."""
import math
import struct
import sys
from pathlib import Path
from unittest import TestCase

S1 = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(S1))
from feedback import sensor_frame
from s1_ros2 import duss
from s1_ros2.simulation import Simulation


class TestDuss(TestCase):
    def test_frame(self):
        data = duss.frame(duss.SENSORS, 1234, 0x80, 0x48, 3, b'\1\2')
        # Receiver and sender are swapped in a request.
        request = bytearray(data[:-2])
        request[4], request[5] = data[5], data[4]
        request += struct.pack('<H', duss._crc(request, 0x3692, duss._CRC16))
        self.assertEqual(duss.parse(bytes(request)), (duss.SENSORS, 1234, 0x80, 0x48, 3, b'\1\2'))
        for i in range(len(request)):
            broken = bytearray(request)
            broken[i] ^= 4
            self.assertIsNone(duss.parse(bytes(broken)), i)

    def test_sensor_payload(self):
        sim = Simulation()
        sim.apply('wheels', rad_s=[1., 2., 3., 4.])
        sim.apply('gimbal', yaw=30., pitch=10.)
        sim.yaw = 1.
        value = sim.step(.2)
        data = sensor_frame(duss.sensor_payload(value))
        for key in ('esc', 'battery', 'status_raw'):
            self.assertEqual(data[key], value[key])
        for key in ('position_raw', 'velocity_raw', 'yaw_pitch_roll_raw'):
            for actual, expected in zip(data[key], value[key]):
                self.assertAlmostEqual(actual, expected, places=4)
        gimbal = data['gimbal']
        self.assertEqual((gimbal['raw1'], gimbal['raw2'], gimbal['raw3']), (20, 60, 20))
        self.assertAlmostEqual(gimbal['raw0']/10, 6-math.degrees(sim.yaw), delta=.06)
        self.assertEqual(list(sim.wheel_speed), [1., 2., 3., 4.])
        self.assertTrue(math.isnan(struct.unpack_from('<f', duss.sensor_payload(value, False), 2+96)[0]))

    def test_commands(self):
        rpm = [round(v*60/math.tau) for v in (2., -1., -3., 4.)]  # FR, -FL, -RL, RR
        for actual, expected in zip(duss.wheel_rates(struct.pack('<4h', *rpm)), (1., 2., 3., 4.)):
            self.assertAlmostEqual(actual, expected, delta=.053)
        led = bytes([63,0,0,0, 255,0, 0x73, 1,2,3,0, 250,0,250,0])
        self.assertEqual(duss.led_command(led), dict(zone='all', rgb=[1,2,3], effect='flash', mask=255, flash_hz=2))
