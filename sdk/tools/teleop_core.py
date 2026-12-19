"""Keyboard (and gamepad) teleoperation without ROS: keys, timing, limits, terminal.

robot_teleop.py adds ROS 2, the motion permission and the SIM. Everything here takes the time as an
argument, so the hold and stop timing is unit tested with a fake clock (sdk/tests/test_teleop.py).

How a held key works in a terminal: the terminal sends one character when a key goes down and, after the
keyboard's repeat delay (about 0.25 to 0.66 s), repeats it about 30 times a second. It never says that the
key went up. So a key moves the robot for INITIAL_HOLD_S after the first character (long enough to reach the
first repeat), and for REPEAT_HOLD_S after each repeat. When the repeats stop (the key was released), the
command drops to zero within REPEAT_HOLD_S. The first wait is learned from the repeats this terminal sends.
"""
from dataclasses import dataclass, field
import math
import os
import select
import signal
import struct
import sys
import termios

INITIAL_HOLD_S = 0.6     # first character of a key: until the keyboard's auto-repeat starts
REPEAT_HOLD_S = 0.2      # each repeat: release is noticed this long after the last one
LEARN_MIN_S, LEARN_MAX_S = 0.3, 0.8  # bounds of the learned first wait
RATE_HZ = 20.0           # command publishing rate
TRAILING_ZEROS = 3       # zero gimbal / head commands sent after a move, then silence (as the S1 relay does)

QUIT, STOP, FASTER, SLOWER, HELP, CENTER, MOUTH = 'quit', 'stop', 'faster', 'slower', 'help', 'center', 'mouth'


@dataclass(frozen=True)
class Profile:
    """One robot: the keys, the speed levels and the limits the robot enforces itself."""
    robot: str
    # key name -> (axis, sign). Axes: vx, vy, wz (chassis) and the extra ones (gimbal, head).
    axes: dict
    actions: dict
    levels: tuple            # per level: {axis: speed}
    default_level: int
    limits: dict             # {axis: largest absolute value the robot accepts}
    units: dict = field(default_factory=dict)


ARROWS = {'\x1b[A': 'up', '\x1b[B': 'down', '\x1b[C': 'right', '\x1b[D': 'left',
          '\x1bOA': 'up', '\x1bOB': 'down', '\x1bOC': 'right', '\x1bOD': 'left',
          '\x1b[1;2A': 'S-up', '\x1b[1;2B': 'S-down', '\x1b[1;2C': 'S-right', '\x1b[1;2D': 'S-left'}

DEG = math.pi/180

S1 = Profile(
    robot='s1',
    axes={'w': ('vx', 1), 'up': ('vx', 1), 'W': ('vx', 1), 's': ('vx', -1), 'down': ('vx', -1), 'S': ('vx', -1),
          'a': ('wz', 1), 'left': ('wz', 1), 'd': ('wz', -1), 'right': ('wz', -1),
          # Mecanum strafe: z / c, Shift+A / Shift+D, Shift+Left / Shift+Right
          'z': ('vy', 1), 'A': ('vy', 1), 'S-left': ('vy', 1), 'c': ('vy', -1), 'D': ('vy', -1), 'S-right': ('vy', -1),
          # Gimbal: i / k pitch up / down, j / l yaw left / right (cmd_gimbal: +yaw left, +pitch lowers the barrel)
          'i': ('pitch', -1), 'I': ('pitch', -1), 'k': ('pitch', 1), 'K': ('pitch', 1),
          'j': ('yaw', 1), 'J': ('yaw', 1), 'l': ('yaw', -1), 'L': ('yaw', -1)},
    actions={'q': QUIT, 'Q': QUIT, '\x03': QUIT, '\x04': QUIT, ' ': STOP, '+': FASTER, '=': FASTER,
             '-': SLOWER, '_': SLOWER, '?': HELP, 'h': HELP, 'H': HELP},
    # m/s, rad/s. Level 3 is the default: 0.3 m/s, 60 deg/s, gimbal 60 deg/s.
    levels=tuple({'vx': v, 'vy': v, 'wz': w*DEG, 'yaw': g*DEG, 'pitch': g*DEG} for v, w, g in
                 ((0.1, 30, 30), (0.2, 45, 45), (0.3, 60, 60), (0.5, 75, 90), (0.8, 90, 120), (1.2, 90, 150), (1.5, 90, 180))),
    default_level=2,
    # As onboard/controls.hpp and mecanum.hpp: 1.5 m/s in the plane, pi/2 rad/s yaw, 180 deg/s gimbal.
    limits={'vx': 1.5, 'vy': 1.5, 'wz': math.pi/2, 'yaw': math.pi, 'pitch': math.pi},
)

