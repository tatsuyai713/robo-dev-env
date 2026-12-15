"""Decode recorded S1 feedback payloads without a transport or vendor dependency."""
import math
import struct


def _number(value: float):
    # Retain a missing value's position in a strict JSON stream.
    return value if math.isfinite(value) else None


def _vbus(payload: bytes) -> dict:
    """Decode the 151-byte layout only, retaining device order 1..4 and raw units."""
    if len(payload) != 151:
        raise ValueError("vbus payload requires exactly 151 bytes")
    body = memoryview(payload)[2:]
    esc = struct.unpack_from("<4h4h4I4B", body, 0)
    motion = [_number(n) for n in struct.unpack_from("<18f", body, 36)]
    status, = struct.unpack_from("<I", body, 108)
    a, b, c, d, flag = struct.unpack_from("<4hB", body, 112)
    servo = struct.unpack_from("<B4h4h", body, 122)
    voltage, temp, current, percent, battery_status = struct.unpack_from("<HhiBB", body, 139)
    return dict(
        kind="vbus", payload_hex=payload.hex(), mode=payload[0], msg_id=payload[1],
        esc=dict(speed_raw=list(esc[:4]), angle_raw=list(esc[4:8]),
                 time_raw=list(esc[8:12]), status_raw=list(esc[12:16])),
        position_raw=motion[:3], velocity_raw=motion[3:9],
        imu=dict(accel_raw=motion[9:12], gyro_raw=motion[12:15]),
        yaw_pitch_roll_raw=motion[15:18], status_raw=status,
        gimbal=dict(raw0=a, raw1=b, raw2=c, raw3=d, flag=flag),
        stick_raw=body[121],
        servo=dict(mask=servo[0], present=[bool(servo[0] & (1 << i)) for i in range(4)],
                   speed_raw=list(servo[1:5]), angle_raw=list(servo[5:9])),
        battery=dict(voltage_raw=voltage, temp_raw=temp, current_raw=current,
                     percent=percent, status_raw=battery_status),
    )


def decode_feedback(kind: str, payload: bytes) -> dict:
    """Return raw fields and original bytes as hex. Non-finite floats become None.

    Only the payload (no frame headers) is accepted. Stats can contain an opaque
    extension after the two counters. Invalid types or layouts are rejected.
    """
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes")
    if kind == "tof":
        # Stock S1 tof_push_info_process: bytes 4..5 are MSB first.
        if len(payload) != 6:
            raise ValueError("expected one six-byte ToF record")
        return dict(kind=kind, payload_hex=payload.hex(), port=payload[0],
                    flag=payload[3], distance_raw=int.from_bytes(payload[4:], "big")
                    if payload[3] == 255 else None)
    if kind == "vbus":
        return _vbus(payload)
    if kind == "4808":
        if len(payload) == 11 and payload.startswith(b"\x00\x0a"):
            a, b, c, d, flag = struct.unpack_from("<4hB", payload, 2)
            return dict(kind="gimbal", payload_hex=payload.hex(), raw0=a, raw1=b,
                        raw2=c, raw3=d, flag=flag)
        if len(payload) == 62:
            i0, i1, i2 = struct.unpack_from("<3h", payload, 2)
            heading, = struct.unpack_from("<f", payload, 12)
            values = struct.unpack_from("<9f", payload, 26)
            return dict(kind="odometry", payload_hex=payload.hex(), i0=i0, i1=i1, i2=i2,
                        battery_percent=payload[10], heading_like=_number(heading),
                        floats=[_number(x) for x in values])
        raise ValueError("invalid 4808 payload length or prefix")
    if kind == "3f03":
        if len(payload) < 12:
            raise ValueError("3f03 payload requires at least 12 bytes")
        distance, seconds = struct.unpack_from("<2I", payload, 4)
        return dict(kind="stats", payload_hex=payload.hex(),
                    driving_distance_m=distance, driving_time_sec=seconds)
    raise ValueError("expected feedback kind tof, vbus, 4808 or 3f03")


def servo_channels(feedback) -> list:
    """Read external servos from a decoded vbus dict or a 151-byte vbus payload.

    Index 0 is slot ID 1. Each absent slot is None, even if its raw words are
    nonzero. Only the four low mask bits indicate presence. Measured speed and
    angle are signed raw counts, without calibration or unit conversion.
    """
    if isinstance(feedback, bytes):
        feedback = decode_feedback("vbus", feedback)
    if not isinstance(feedback, dict) or feedback.get("kind") != "vbus":
        raise ValueError("expected vbus feedback")
    servo = feedback.get("servo")
    if not isinstance(servo, dict):
        raise ValueError("missing vbus servo data")
    mask = servo.get("mask")
    if type(mask) is not int or not 0 <= mask <= 255:
        raise ValueError("expected an 8-bit servo mask")
    speed = servo.get("speed_raw")
    angle = servo.get("angle_raw")
    for values in (speed, angle):
        if (not isinstance(values, list) or len(values) != 4 or
                any(type(v) is not int or not -32768 <= v <= 32767 for v in values)):
            raise ValueError("expected four signed 16-bit servo values per field")
    return [
        dict(id=i + 1, speed_raw=speed[i], angle_raw=angle[i]) if mask & (1 << i) else None
        for i in range(4)
    ]


