"""Offline DUML v1 stream analysis. No port access, writes or subscriptions."""
from collections import Counter
import struct
from .feedback import _number, sensor_frame, chassis_flags


def chassis_offsets(payload):
    """Return ESC and battery offsets for either observed 50 Hz field order."""
    options=[]
    for esc, battery in ((48,84),(58,48)):
        mv,temp,_,percent,_ = struct.unpack_from('<HhiBB',payload,battery)
        clocks = struct.unpack_from('<4I',payload,esc+16)
        if (7000<=mv<=16000 and -500<=temp<=1200 and percent<=100 and
                all(abs((v-u+2**31)%2**32-2**31)<=100 for v in clocks for u in clocks)):
            options.append((esc,battery))
    if len(options)!=1:
        raise ValueError('unrecognized or ambiguous chassis layout')
    return options[0]


def decode_chassis163(payload: bytes) -> dict:
    """Decode the S1's 163-byte chassis push, keeping the native raw payload.

    ESC slots and units follow sensor_frame. Do not generate placeholders
    for fields supplied by other modules in HDVT's 151-byte aggregate.
    """
    if len(payload) != 163:
        raise ValueError('chassis push requires exactly 163 bytes')
    def floats(offset, count):
        return [_number(x) for x in struct.unpack_from(f'<{count}f', payload, offset)]
    valid = any(payload[24:146])
    e,b=chassis_offsets(payload) if valid else (48,84)
    esc = struct.unpack_from('<4h4h4I4B', payload, e)
    voltage, temp, current, percent, battery_status = struct.unpack_from('<HhiBB', payload, b)
    status, = struct.unpack_from('<I', payload, 130)
    return dict(kind='chassis163', esc_offset=e if valid else None, payload_hex=payload.hex(), mode=payload[0], msg_id=payload[1],
                time_us=struct.unpack_from('<I', payload, 6)[0],
                time_ms=struct.unpack_from('<I', payload, 2)[0],
                esc=dict(speed_raw=list(esc[:4]), angle_raw=list(esc[4:8]),
                         time_raw=list(esc[8:12]), status_raw=list(esc[12:16])),
                position_raw=floats(94, 3), velocity_raw=floats(24, 6),
                imu=dict(accel_raw=floats(106, 3), gyro_raw=floats(118, 3)),
                yaw_pitch_roll_raw=floats(134, 3), status_raw=status, chassis_flags=chassis_flags(status),
                battery=dict(voltage_raw=voltage, temp_raw=temp, current_raw=current,
                             percent=percent, status_raw=battery_status),
                chassis_valid=valid, chassis_reason=None if valid else 'no_chassis_data')


def _crc(data, value, polynomial):
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (polynomial if value & 1 else 0)
    return value


class TelemetryStream:
    """Count validated message types and decode only known motion pushes.

    A UART trace can carry other layouts. Never infer a VBUS record from
    length alone. The original bytes of unrelated records are not retained.
    """
    def __init__(self):
        self.pending = bytearray()
        self.types = Counter()
        self.corrupt = 0

    def feed(self, chunk):
        self.pending.extend(chunk)
        buf = self.pending
        records = []
        offset = 0
        while offset < len(buf):
            start = buf.find(b'\x55', offset)
            if start < 0:
                offset = len(buf)
                break
            offset = start
            if len(buf)-start < 4:
                break
            field = int.from_bytes(buf[start+1:start+3], 'little')
            size = field & 1023
            if field >> 10 != 1 or size < 13 or _crc(buf[start:start+4], 0x77, 0x8c):
                offset += 1
                continue
            if len(buf)-start < size:
                break
            frame = bytes(buf[start:start+size])
            if _crc(frame, 0x3692, 0x8408):
                self.corrupt += 1
                offset += 1
                continue
            offset += size
            self.types[(frame[4], frame[5], frame[9], frame[10], size-13)] += 1
            if frame[9:11] != b'\x48\x08' or frame[8] & 0x87:
                continue
            if size == 164 and frame[4:6] == b'\x09\xc9':
                value = sensor_frame(frame[11:-2])
            elif size == 176 and frame[4:6] == b'\x03\x09' and frame[11] == 0:
                try:
                    value = decode_chassis163(frame[11:-2])
                except ValueError:
                    continue
            else:
                continue
            records.append(dict(sender=frame[4], receiver=frame[5],
                                wire_seq=int.from_bytes(frame[6:8], 'little'), value=value))
        del buf[:offset]
        return records