DUCK = Profile(
    robot='duck',
    axes={'w': ('vx', 1), 'up': ('vx', 1), 'W': ('vx', 1), 's': ('vx', -1), 'down': ('vx', -1), 'S': ('vx', -1),
          'a': ('wz', 1), 'left': ('wz', 1), 'd': ('wz', -1), 'right': ('wz', -1),
          'z': ('vy', 1), 'A': ('vy', 1), 'S-left': ('vy', 1), 'c': ('vy', -1), 'D': ('vy', -1), 'S-right': ('vy', -1),
          # Head: i / k pitch up / down, j / l yaw left / right (rates of an absolute target, see Driver.head)
          'i': ('head_pitch', -1), 'I': ('head_pitch', -1), 'k': ('head_pitch', 1), 'K': ('head_pitch', 1),
          'j': ('head_yaw', 1), 'J': ('head_yaw', 1), 'l': ('head_yaw', -1), 'L': ('head_yaw', -1)},
    actions={'q': QUIT, 'Q': QUIT, '\x03': QUIT, '\x04': QUIT, ' ': STOP, '+': FASTER, '=': FASTER,
             '-': SLOWER, '_': SLOWER, '?': HELP, 'h': HELP, 'H': HELP, 'o': CENTER, 'O': CENTER,
             'm': MOUTH, 'M': MOUTH},
    # The stock walking policy hardly moves below about 0.17 m/s forward and strafes only near 0.3 m/s
    # (User Microduck 02, 05). Head rates in rad/s.
    levels=tuple({'vx': v, 'vy': 0.3, 'wz': w, 'head_yaw': 0.8, 'head_pitch': 0.6} for v, w in
                 ((0.20, 0.3), (0.25, 0.5), (0.30, 0.7), (0.40, 1.0))),
    default_level=1,
    # The documented command range (robotd clamps on its own): +-0.4, +-0.3 m/s, +-1.0 rad/s.
    # Head targets in rad: a conservative range around the centre.
    limits={'vx': 0.4, 'vy': 0.3, 'wz': 1.0, 'head_yaw': 0.8, 'head_pitch': 0.6, 'head_yaw_pos': 0.5,
            'head_pitch_pos': 0.3},
)

PROFILES = {'s1': S1, 'duck': DUCK}


def decode(data):
    """Terminal bytes (str) -> key names. Unknown escape sequences are skipped as a whole."""
    keys = []
    i = 0
    while i < len(data):
        ch = data[i]
        if ch == '\x1b':
            for seq in sorted(ARROWS, key=len, reverse=True):
                if data.startswith(seq, i):
                    keys.append(ARROWS[seq])
                    i += len(seq)
                    break
            else:
                # A lone Esc, or a sequence we do not use (function keys ...): skip up to its final byte.
                j = i+1
                if j < len(data) and data[j] in '[O':
                    j += 1
                    while j < len(data) and not ('@' <= data[j] <= '~'):
                        j += 1
                    j += 1
                    keys.append('unknown')
                else:
                    keys.append('esc')
                i = j
            continue
        keys.append(ch)
        i += 1
    return keys


