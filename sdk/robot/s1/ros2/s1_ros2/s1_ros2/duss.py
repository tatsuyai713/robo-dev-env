"""The DJI bus that the robot's own software talks to, answered by the simulation.

s1_onboard is built from sdk/robot/s1/onboard, so it sends the same frames as on the
S1: a 50 Hz sensor subscription and the wheel, gimbal, mode and light commands.
"""
import math
import socket
import struct
import threading


def _table(poly):
    table = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (poly if value & 1 else 0)
        table.append(value)
    return table


_CRC8, _CRC16 = _table(0x8c), _table(0x8408)


def _crc(data, value, table):
    for byte in data:
        value = value >> 8 ^ table[(value ^ byte) & 255]
    return value


HOST, SENSORS, GIMBAL, CHASSIS = 0xc9, 0x09, 0x04, 0xc3


def frame(sender, seq, flags, group, op, payload):
    """One DUML frame to the subscribed client."""
    size = len(payload)+13
    head = bytes((0x55, size & 255, 4+(size >> 8)))
    body = head+bytes((_crc(head, 0x77, _CRC8), sender, HOST))+struct.pack('<HBBB', seq, flags, group, op)+payload
    return body+struct.pack('<H', _crc(body, 0x3692, _CRC16))


def parse(data):
    """(receiver, seq, flags, group, op, payload), or None for an invalid frame."""
    if (len(data) < 13 or data[0] != 0x55 or data[1]+256*data[2] != 1024+len(data)
            or data[3] != _crc(data[:3], 0x77, _CRC8) or _crc(data, 0x3692, _CRC16) or data[4] != HOST):
        return None
    return data[5], data[6]+256*data[7], data[8], data[9], data[10], data[11:-2]


def sensor_payload(value, odometry=True):
    """The 151 bytes that sdk/robot/s1/feedback.py decodes. Only mode and id are missing.

    odometry=False marks the pose as unavailable: the robot then omits imu, odom and tf.
    """
    esc, battery, gimbal = value['esc'], value['battery'], value['gimbal_deg']
    yaw = value['yaw_pitch_roll_raw'][0]+gimbal['yaw']
    tenths = [round(10*angle) for angle in (math.remainder(yaw, 360), gimbal['pitch'], gimbal['yaw'], gimbal['pitch'])]
    motion = [*value['position_raw'], *value['velocity_raw'], *value['imu']['accel_raw'],
              *value['imu']['gyro_raw'], *value['yaw_pitch_roll_raw']]
    if not odometry:
        motion[-3] = math.nan
    data = struct.pack('<2x4h4h4I4B18fI4hBB17xHhiBB',
                       *esc['speed_raw'], *esc['angle_raw'], *esc['time_raw'], *esc['status_raw'],
                       *motion, value['status_raw'], *tenths, 0, 0,
                       battery['voltage_raw'], battery['temp_raw'], battery['current_raw'],
                       battery['percent'], battery['status_raw'])
    assert len(data) == 151
    return data


def wheel_rates(payload):
    """FL, FR, RL, RR in rad/s from the stock command's FR, -FL, -RL, RR in RPM."""
    fr, fl, rl, rr = (v*math.tau/60 for v in struct.unpack('<4h', payload))
    return [-fl, fr, -rl, rr]


def led_command(payload):
    """Zone, colour and effect of one stock light command (indicators.hpp led_payload)."""
    target, mask, mode, r, g, b, t1 = struct.unpack('<IHBBBBxH2x', payload)
    zone = {1: 'rear', 2: 'front', 4: 'left', 8: 'right', 15: 'chassis', 16: 'upper_left',
            32: 'upper_right', 48: 'upper', 63: 'all'}[target]
    effect = {0x70: 'off', 0x71: 'on', 0x72: 'breathe', 0x73: 'flash', 0x74: 'marquee'}[mode]
    return dict(zone=zone, rgb=[r, g, b], effect=effect, mask=255 if effect == 'marquee' else mask,
                flash_hz=max(1, min(10, round(500/t1))) if effect == 'flash' and t1 else 2)


class Bus:
    """Answers on its own thread: the client expects an acknowledgement within 65 ms."""
    SUBSCRIPTION = 7

    def __init__(self, handle, suffix=''):
        """handle(receiver, group, op, payload) -> status to acknowledge, or None. Runs on the bus thread."""
        self.handle = handle
        self.client = '\0/duss/mb/0x906'+suffix
        self.hz = None
        self.seq = self.sent = self.published = 0
        self.changed = threading.Condition()
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.bind('\0/duss/mb/0x900'+suffix)
        self.socket.settimeout(.2)
        self.stopping = False
        self.thread = threading.Thread(target=self._serve, name='duss', daemon=True)
        self.thread.start()

    def _send(self, data):
        try:
            self.socket.sendto(data, socket.MSG_DONTWAIT, self.client)
            return True
        except OSError:  # The client is gone or does not read.
            return False

    def _serve(self):
        while not self.stopping:
            try:
                data = self.socket.recv(2048)
            except TimeoutError:
                continue
            except OSError:
                return
            if data == b'published':
                with self.changed:
                    self.published += 1
                    self.changed.notify_all()
                continue
            request = parse(data)
            if request is None:
                continue
            receiver, seq, flags, group, op, payload = request
            if group == 0x48 and op == 3:
                with self.changed:
                    self.hz = struct.unpack('<H', payload[-2:])[0]
                    self.sent = self.published = 0
                    self._send(frame(SENSORS, seq, 0x80, group, op, bytes((0, 0, 0, self.SUBSCRIPTION))))
                    self.changed.notify_all()
            elif group == 0x48 and op == 4:
                with self.changed:
                    self.hz = None
                    self.changed.notify_all()
                self._send(frame(SENSORS, seq, 0x80, group, op, b'\0'))
            else:
                status = self.handle(receiver, group, op, payload)
                if flags & 0x40 and status is not None:
                    self._send(frame(receiver, seq, 0x80, group, op, bytes((status,))))

    def wait_subscribed(self, timeout):
        with self.changed:
            return self.changed.wait_for(lambda: self.hz is not None, timeout)

    def push(self, payload, timeout):
        """Deliver one notification and wait until its ROS messages have been published."""
        with self.changed:
            if self.hz is None:
                return False
            self.seq = (self.seq+1) & 0xffff
            data = frame(SENSORS, self.seq, 0, 0x48, 8, bytes((0, self.SUBSCRIPTION))+payload[2:])
            if not self._send(data):
                return False
            self.sent += 1
            return self.changed.wait_for(lambda: self.published >= self.sent, timeout)

    def close(self):
        self.stopping = True
        self.thread.join()
        self.socket.close()
