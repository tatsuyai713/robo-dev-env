"""Receive-only classic CAN reassembly for RoboMaster S1 chassis measurements."""
import struct

from .feedback import _number
from .telemetry_stream import _crc, decode_chassis163


# The 111-byte offsets are relative to the DUML sync byte, not the payload.
# Source: RoboStackS1 micro-ROS, case ID_0x202, length 0x6F
# https://github.com/RoboMasterS1Challenge/robostacks1/blob/00bdd32154fc7cbe21a06779801bb7a06b991760/RoboStackS1_micro-ros/RoboStackS1_micro-ros.ino#L1420-L1590
def _decode_111(frame):
    def floats(offset):
        return [_number(v) for v in struct.unpack_from('<3f', frame, offset)]

    speed = struct.unpack_from('<4h', frame, 21)
    angle = struct.unpack_from('<4h', frame, 29)
    clocks = struct.unpack_from('<4I', frame, 37)
    valid = any(frame[21:53]) or any(frame[69:93]) or any(frame[97:109])
    return dict(kind='chassis111', payload_hex=frame[11:-2].hex(),
                esc=dict(speed_raw=list(speed), angle_raw=list(angle), time_raw=list(clocks)),
                imu=dict(accel_raw=floats(69), gyro_raw=floats(81)),
                yaw_pitch_roll_raw=floats(97),
                chassis_valid=valid, chassis_reason=None if valid else 'no_chassis_data')


class CanTelemetry:
    """Feed standard CAN data frames, one source per instance.

    Supply only the DLC bytes (no driver padding). Other CAN IDs are ignored.
    A dropped fragment can invalidate one DUML frame. Both CRCs are checked
    before dispatch. Call reset after reconnecting or changing captures.
    """

    def __init__(self):
        self.pending = bytearray()
        self.corrupt = 0

    def reset(self):
        self.pending.clear()
        self.corrupt = 0

    def feed(self, can_id, data):
        if can_id != 0x202:
            return []
        if not isinstance(data, (bytes, bytearray, memoryview)) or not 1 <= len(data) <= 8:
            raise ValueError('CAN data requires 1..8 bytes')
        data = bytes(data)
        if len(data) > 8:
            raise ValueError('CAN data requires 1..8 bytes')
        buf = self.pending
        buf.extend(data)
        records = []
        while buf:
            start = buf.find(b'\x55')
            if start < 0:
                buf.clear()
                break
            if start:
                del buf[:start]
            if len(buf) < 4:
                break
            field = int.from_bytes(buf[1:3], 'little')
            size = field & 1023
            if field >> 10 != 1 or size < 13 or _crc(buf[:4], 0x77, 0x8c):
                del buf[0]
                continue
            if len(buf) < size:
                break
            frame = bytes(buf[:size])
            if _crc(frame, 0x3692, 0x8408):
                self.corrupt += 1
                del buf[0]
                continue
            del buf[:size]
            # Skip ACKs, encrypted frames, other routes and other commands.
            if frame[4:6] != b'\x03\x09' or frame[8] & 0x87 or frame[9:11] != b'\x48\x08':
                continue
            if size == 111:
                value = _decode_111(frame)
            elif size == 176 and frame[11] == 0:
                try:
                    value = decode_chassis163(frame[11:-2])
                except ValueError:
                    continue
            else:
                continue
            records.append(dict(sender=frame[4], receiver=frame[5],
                                wire_seq=int.from_bytes(frame[6:8], 'little'), value=value))
        return records