def chassis_flags(status_raw):
    """Stock S1 chassis attitude bits for either VBUS or UART frames."""
    if type(status_raw) is not int or not 0 <= status_raw <= 0xffffffff:
        raise ValueError("expected unsigned 32-bit chassis status")
    names = ('static', 'uphill', 'downhill', 'on_slope', 'picked_up', 'slip',
             'impact_x', 'impact_y', 'impact_z', 'roll_over', 'hill_static')
    flags = {key: bool(status_raw & (1 << i)) for i, key in enumerate(names)}
    flags['slp_output'] = flags['hill_static']  # compatibility with earlier SDK
    return flags


class ChassisContactTracker:
    """Rising edges of the three chassis flags, independent of panel events.

    Stock ChassisCtrl treats X or Y as contact and Z as a bump. Neither the
    sign of the acceleration nor a physical panel ID is encoded by these bits.
    Invalid or discontinuous streams require a new baseline.
    """
    def __init__(self, max_gap_ns=100_000_000):
        if type(max_gap_ns) is not int or max_gap_ns <= 0:
            raise ValueError("expected positive maximum gap in nanoseconds")
        self.max_gap_ns = max_gap_ns
        self.previous = None

    def update(self, value, mono_ns):
        if type(mono_ns) is not int or mono_ns < 0:
            raise ValueError("expected monotonic nanoseconds")
        if value is None or not value.get('chassis_valid'):
            self.previous = None
            return None
        status = value['status_raw']
        flags = chassis_flags(status)
        previous = self.previous
        self.previous = mono_ns, flags
        if previous is None or not 0 < mono_ns - previous[0] <= self.max_gap_ns:
            return None
        axes = [axis for axis in 'xyz'
                if flags['impact_' + axis] and not previous[1]['impact_' + axis]]
        if not axes:
            return None
        return dict(source='chassis_status', mono_ns=mono_ns, status_raw=status,
                    axes=axes, contact='x' in axes or 'y' in axes, bump='z' in axes)


def sensor_fields(value):
    """Extra views from one stock frame. Preserve all raw fields."""
    g = value['gimbal']
    return dict(servo_channels=servo_channels(value),
                chassis_flags=chassis_flags(value['status_raw']),
                gimbal_deg=dict(pitch=g['raw1']/10, yaw=g['raw2']/10),
                stick_bits=dict(chassis=bool(value['stick_raw'] & 1),
                                gimbal=bool(value['stick_raw'] & 2)))


def sensor_frame(payload):
    value = decode_feedback('vbus', payload)
    value.update(sensor_fields(value))
    # A restarted bus can supply gimbal data while the chassis is still blank.
    valid = any(payload[2:114]) or any(payload[141:151])
    value.update(chassis_valid=valid, chassis_reason=None if valid else 'no_chassis_data')
    return value


def impact_event(payload):
    """Stock hit callback layout. Keep unknown indexes and the full payload."""
    if not isinstance(payload, bytes) or not payload:
        raise ValueError("empty impact packet")
    index, kind = divmod(payload[0],16)
    location = {1:"rear",2:"front",3:"left",4:"right",5:"upper_left",6:"upper_right"}
    return dict(sensor_id=index,location=location.get(index),type_raw=kind,payload_hex=payload.hex())


def ir_hit_event(payload):
    """IR hit push (cmd 0x10), public RoboMaster SDK ProtoIrHitEvent layout:
    skill and role nibbles, receiving armor index, receiver pin. The armor
    index uses the impact numbering. Unverified on hardware: keep raw bytes."""
    if not isinstance(payload, bytes) or len(payload) < 3:
        raise ValueError("short IR hit packet")
    location = {1:"rear",2:"front",3:"left",4:"right",5:"upper_left",6:"upper_right"}
    return dict(sensor_id=payload[1], location=location.get(payload[1]),
                skill_id=payload[0] >> 4, role_id=payload[0] & 15,
                ir_pin=payload[2], payload_hex=payload.hex())


class AccelerationChange:
    """Diagnostic impulse candidates, distinct from confirmed panel events."""
    def __init__(self, threshold=0.025):
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError('positive finite threshold required')
        self.threshold = threshold
        self.last = None
        self.until = 0

    def update(self, value, stamp):
        accel = value['imu']['accel_raw']
        if not value['chassis_valid'] or not all(x is not None and math.isfinite(x) for x in accel):
            self.last = None
            return None
        previous = self.last
        self.last = stamp, tuple(accel)
        if not previous or not 0 < stamp-previous[0] <= 100_000_000:
            self.until = 0
            return None
        delta = [x-y for x,y in zip(accel,previous[1])]
        magnitude = math.sqrt(sum(x*x for x in delta))
        if stamp < self.until or magnitude < self.threshold:
            return None
        self.until = stamp + 150_000_000
        return dict(source='imu_delta',delta_g=delta,magnitude_g=magnitude,
                    threshold_g=self.threshold,confirmed=False)