class Driver:
    """Key events in, one command per tick out. All times are seconds of one monotonic clock."""

    def __init__(self, profile, initial_hold=INITIAL_HOLD_S, repeat_hold=REPEAT_HOLD_S, level=None):
        self.p = profile
        self.initial_hold = initial_hold
        self.repeat_hold = repeat_hold
        self.level = profile.default_level if level is None else level
        self.until = {}        # axis -> (deadline, sign, key, first press time, repeating)
        self.learned = None
        self.last_press = None  # (key, time of its first character, repeating)
        self.head ={'head_yaw': 0.0, 'head_pitch': 0.0}
        self.head_moved = False
        self.mouth = 0.0
        self.stops = 0         # space presses
        self.joy = {}          # axis -> value -1..1 from a gamepad while its deadman button is held
        self.last_tick = None

    # ---- input
    def key(self, name, now):
        """Returns the action of a non-motion key (quit, stop ...), else None."""
        action = self.p.actions.get(name)
        if action == STOP:
            self.until.clear()
            self.joy = {}
            self.last_press = None
            self.stops += 1
            return STOP
        if action == FASTER:
            self.level = min(self.level+1, len(self.p.levels)-1)
            return action
        if action == SLOWER:
            self.level = max(self.level-1, 0)
            return action
        if action == CENTER:
            self.head = dict.fromkeys(self.head, 0.0)
            self.head_moved = True
            return action
        if action == MOUTH:
            self.mouth = 0.0 if self.mouth else 0.6
            self.head_moved = True
            return action
        if action is not None:
            return action
        if name not in self.p.axes:
            return None
        axis, sign = self.p.axes[name]
        held = self.until.get(axis)
        last = self.last_press
        if held and held[2] == name and now < held[0]:
            # A repeat of the held key: from now on only the short hold.
            if not held[4]:
                self._learn(now-held[3])
            self.until[axis] = (now+self.repeat_hold, sign, name, held[3], True)
        elif last and last[0] == name and not last[2] and now-last[1] <= LEARN_MAX_S:
            # The first repeat came after the first wait ran out (a slow repeat delay): learn it, keep going.
            self._learn(now-last[1])
            self.until[axis] = (now+self.repeat_hold, sign, name, last[1], True)
        else:
            # A new press (or the opposite direction): wait for the keyboard's repeat to start.
            first = self.learned if self.learned is not None else self.initial_hold
            self.until[axis] = (now+first, sign, name, now, False)
        self.last_press = (name, self.until[axis][3], self.until[axis][4])
        return None

    def _learn(self, delay):
        if LEARN_MIN_S/2 <= delay <= LEARN_MAX_S:
            self.learned = min(max(delay+0.1, LEARN_MIN_S), LEARN_MAX_S)

    def gamepad(self, axes):
        """axes: {axis: -1..1}, already empty when the deadman button is up."""
        self.joy = {a: max(-1.0, min(1.0, v)) for a, v in axes.items() if v}

    def stop_all(self):
        self.until.clear()
        self.joy = {}
        self.last_press = None

    # ---- output
    def speeds(self):
        return {a: min(v, self.p.limits.get(a, v)) for a, v in self.p.levels[self.level].items()}

    def command(self, now):
        """{axis: value}: every axis of the level, zero where no key holds it. Never above the limits."""
        speeds = self.speeds()
        out = dict.fromkeys(speeds, 0.0)
        for axis, (deadline, sign, *_rest) in list(self.until.items()):
            if now >= deadline:
                del self.until[axis]
                continue
            out[axis] = sign*speeds[axis]
        for axis, value in self.joy.items():
            if axis in out and not any(a == axis for a in self.until):
                out[axis] = value*speeds[axis]
        for axis in out:
            limit = self.p.limits.get(axis)
            if limit is not None:
                out[axis] = max(-limit, min(limit, out[axis]))
        # Head axes are rates: integrate into the absolute head target (Microduck).
        dt = 0.0 if self.last_tick is None else min(max(now-self.last_tick, 0.0), 0.2)
        self.last_tick = now
        for axis in self.head:
            if out.get(axis):
                bound = self.p.limits[axis+'_pos']
                self.head[axis] = max(-bound, min(bound, self.head[axis]+out[axis]*dt))
                self.head_moved = True
        return out

    def moving(self, command):
        return any(command.get(a) for a in ('vx', 'vy', 'wz'))


def describe(profile, command, driver):
    """The command part of the status line, in Japanese."""
    parts = []
    vx, vy, wz = command.get('vx', 0), command.get('vy', 0), command.get('wz', 0)
    parts.append(('前進' if vx >= 0 else '後退')+f' {abs(vx):.2f}')
    parts.append(f'横 {vy:+.2f}')
    parts.append(f'旋回 {wz/DEG:+.0f}°/s')
    if profile.robot == 's1':
        if command.get('yaw') or command.get('pitch'):
            parts.append(f'ジンバル {command.get("yaw", 0)/DEG:+.0f},{-command.get("pitch", 0)/DEG:+.0f}°/s')
    else:
        parts.append(f'頭 {driver.head["head_yaw"]/DEG:+.0f}°,{-driver.head["head_pitch"]/DEG:+.0f}°'
                     + (' 口' if driver.mouth else ''))
    s = driver.speeds()
    parts.append(f'速さ {driver.level+1}/{len(profile.levels)}({s["vx"]:.2f}m/s,{s["wz"]/DEG:.0f}°/s)')
    return ' '.join(parts)


def help_text(profile):
    common = ('  W/↑ 前進   S/↓ 後退   A/← 左旋回   D/→ 右旋回\n'
              '  Z・Shift+A・Shift+← 左へ横移動   C・Shift+D・Shift+→ 右へ横移動\n')
    if profile.robot == 's1':
        extra = '  I/K ジンバル上/下   J/L ジンバル左/右\n'
    else:
        extra = '  I/K 頭を上/下   J/L 頭を左/右   O 頭を正面に   M 口の開閉\n'
    return (common+extra+
            '  Space すぐ止める   + / - 速さを上げる/下げる   ? この説明   Q か Ctrl+C 終了\n'
            '  押している間だけ動きます。押し始めは約 0.6 秒（キーリピートが始まるまで）動き、'
            '離すと 0.2 秒以内に止まります。\n'
            '  同時押しは端末の仕組み上、最後に押したキーだけが続きます（斜め移動はゲームパッド）。')


