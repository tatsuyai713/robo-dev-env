"""Translate RoboMaster ROS 2 input topics to the S1 gateway command API."""
import math

from geometry_msgs.msg import Twist
from robomaster_msgs.msg import BlasterLED, GimbalCommand, LEDEffect, SpeakerCommand, WheelSpeeds
from std_msgs.msg import ColorRGBA, Empty

# Match the onboard Mecanum defaults and the physical bench backend.
RADIUS = 0.05
HALF_LENGTH_PLUS_WIDTH = 0.2
MAX_RAD_S = 4.0
MAX_GIMBAL_DPS = 180.0
ZONES = {1: 'rear', 2: 'front', 4: 'left', 8: 'right', 16: 'upper_left', 32: 'upper_right'}
EFFECTS = {0: 'off', 1: 'on', 2: 'breathe', 3: 'flash', 4: 'marquee'}
NOTES = {0x104: 'success', 0x107: 'c', 0x10B: 'e', 0x10E: 'g'}


def _finite(*values):
    if not all(math.isfinite(x) for x in values):
        raise ValueError('non-finite command')


def _rgb(color):
    channels = color.r, color.g, color.b
    _finite(*channels)
    return [round(max(0.0, min(1.0, c)) * 255) for c in channels]


def _zones(mask, submask):
    if not 0 < mask <= 63 or not 0 <= submask <= 255:
        raise ValueError('invalid display mask')
    if mask == 63 and submask == 255:
        return ['all']
    names = []
    for bits, name in ((15, 'chassis'), (48, 'upper')):
        if mask & bits == bits:
            names.append(name)
            mask &= ~bits
    return names + [name for bit, name in ZONES.items() if mask & bit]


class Commands:
    """Keep the real-time command policy and transport in the supplied send callback."""

    def __init__(self, node, send, relay=None):
        self.send = send
        self.logger = node.get_logger()
        self.subscriptions = []
        for message, topic, callback, wire_type, stop in (
            (Twist, 'cmd_vel', self.velocity, 'CMD_VEL', 'stop'),
            (WheelSpeeds, 'cmd_wheels', self.wheels, 'CMD_WHEELS', 'stop'),
            (ColorRGBA, 'leds/color', self.color, 'LED_COLOR', 'stop'),
            (LEDEffect, 'leds/effect', self.effect, None, 'stop'),
            (SpeakerCommand, 'cmd_sound', self.sound, None, 'stop'),
            (GimbalCommand, 'cmd_gimbal', self.gimbal, None, 'gimbal_stop'),
            (BlasterLED, 'blaster_led', self.blaster_led, None, None),
            # One message is one shot request. Gel needs the gateway's --blaster gel.
            (Empty, 'blaster/fire_ir', lambda _: self.send('fire', kind='ir', count=1), None, None),
            (Empty, 'blaster/fire_gel', lambda _: self.send('fire', kind='gel', count=1), None, None),
        ):
            raw = relay is not None and wire_type is not None
            if raw:
                callback = lambda payload, kind=wire_type: relay(kind, payload)
            self.subscriptions.append(node.create_subscription(
                message, topic, self._guard(topic, callback, stop), 1, raw=raw))

    def _guard(self, topic, callback, stop='stop'):
        def receive(msg):
            try:
                callback(msg)
            except (ValueError, TypeError, AttributeError, ArithmeticError) as exc:
                if stop:
                    self.send(stop)
                self.logger.warning(f'{topic} rejected ({exc})')
        return receive

    def velocity(self, msg):
        x, y, w = msg.linear.x, msg.linear.y, msg.angular.z
        _finite(x, y, w, msg.linear.z, msg.angular.x, msg.angular.y)
        if not (x or y or w):
            return self.send('stop')
        # The maximum absolute wheel rate is (|x|+|y|+k|w|)/r.
        # Leave rounding room for the gateway's nine significant digits.
        peak = abs(x) + abs(y) + HALF_LENGTH_PLUS_WIDTH * abs(w)
        scale = max(1.0, abs(x)/.15, abs(y)/.15, abs(w)/.4,
                    peak / (RADIUS * MAX_RAD_S * (1 - 1e-8)))
        _finite(scale)
        self.send('drive', vx=x/scale, vy=y/scale, wz=w/scale)

    def wheels(self, msg):
        # WheelSpeeds uses m/s, while the SDK takes rad/s in this same order.
        values = (msg.front_left, msg.front_right, msg.rear_left, msg.rear_right)
        _finite(*values)
        peak = max(map(abs, values))
        if not peak:
            return self.send('stop')
        divisor = max(RADIUS, peak / MAX_RAD_S)
        self.send('wheels', rad_s=[v / divisor for v in values])

    def color(self, msg):
        rgb = _rgb(msg)
        self.send('led', zone='all', rgb=rgb, mask=255, effect='on' if any(rgb) else 'off')

    def effect(self, msg):
        effect = EFFECTS.get(msg.effect)
        if effect is None:
            raise ValueError('unsupported LED effect')
        zones = _zones(msg.mask, msg.submask)
        rgb = _rgb(msg.color)
        hz = 2
        if effect == 'flash':
            _finite(msg.t1, msg.t2, msg.t1 + msg.t2)
            if min(msg.t1, msg.t2) < 0 or msg.t1 + msg.t2 <= 0:
                raise ValueError('invalid flash period')
            hz = min(10, max(1, round(1.0 / (msg.t1 + msg.t2))))
        if effect == 'marquee' and msg.mask & 48 and msg.submask != 255:
            raise ValueError('scrolling uses a fixed display mask')
        for zone in zones:
            mask = msg.submask if zone.startswith('upper') else 255
            self.send('led', zone=zone, rgb=rgb, effect=effect, mask=mask, flash_hz=hz)

    def gimbal(self, msg):
        # ROS rad/s: +yaw turns left (CCW), +pitch lowers the barrel (about +y).
        # The SDK takes deg/s with +yaw right and +pitch up. Publish at 5 Hz or
        # more: the robot stops the gimbal 300 ms after the last command.
        yaw, pitch = -math.degrees(msg.yaw_speed), -math.degrees(msg.pitch_speed)
        _finite(yaw, pitch)
        if not (yaw or pitch):
            return self.send('gimbal_stop')
        scale = max(1.0, abs(yaw) / MAX_GIMBAL_DPS, abs(pitch) / MAX_GIMBAL_DPS)
        self.send('gimbal', yaw=yaw / scale, pitch=pitch / scale)

    def blaster_led(self, msg):
        _finite(msg.brightness)
        level = round(max(0.0, min(1.0, msg.brightness)) * 255)
        self.send('blaster_led', brightness=level, effect='on' if level else 'off')

    def sound(self, msg):
        note = NOTES.get(msg.sound_id)
        if msg.file or msg.control not in (1, 2) or msg.times != 1 or note is None:
            raise ValueError('only one-shot built-in tones are available')
        self.send('tone', note=note)
