"""Run from the repository root with PYTHONPATH=sdk python3 -m unittest discover -s samples/robomaster-s1/tests."""
import json
import struct
import unittest

from robot.s1.feedback import decode_feedback, servo_channels


class FeedbackTests(unittest.TestCase):
    def test_gimbal_only_after_restart(self):
        from robot.s1.feedback import sensor_frame
        payload = bytearray(151)
        payload[114] = 42
        frame = sensor_frame(bytes(payload))
        self.assertFalse(frame['chassis_valid'])
        self.assertEqual(frame['chassis_reason'], 'no_chassis_data')
        self.assertEqual(frame['gimbal']['raw0'], 42)
        payload[18] = 1
        self.assertTrue(sensor_frame(bytes(payload))['chassis_valid'])

    def test_signed_raw(self):
        p = bytes.fromhex("000a 0080 ffff 0100 ff7f fe")
        self.assertEqual(decode_feedback("4808", p), dict(
            kind="gimbal", payload_hex=p.hex(), raw0=-32768, raw1=-1,
            raw2=1, raw3=32767, flag=254))

    def test_odometry(self):
        p = struct.pack("<2x3h2xBx f10x9f", -1, 2, -3, 79, float("nan"),
                        0, 1, -2, 3.25, 4, 5, 6, 7, float("inf"))
        result = decode_feedback("4808", p)
        self.assertEqual(result, dict(
            kind="odometry", payload_hex=p.hex(), i0=-1, i1=2, i2=-3,
            battery_percent=79, heading_like=None, floats=[0, 1, -2, 3.25, 4, 5, 6, 7, None]))
        json.dumps(result, allow_nan=False)

    def test_stats_with_optional_extension(self):
        for suffix in (b"", b"ext"):
            p = bytes.fromhex("00000000 ffffffff 01020000") + suffix
            self.assertEqual(decode_feedback("3f03", p), dict(
                kind="stats", payload_hex=p.hex(), driving_distance_m=4294967295,
                driving_time_sec=513))

    def test_vbus_device_order_and_signs(self):
        p = (bytes([2, 9])
             + struct.pack("<8h", -32768, 2, -3, 4, 5, -6, 7, 32767)
             + struct.pack("<4I", 1, 2, 3, 4294967295) + bytes([4, 3, 2, 1])
             + struct.pack("<18f", *range(18)) + bytes.fromhex("010203fe")
             + struct.pack("<4h", -4, 2, 0, -1) + bytes([11, 12, 13])
             + struct.pack("<8h", -1, 2, 3, 4, 5, 6, 7, -8)
             + struct.pack("<HhiBB", 50000, -12, -300000, 66, 128))
        self.assertEqual(decode_feedback("vbus", p), dict(
            kind="vbus", payload_hex=p.hex(), mode=2, msg_id=9,
            esc=dict(speed_raw=[-32768, 2, -3, 4], angle_raw=[5, -6, 7, 32767],
                     time_raw=[1, 2, 3, 4294967295], status_raw=[4, 3, 2, 1]),
            position_raw=[0, 1, 2], velocity_raw=[3, 4, 5, 6, 7, 8],
            imu=dict(accel_raw=[9, 10, 11], gyro_raw=[12, 13, 14]),
            yaw_pitch_roll_raw=[15, 16, 17], status_raw=0xfe030201,
            gimbal=dict(raw0=-4, raw1=2, raw2=0, raw3=-1, flag=11), stick_raw=12,
            servo=dict(mask=13, present=[True, False, True, True], speed_raw=[-1, 2, 3, 4], angle_raw=[5, 6, 7, -8]),
            battery=dict(voltage_raw=50000, temp_raw=-12, current_raw=-300000,
                         percent=66, status_raw=128)))

    def test_vbus_nonfinite(self):
        p = bytes(38) + struct.pack("<18f", *([float("nan"), float("-inf"), float("inf")] * 6)) + bytes(41)
        result = decode_feedback("vbus", p)
        self.assertEqual(result["position_raw"], [None] * 3)
        self.assertEqual(result["imu"]["gyro_raw"], [None] * 3)
        self.assertEqual(result["yaw_pitch_roll_raw"], [None] * 3)
        json.dumps(result, allow_nan=False)

    def test_servo_channels_all_masks(self):
        words = struct.pack("<8h", -32768, -1, 0, 32767, 32767, 7, 0, -32768)
        channels = [
            dict(id=1, speed_raw=-32768, angle_raw=32767),
            dict(id=2, speed_raw=-1, angle_raw=7),
            dict(id=3, speed_raw=0, angle_raw=0),
            dict(id=4, speed_raw=32767, angle_raw=-32768),
        ]
        for mask in range(256):
            with self.subTest(mask=mask):
                p = bytes(124) + bytes([mask]) + words + bytes(10)
                decoded = decode_feedback("vbus", p)
                expected = [ch if mask & bit else None
                            for ch, bit in zip(channels, (1, 2, 4, 8))]
                self.assertEqual(servo_channels(p), expected)
                self.assertEqual(servo_channels(decoded), expected)
                self.assertEqual(decoded["servo"]["mask"], mask)
                self.assertEqual(decoded["servo"]["speed_raw"], [-32768, -1, 0, 32767])
                self.assertEqual(decoded["servo"]["angle_raw"], [32767, 7, 0, -32768])

    def test_servo_channels_malformed(self):
        for invalid in (None, bytes(150), bytes(152), {"kind": "stats"}, {"kind": "vbus"}):
            with self.assertRaises(ValueError):
                servo_channels(invalid)
        for key, value in (("mask", 256), ("mask", True), ("speed_raw", [0] * 3),
                           ("angle_raw", [32768] * 4)):
            decoded = decode_feedback("vbus", bytes(151))
            decoded["servo"][key] = value
            with self.assertRaises(ValueError):
                servo_channels(decoded)

    def test_tof(self):
        self.assertEqual(decode_feedback("tof", bytes.fromhex("010000ff0123"))["distance_raw"], 291)
        self.assertIsNone(decode_feedback("tof", bytes.fromhex("010000000123"))["distance_raw"])
        with self.assertRaises(ValueError):
            decode_feedback("tof", bytes(5))

    def test_sensor_fields(self):
        from robot.s1.feedback import sensor_frame
        p = bytearray(151)
        struct.pack_into("<I4hBB", p, 110, 0x141, 0, -32, 102, 0, 0, 2)
        v = sensor_frame(bytes(p))
        self.assertEqual(v['gimbal_deg'], dict(pitch=-3.2, yaw=10.2))
        self.assertEqual(v['stick_bits'], dict(chassis=False,gimbal=True))
        self.assertEqual({k for k,x in v['chassis_flags'].items() if x},
                         {'static','impact_x','impact_z'})
        self.assertEqual(v['servo_channels'],[None]*4)

    def test_contact_flags(self):
        from robot.s1.feedback import chassis_flags
        for status in range(2048):
            flags = chassis_flags(status)
            self.assertEqual(flags['hill_static'], bool(status & 1024))
            self.assertEqual(flags['slp_output'], flags['hill_static'])
            self.assertEqual([flags['impact_'+axis] for axis in 'xyz'],
                             [bool(status & bit) for bit in (64,128,256)])
        for invalid in (True, -1, 2**32, None):
            with self.assertRaises(ValueError):
                chassis_flags(invalid)

    def test_contact_edges(self):
        from robot.s1.feedback import ChassisContactTracker
        tracker = ChassisContactTracker(max_gap_ns=50)
        def sample(t, status):
            return tracker.update(dict(status_raw=status, chassis_valid=True), t)
        self.assertIsNone(sample(0, 1))
        self.assertEqual(sample(10, 192), dict(source='chassis_status', mono_ns=10,
                         status_raw=192, axes=['x','y'], contact=True, bump=False))
        self.assertIsNone(sample(20, 192))
        self.assertEqual(sample(30, 448), dict(source='chassis_status', mono_ns=30,
                         status_raw=448, axes=['z'], contact=False, bump=True))
        self.assertIsNone(sample(40, 1))
        self.assertEqual(sample(50, 320)['axes'], ['x','z'])
        self.assertIsNone(sample(60, 0))
        self.assertIsNone(sample(200, 128))
        self.assertIsNone(tracker.update(dict(chassis_valid=False), 210))
        self.assertIsNone(sample(220, 64))
        self.assertIsNone(sample(205, 128))
        self.assertIsNone(tracker.update(None, 240))
        with self.assertRaises(ValueError):
            sample(-1, 0)

    def test_acceleration_change(self):
        from robot.s1.feedback import AccelerationChange
        tracker=AccelerationChange()
        def sample(x,ms,valid=True):
            return tracker.update(dict(chassis_valid=valid,imu=dict(accel_raw=[x,0,-1])),ms*1000000)
        self.assertIsNone(sample(0,0))
        self.assertIsNone(sample(.003,20))
        self.assertFalse(sample(.045,40)['confirmed'])
        self.assertIsNone(sample(0,60))
        self.assertIsNone(sample(.1,300))
        self.assertIsNone(sample(0,320,False))
        self.assertIsNone(sample(.2,340))
        self.assertIsNone(sample(None,360))
        self.assertIsNone(sample(0,380))
        with self.assertRaises(ValueError):
            AccelerationChange(0)

    def test_impact(self):
        from robot.s1.feedback import impact_event
        for index,loc in enumerate(('rear','front','left','right','upper_left','upper_right'),1):
            packet=bytes([16*index+3,0,255])
            self.assertEqual(impact_event(packet),dict(sensor_id=index,location=loc,
                             type_raw=3,payload_hex=packet.hex()))
        self.assertIsNone(impact_event(bytes([255]))['location'])
        with self.assertRaises(ValueError):
            impact_event(b'')

    def test_ir_hit(self):
        from robot.s1.feedback import ir_hit_event
        for index,loc in enumerate(('rear','front','left','right','upper_left','upper_right'),1):
            packet=bytes([0x23,index,4])
            self.assertEqual(ir_hit_event(packet),dict(sensor_id=index,location=loc,skill_id=2,
                             role_id=3,ir_pin=4,payload_hex=packet.hex()))
        self.assertIsNone(ir_hit_event(bytes([0,9,0,7]))['location'])
        for short in (b'', b'\x01\x02', None):
            with self.assertRaises(ValueError):
                ir_hit_event(short)

    def test_invalid(self):
        for kind, length in (("4808", 10), ("4808", 11), ("4808", 61),
                             ("4808", 63), ("3f03", 11), ("unknown", 62),
                             ("vbus", 150), ("vbus", 152)):
            with self.subTest(kind=kind, length=length), self.assertRaises(ValueError):
                decode_feedback(kind, bytes(length))


if __name__ == "__main__":
    unittest.main()
