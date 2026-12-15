import unittest
import struct
from robot.s1.telemetry_stream import TelemetryStream, _crc, decode_chassis163


def packet(payload, op=8, sender=9, receiver=201, flags=0):
    header = bytes([85, 13+len(payload), 4])
    data = header + bytes([_crc(header,119,140),sender,receiver,42,0,flags,72,op]) + payload
    return data + _crc(data,0x3692,0x8408).to_bytes(2,'little')


class StreamTest(unittest.TestCase):
    def test_chassis163(self):
        raw = bytearray(163)
        struct.pack_into('<I', raw, 2, 1148900)
        self.assertFalse(decode_chassis163(raw)['chassis_valid'])
        struct.pack_into('<6f', raw, 24, 1,2,3,4,5,6)
        struct.pack_into('<4h4h4I4B', raw, 48, -1,0,2,3, 19600,17394,28909,7958,
                         689340,689335,689337,689338, 0,0,0,0)
        struct.pack_into('<HhiBB', raw, 84, 12091,297,-894,87,0)
        struct.pack_into('<3f6fI3f', raw, 94, 7,8,9, 0,0,-1, 10,11,12, 1, 13,14,15)
        data = decode_chassis163(bytes(raw))
        self.assertEqual(data['payload_hex'], raw.hex())
        self.assertEqual(data['time_ms'], 1148900)
        self.assertEqual(data['velocity_raw'], [1,2,3,4,5,6])
        self.assertEqual(data['position_raw'], [7,8,9])
        self.assertEqual(data['esc']['time_raw'], [689340,689335,689337,689338])
        self.assertEqual(data['esc']['angle_raw'], [19600,17394,28909,7958])
        self.assertEqual(data['battery']['current_raw'], -894)
        self.assertEqual(data['imu']['accel_raw'], [0,0,-1])
        self.assertEqual(data['imu']['gyro_raw'], [10,11,12])
        self.assertEqual(data['status_raw'], 1)
        self.assertEqual(data['yaw_pitch_roll_raw'], [13,14,15])
        switched = raw[:48]+raw[84:94]+raw[48:84]+raw[94:]
        switched[1]=1
        other=decode_chassis163(switched)
        self.assertEqual(other['esc'], data['esc'])
        self.assertEqual(other['battery'], data['battery'])
        self.assertEqual(other['esc_offset'],58)
        switched[48:58]=bytes(10)
        with self.assertRaises(ValueError):
            decode_chassis163(switched)
        self.assertNotIn('gimbal', data)
        with self.assertRaises(ValueError):
            decode_chassis163(bytes(162))
        stream = TelemetryStream()
        self.assertFalse(stream.feed(packet(raw) + packet(raw, sender=3, receiver=9, flags=128)))
        raw[1] = 1
        self.assertEqual(stream.feed(packet(raw,sender=3,receiver=9))[0]['value']['msg_id'],1)
        raw[1] = 0
        packet163 = packet(raw, sender=3, receiver=9)
        self.assertFalse(stream.feed(packet163[:123]))
        self.assertEqual(stream.feed(packet163[123:])[0]['value'], data)

    def test_fragmented(self):
        frame = packet(bytes(18)+b'\x01'+bytes(132))
        for n in range(len(frame)):
            stream = TelemetryStream()
            self.assertFalse(stream.feed(b'noise'+frame[:n]))
            rows = stream.feed(frame[n:]+frame)
            self.assertEqual(len(rows),2)
            self.assertTrue(rows[0]['value']['chassis_valid'])
            self.assertEqual(rows[0]['wire_seq'],42)

    def test_resync(self):
        stream = TelemetryStream()
        data = packet(bytes(151))
        rows = stream.feed(data[:-2]+b'xx'+packet(bytes(151),7)+packet(b'x')+data)
        self.assertEqual(stream.corrupt,1)
        self.assertEqual(sum(stream.types.values()),3)
        self.assertEqual(len(rows),1)
        self.assertFalse(rows[0]['value']['chassis_valid'])


if __name__ == '__main__':
    unittest.main()
