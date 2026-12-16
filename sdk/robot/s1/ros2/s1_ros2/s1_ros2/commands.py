"""Commands that only the SIM accepts.

cmd_vel, sdk/cmd_wheels, leds/color and cmd_gimbal belong to the robot: s1_onboard
receives them here too, with the limits, time-outs and replies of onboard/controls.hpp.
"""
import math

from robomaster_msgs.msg import BlasterLED, LEDEffect, SpeakerCommand, WheelSpeeds
from std_msgs.msg import Empty

# The same wheel radius and limit as on the robot.
RADIUS = 0.05
MAX_RAD_S = 4.0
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

    def __init__(self, node, send):
        self.send = send
        self.logger = node.get_logger()
        self.subscriptions = []
        for message, topic, callback, stop in (
            (WheelSpeeds, 'cmd_wheels', self.wheels, True),
            (LEDEffect, 'leds/effect', self.effect, False),
            (SpeakerCommand, 'cmd_sound', self.sound, False),
            (BlasterLED, 'blaster_led', self.blaster_led, False),
            # One message is one shot request. The SIM only counts them.
            (Empty, 'blaster/fire_ir', lambda _: self.send('fire', kind='ir', count=1), False),
            (Empty, 'blaster/fire_gel', lambda _: self.send('fire', kind='gel', count=1), False),
        ):
            self.subscriptions.append(node.create_subscription(
                message, topic, self._guard(topic, callback, stop), 1))

    def _guard(self, topic, callback, stop):
        def receive(msg):
            try:
                callback(msg)
            except (ValueError, TypeError, AttributeError, ArithmeticError) as exc:
                if stop:
                    self.send('stop')
                self.logger.warning(f'{topic} rejected ({exc})')
        return receive

    def wheels(self, msg):
        # WheelSpeeds uses m/s, while the SDK takes rad/s in this same order.
        values = (msg.front_left, msg.front_right, msg.rear_left, msg.rear_right)
        _finite(*values)
        peak = max(map(abs, values))
        if not peak:
            return self.send('stop')
        divisor = max(RADIUS, peak / MAX_RAD_S)
        self.send('wheels', rad_s=[v / divisor for v in values])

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

    def blaster_led(self, msg):
        _finite(msg.brightness)
        level = round(max(0.0, min(1.0, msg.brightness)) * 255)
        self.send('blaster_led', brightness=level, effect='on' if level else 'off')

    def sound(self, msg):
        note = NOTES.get(msg.sound_id)
        if msg.file or msg.control not in (1, 2) or msg.times != 1 or note is None:
            raise ValueError('only one-shot built-in tones are available')
        self.send('tone', note=note)
