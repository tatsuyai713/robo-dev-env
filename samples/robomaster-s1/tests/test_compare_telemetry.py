"""Host-only command tests with synthetic payloads and UART streams."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SDK = next((p/'sdk' for p in Path(__file__).resolve().parents if (p/'sdk/tools/s1-compare-telemetry').exists()), Path('/sdk'))
sys.path.insert(0, str(SDK))
from robot.s1.telemetry_stream import _crc


def motion(clock):
    data = bytearray(151)
    struct.pack_into('<4h4I', data, 10, 42, 34, 56, 78, *range(clock, clock+4))
    struct.pack_into('<f', data, 82, -1)
    struct.pack_into('<H', data, 141, 12000)
    return bytes(data)


def chassis(payload):
    data = bytearray(163)
    data[48:84] = payload[2:38]
    data[84:94] = payload[141:151]
    data[106:130] = payload[74:98]
    return bytes(data)


def packet(payload):
    header = bytes([85, len(payload)+13, 4])
    sender, receiver = (3, 9) if len(payload) == 163 else (9, 201)
    data = header + bytes([_crc(header, 119, 140), sender, receiver, 42, 0, 0, 72, 8]) + payload
    return data + _crc(data, 0x3692, 0x8408).to_bytes(2, 'little')


class CompareTest(unittest.TestCase):
    def compare(self, raw, expected=1, rows=None):
        if rows is None:
            rows = [motion(50), motion(100)]
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder)/'raw.bin'
            reference = Path(folder)/'motion.jsonl'
            trace.write_bytes(raw)
            reference.write_text(''.join(json.dumps({'value': {'payload_hex': data.hex()}})+'\n'
                                         for data in rows))
            result = subprocess.run([sys.executable, '-B', SDK/'tools/s1-compare-telemetry',
                                     trace, reference], capture_output=True, text=True)
            self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
            return json.loads(result.stdout)

    def test_distinct_samples(self):
        one, two = packet(motion(50)), packet(motion(100))
        self.assertTrue(self.compare(two+one, 0)['verified'])
        self.assertFalse(self.compare(one+one)['verified'])

    def test_mixed_layouts(self):
        aggregate = [motion(50), motion(100)]
        direct = list(map(chassis, aggregate))
        raw = b''.join(map(packet, direct))
        report = self.compare(raw, 0, rows=aggregate)
        self.assertEqual(report['vbus']['chassis163_frames'], 2)
        self.assertEqual(report['matched_unique_clocks'], 2)
        self.assertTrue(self.compare(raw, 0, rows=direct)['verified'])
        modified = bytearray(direct[0])
        modified[106] ^= 1
        self.assertEqual(self.compare(packet(modified))['vbus']['mismatch_imu'], 1)

    def test_headerless_chunks(self):
        for offset in (65515, 65520, 65503):
            report = self.compare(bytes(offset)+motion(100)[2:38])
            self.assertFalse(report['verified'])
            self.assertEqual(report['headerless_search']['complete_esc_examples'],
                             [dict(motion_line=2, esc_offset=offset, clocks_offset=offset+16)])

    def test_corrupt_and_partial(self):
        data = packet(motion(50))
        result = self.compare(data[:-1]+bytes([data[-1]^1])+data[:30])
        self.assertEqual(result['corrupt_duml_frames'], 1)
        self.assertFalse(result['verified'])

    def test_field_mismatch(self):
        for offset, field in [(10, 'angles'), (75, 'imu'), (141, 'battery')]:
            modified = bytearray(motion(50))
            modified[offset] ^= 1
            report = self.compare(packet(motion(50))+packet(motion(100))+packet(modified))
            self.assertEqual(report['mismatch_examples'][0]['differing_fields'], [field])

    def test_same_clock_never_combines_rows(self):
        a, b = bytearray(motion(50)), bytearray(motion(50))
        a[75] ^= 1
        b[141] ^= 1
        report = self.compare(packet(motion(50)), rows=[a,b])
        self.assertEqual(report['vbus']['mismatched'], 1)


if __name__ == '__main__':
    unittest.main()
