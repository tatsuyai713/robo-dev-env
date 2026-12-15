import struct
import unittest

from robot.s1.can_telemetry import CanTelemetry
from robot.s1.telemetry_stream import _crc, decode_chassis163


# First complete chassis push from the L1860 UART trace. Only CAN fragmentation
# is simulated here, so this test does not imply a live CAN capture.
UART = bytes.fromhex(
    '55b004b8030912db2048080000e4871100dfd37a440000000000000000000000'
    '00000030af67bad736cdba000000005b7b6aba176bccba00000000ffff000002'
    '000300904cf243ed70161fbc840a00b7840a00b9840a00ba840a00000000003b'
    '2f290182fcffff57008582983ec53086bd00000000615a613b2418c13b97ca7f'
    'bfcdcf223b964f4f3b5809feba010000008257c83eb8bc8bbe2aacc8be000000'
    '00000000000000000000000000007133'
)


def packet(size=111, sender=3, receiver=9, flags=0, op=8, version=1):
    raw = bytearray(size)
    raw[:3] = bytes([85, size, version << 2])
    raw[3] = _crc(raw[:3], 0x77, 0x8c)
    raw[4:11] = bytes([sender, receiver, 0xcd, 0xab, flags, 72, op])
    if size == 111:
        struct.pack_into('<4h4h4I', raw, 21, -32768, -2, 3, 32767, 8, 10, 12, 14,
                         4294967295, 32, 45, 91)
        struct.pack_into('<6f', raw, 69, 0.25, -0.5, -1, 1, 2, 3)
        struct.pack_into('<3f', raw, 97, -10, 30, float('nan'))
    raw[-2:] = _crc(raw[:-2], 0x3692, 0x8408).to_bytes(2, 'little')
    return bytes(raw)


def replay(stream, buf, width=8):
    result = []
    for index in range(0, len(buf), width):
        result.extend(stream.feed(0x202, buf[index:index+width]))
        stream.feed(0x203, b'\x55')
    return result


class CanTelemetryTests(unittest.TestCase):
    def test_111(self):
        for dlc in range(1, 9):
            row, = replay(CanTelemetry(), packet(), dlc)
            self.assertEqual(row['wire_seq'], 0xabcd)
            v = row['value']
            self.assertEqual(v['esc'], dict(speed_raw=[-32768, -2, 3, 32767],
                                            angle_raw=[8, 10, 12, 14],
                                            time_raw=[4294967295, 32, 45, 91]))
            self.assertEqual(v['imu']['accel_raw'], [.25, -.5, -1])
            self.assertEqual(v['imu']['gyro_raw'], [1, 2, 3])
            self.assertEqual(v['yaw_pitch_roll_raw'], [-10, 30, None])
            self.assertNotIn('battery', v)
            self.assertNotIn('status_raw', v)
            self.assertTrue(v['chassis_valid'])

    def test_uart(self):
        row, = replay(CanTelemetry(), UART)
        self.assertEqual(row['value'], decode_chassis163(UART[11:-2]))
        self.assertEqual(row['value']['esc']['time_raw'], [689340, 689335, 689337, 689338])
        self.assertEqual(row['value']['battery']['percent'], 87)

    def test_reassembly(self):
        stream = CanTelemetry()
        wrong_crc = UART[:-1]+bytes([UART[-1] ^ 1])
        wrong_head = UART[:3]+b'\0'+UART[4:]
        damaged = UART[:32]+UART[40:]
        result = replay(stream, b'noise'+wrong_head+wrong_crc+damaged+packet()+UART)
        self.assertEqual([r['value']['kind'] for r in result], ['chassis111', 'chassis163'])
        self.assertEqual(stream.corrupt, 2)
        self.assertFalse(stream.pending)

    def test_reject(self):
        stream = CanTelemetry()
        for bad in [packet(sender=4), packet(receiver=10), packet(flags=128),
                    packet(flags=1), packet(op=9), packet(version=2), packet(size=110),
                    packet(size=164), packet(size=56)]:
            self.assertEqual(replay(stream, bad), [])
        for invalid in [b'', bytes(9), 8, '1234']:
            with self.assertRaises(ValueError):
                stream.feed(0x202, invalid)
        replay(stream, UART[:14])
        stream.reset()
        self.assertFalse(stream.pending)


if __name__ == '__main__':
    unittest.main()