class Terminal:
    """Character input without echo or line buffering. Ctrl+C stays a signal. Always restores the mode."""

    def __init__(self, fd=None, out=None):
        self.fd = sys.stdin.fileno() if fd is None else fd
        self.out = out or sys.stdout
        self.saved = None
        self.width = 100

    def __enter__(self):
        self.saved = termios.tcgetattr(self.fd)
        mode = termios.tcgetattr(self.fd)
        mode[3] &= ~(termios.ICANON | termios.ECHO)   # lflag: keep ISIG (Ctrl+C is SIGINT)
        mode[6][termios.VMIN] = 0
        mode[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, mode)
        self.write('\x1b[?25l')  # hide the cursor
        return self

    def __exit__(self, *exc):
        self.restore()
        return False

    def restore(self):
        if self.saved is not None:
            try:
                termios.tcsetattr(self.fd, termios.TCSANOW, self.saved)
            except termios.error:
                pass  # the terminal is gone (closed window)
            self.saved = None
            self.write('\r\x1b[K\x1b[?25h')

    def read(self, timeout):
        """Characters typed within timeout seconds ('' when none)."""
        try:
            ready = select.select([self.fd], [], [], max(timeout, 0))[0]
        except InterruptedError:
            return ''
        if not ready:
            return ''
        try:
            data = os.read(self.fd, 256)
        except OSError:  # EIO: the terminal was closed
            data = b''
        if not data:
            raise EOFError('terminal closed')
        return data.decode('utf-8', 'replace')

    def write(self, text):
        try:
            self.out.write(text)
            self.out.flush()
        except (OSError, ValueError):
            pass

    def status(self, line):
        try:
            self.width = os.get_terminal_size(self.fd).columns or 100  # 0: a terminal without a size
        except OSError:
            pass
        self.write('\r\x1b[K'+clip(line, self.width-1))

    def message(self, text):
        """A full line above the status line."""
        self.write('\r\x1b[K'+text.replace('\n', '\r\n')+'\r\n')


def clip(text, width):
    """Cut text to width terminal columns (East Asian characters take two)."""
    import unicodedata
    out, used = [], 0
    for ch in text:
        w = 2 if unicodedata.east_asian_width(ch) in 'WF' else 1
        if used+w > width:
            break
        out.append(ch)
        used += w
    return ''.join(out)


class Stop(Exception):
    """SIGTERM or SIGHUP: leave the loop as Ctrl+C does."""


def install_signals():
    """SIGTERM and SIGHUP (terminal closed) raise Stop; Ctrl+Z is ignored while the robot may move."""
    def stop(signum, _frame):
        raise Stop(signal.Signals(signum).name)
    previous = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGHUP)}
    previous[signal.SIGTSTP] = signal.signal(signal.SIGTSTP, signal.SIG_IGN)
    return previous


def restore_signals(previous):
    for sig, handler in previous.items():
        signal.signal(sig, handler)


# ---- gamepad: the Linux joystick API (/dev/input/jsN), no extra package ------------------------

JS_EVENT = struct.Struct('IhBB')  # time ms, value, type, number
JS_BUTTON, JS_AXIS, JS_INIT = 0x01, 0x02, 0x80


class Gamepad:
    """Left stick: forward/back and turn (strafe while RB / R1 is held); right stick: gimbal (S1) or head.

    Motion only while the deadman button (LB / L1, button 4) is held. A read error drops the pad and stops.
    Button and axis numbers are those of common XInput pads (xpad); other pads may differ."""
    DEADMAN = 4
    STRAFE = 5
    DEADZONE = 0.15

    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.axes = {}
        self.buttons = {}

    @staticmethod
    def find():
        import glob
        return sorted(glob.glob('/dev/input/js[0-9]*'))

    def poll(self):
        """Reads the pending events. Returns False when the pad is gone."""
        while True:
            try:
                data = os.read(self.fd, JS_EVENT.size*32)
            except BlockingIOError:
                return True
            except OSError:
                return False
            if not data:
                return False
            for off in range(0, len(data)-JS_EVENT.size+1, JS_EVENT.size):
                _t, value, kind, number = JS_EVENT.unpack_from(data, off)
                kind &= ~JS_INIT
                if kind == JS_AXIS:
                    self.axes[number] = value/32767.0
                elif kind == JS_BUTTON:
                    self.buttons[number] = bool(value)

    def command(self, profile):
        if not self.buttons.get(self.DEADMAN):
            return {}
        def axis(n):
            v = self.axes.get(n, 0.0)
            return 0.0 if abs(v) < self.DEADZONE else v
        side = 'vy' if self.buttons.get(self.STRAFE) else 'wz'
        yaw, pitch = ('yaw', 'pitch') if profile.robot == 's1' else ('head_yaw', 'head_pitch')
        return {'vx': -axis(1), side: -axis(0), yaw: -axis(3), pitch: axis(4)}

    def close(self):
        os.close(self.fd)
