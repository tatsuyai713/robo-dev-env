"""Deterministic planar S1 model. No ROS, sockets, hardware or wall clock."""
import math


_CHASSIS = ('front', 'rear', 'left', 'right')
_UPPER = ('upper_left', 'upper_right')
_GROUPS = {'chassis': _CHASSIS, 'upper': _UPPER, 'all': _CHASSIS + _UPPER}
_IDLE = (0., 0., 0., 0.)
_WHEEL_RADIUS = 0.05
_K = 0.20  # half length plus half width in the SDK's default geometry
_GIMBAL_YAW = 250.0             # deg, either side (S1 specification)
_GIMBAL_PITCH = (-20.0, 35.0)   # deg, down and up
_GIMBAL_TIMEOUT = 0.3           # s, same as the onboard watchdog
# The stock chassis command of s1_onboard (subscription.hpp wheel_output) carries up to
# drive_wheel_rad_s (mecanum.hpp), rounded to whole RPM. sdk/cmd_wheels stays within 4 rad/s.
WHEEL_OUTPUT_RAD_S = 49.
_RPM_ROUNDING = math.pi/60      # half an RPM in rad/s


def _rotate(x, y, angle):
    c, s = math.cos(angle), math.sin(angle)
    return c*x - s*y, s*x + c*y


def _rates(values, maximum=4.0):
    if len(values) != 4 or any(type(v) not in (float, int) or not math.isfinite(v)
                               or abs(v) > maximum + 1e-9 for v in values):
        raise ValueError(f'expected four wheel rates in [{-maximum:g}, {maximum:g}] rad/s')
    return tuple(values)


class Display:
    """One effect clock for chassis and both eight-segment indicator strips."""
    def __init__(self):
        self.elapsed = 0.
        self.leds = {name: (0, 0, 0) for name in _CHASSIS + _UPPER}
        self.segments = {name: [(0, 0, 0)] * 8 for name in _UPPER}
        self._lights = {}

    def set_led(self, **fields):
        zone = fields['zone']
        zones = _GROUPS.get(zone, (zone,))
        rgb = tuple(fields['rgb'])
        effect = fields.get('effect', 'on' if any(rgb) else 'off')
        mask = fields.get('mask', 255)
        hz = fields.get('flash_hz') if fields.get('flash_hz') is not None else 2
        if (any(name not in self.leds for name in zones)
                or len(rgb) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in rgb)
                or effect not in ('on', 'off', 'breathe', 'flash', 'marquee')
                or type(mask) is not int or not 0 <= mask <= 255
                or type(hz) is not int or not 1 <= hz <= 10):
            raise ValueError('invalid simulated LED command')
        for name in zones:
            self._lights[name] = (rgb, effect, mask, hz, self.elapsed)
        self._display()

    def _display(self):
        for name, (rgb, effect, mask, hz, start) in self._lights.items():
            t = self.elapsed - start
            strength = 1.
            if effect == 'off' or (effect == 'flash' and t*hz % 1 >= .5):
                strength = 0.
            elif effect == 'breathe':
                strength = .5 + .5*math.cos(math.pi*t)
            elif effect == 'marquee':
                shift = int(t/.07) % 8
                mask = (0x0f0f >> shift) & 255
            color = tuple(round(v*strength) for v in rgb)
            if name in _UPPER:
                self.segments[name] = [color if mask & (1 << i) else (0,0,0) for i in range(8)]
                self.leds[name] = tuple(round(v*mask.bit_count()/8) for v in color)
            else:
                self.leds[name] = color

    def refresh(self, timestamp):
        self.elapsed = timestamp
        self._display()


class Simulation(Display):
    """Ideal no-slip mecanum kinematics in a square with an inelastic wall stop.

    Public pose is in ROS odom coordinates (+x forward, +y left, CCW yaw).
    step() emits S1 raw coordinates (+y right, +z down). The caller supplies
    command expiry and the simulation clock. Battery load is an estimate.
    """
    half_extent = 2.0
    radius = 0.25
    limit = half_extent - radius

    def __init__(self):
        self.x = self.y = self.yaw = self.elapsed = 0.
        self._rates = _IDLE
        self._angles = [0.] * 4
        self._world_velocity = (0., 0.)
        self._charge = 1.
        self._walls = set()
        self.contact = None
        self.note = None
        # S1 feedback convention: +yaw right, +pitch up, degrees.
        self.gimbal = [0., 0.]
        self.gimbal_speed = [0., 0.]
        self.wheel_speed = _IDLE  # FL, FR, RL, RR in rad/s, measured.
        self._gimbal_rate = (0., 0.)
        self._gimbal_until = 0.
        self.blaster_led = 0
        self.shots = dict(ir=0, gel=0)
        super().__init__()
        self.set_led(zone='all', rgb=(0, 198, 198), effect='on')

    def apply(self, op, **fields):
        """Apply one gateway command. Wheel order is FL, FR, RL, RR.

        wheels: the SIM-only command, within 4 rad/s. wheel_output: the robot's stock chassis
        command as s1_onboard sends it for cmd_vel, local/follow_rates and sdk/cmd_wheels.
        """
        if op == 'wheel_output':
            self._rates = _IDLE
            self._rates = _rates(fields['rad_s'], maximum=WHEEL_OUTPUT_RAD_S+_RPM_ROUNDING)
        elif op in ('stop', 'drive', 'wheels'):
            self._rates = _IDLE
            if op == 'drive':
                x, y, w = (fields[k] for k in ('vx', 'vy', 'wz'))
                if not all(math.isfinite(t) for t in (x,y,w)) or math.hypot(x,y)>1.5+1e-6 or abs(w)>math.pi/2+1e-6:
                    raise ValueError('S1 velocity exceeds 1.5 m/s or 90 deg/s')
                turn = _K*w
                self._rates = _rates([(x-y-turn)/_WHEEL_RADIUS, (x+y+turn)/_WHEEL_RADIUS,
                                      (x+y-turn)/_WHEEL_RADIUS, (x-y+turn)/_WHEEL_RADIUS], maximum=49.)
            elif op == 'wheels':
                self._rates = _rates(fields['rad_s'])
        elif op == 'led':
            self.set_led(**fields)
        elif op == 'tone':
            self.note = fields['note']  # No audio device is opened.
        elif op in ('gimbal', 'gimbal_stop'):
            rate = (fields['yaw'], fields['pitch']) if op == 'gimbal' else (0., 0.)
            if any(type(v) not in (float, int) or not math.isfinite(v) or abs(v) > 180 for v in rate):
                raise ValueError('expected gimbal speeds in [-180, 180] deg/s')
            self._gimbal_rate = rate
            self._gimbal_until = self.elapsed + _GIMBAL_TIMEOUT
        elif op == 'blaster_led':
            level, effect = fields['brightness'], fields.get('effect', 'on')
            if type(level) is not int or not 0 <= level <= 255 or effect not in ('on', 'off'):
                raise ValueError('invalid blaster LED command')
            self.blaster_led = level if effect == 'on' else 0
        elif op == 'fire':
            kind, count = fields['kind'], fields.get('count', 1)
            if kind not in self.shots or type(count) is not int or not 1 <= count <= 5:
                raise ValueError('invalid blaster command')
            self.shots[kind] += count  # Counted only. Nothing is launched.
        else:
            raise ValueError('unknown simulation command')

    def _travel(self, vx, vy, wz, dt):
        # Integrate a constant twist analytically. Small angular slices keep a
        # curved path from crossing a wall and returning in one long step.
        left = dt
        while left > 0:
            h = min(left, .02/abs(wz)) if wz else left
            theta = wz*h
            scale = h if not theta else h*math.sin(theta/2)/(theta/2)
            dx, dy = _rotate(vx*scale, vy*scale, self.yaw + theta/2)
            crossings = []
            for p, delta, low, high in ((self.x, dx, 'west', 'east'),
                                        (self.y, dy, 'south', 'north')):
                if delta > 1e-14 and p + delta >= self.limit - 1e-12:
                    crossings.append((min(1., (self.limit-p)/delta), high))
                elif delta < -1e-14 and p + delta <= -self.limit + 1e-12:
                    crossings.append((min(1., (-self.limit-p)/delta), low))
            fraction = min(1., max(0., min(crossings)[0])) if crossings else 1.
            self.x = min(self.limit, max(-self.limit, self.x+dx*fraction))
            self.y = min(self.limit, max(-self.limit, self.y+dy*fraction))
            self.yaw = math.remainder(self.yaw+theta*fraction, math.tau)
            if crossings:
                return dt-left+h*fraction, {wall for f, wall in crossings if f <= fraction+1e-8}
            left -= h
        return dt, set()

    def step(self, dt):
        """Advance by positive seconds. Contact is emitted once per wall entry."""
        if type(dt) not in (float, int) or not math.isfinite(dt) or not 0 < dt <= 3600:
            raise ValueError('simulation step must be in (0, 3600] seconds')
        active = max(0., min(dt, self._gimbal_until - self.elapsed))
        yaw_rate, pitch_rate = self._gimbal_rate
        previous = self.gimbal
        self.gimbal = [max(-_GIMBAL_YAW, min(_GIMBAL_YAW, self.gimbal[0] + yaw_rate*active)),
                       max(_GIMBAL_PITCH[0], min(_GIMBAL_PITCH[1], self.gimbal[1] + pitch_rate*active))]
        self.gimbal_speed = [(new-old)/dt for new, old in zip(self.gimbal, previous)]
        self.elapsed += dt
        if self.elapsed >= self._gimbal_until:
            self._gimbal_rate = (0., 0.)
        self.contact = None
        self._display()
        if self._charge <= 0:
            self._rates = _IDLE
        fl, fr, rl, rr = self._rates
        vx = _WHEEL_RADIUS * (fl+fr+rl+rr)/4
        vy = _WHEEL_RADIUS * (-fl+fr+rl-rr)/4
        wz = _WHEEL_RADIUS * (-fl+fr-rl+rr)/(4*_K)
        travel, walls = self._travel(vx, vy, wz, dt)
        for i, rate in enumerate(self._rates):
            self._angles[i] = (self._angles[i]+rate*travel) % math.tau
        # Approximate a 2.4 Ah pack with 0.9 A idle and a speed-dependent load.
        extra = .1*sum(map(abs, self._rates))
        self._charge = max(0., self._charge-(.9*dt+extra*travel)/(2.4*3600))
        status = 0
        if walls:
            entered = walls - self._walls
            if entered:
                axes = set()
                for wall in entered:
                    x, y = _rotate(float(wall in ('east','west')), float(wall in ('north','south')),
                                   -self.yaw)
                    axes.add('x' if abs(x) >= abs(y) else 'y')
                status = (64 if 'x' in axes else 0) | (128 if 'y' in axes else 0)
                self.contact = dict(source='simulation', axes=sorted(axes), walls=sorted(entered),
                                    contact=True, bump=False)
        self._walls = {wall for wall, distance in (
            ('east', self.limit-self.x), ('west', self.limit+self.x),
            ('north', self.limit-self.y), ('south', self.limit+self.y)) if distance <= 1e-9}
        if walls or self._charge <= 0:
            self._rates = _IDLE
            vx = vy = wz = 0.
        if not any(self._rates):
            status |= 1
        wx, wy = _rotate(vx, vy, self.yaw)
        ax, ay = _rotate((wx-self._world_velocity[0])/dt, (wy-self._world_velocity[1])/dt,
                         -self.yaw)
        self._world_velocity = wx, wy
        return self._packet(status, wx, wy, vx, vy, wz, ax, ay)

    def _packet(self, status, wx, wy, vx, vy, wz, ax, ay, rates=None):
        rates = self.wheel_speed = self._rates if rates is None else rates
        order = ((1, 1), (0, -1), (2, -1), (3, 1))
        angles = [round(sign*self._angles[i]*32768/math.tau) % 32768 for i, sign in order]
        speeds = [round(sign*rates[i]*60/math.tau) for i, sign in order]
        ms = round(self.elapsed*1000) & 0xffffffff
        current = round(900+100*sum(map(abs, rates))) if self._charge else 0
        return dict(kind='simulation', chassis_valid=True, chassis_reason=None,
                    position_raw=[self.x, -self.y, 0.], velocity_raw=[wx, -wy, 0., vx, -vy, 0.],
                    yaw_pitch_roll_raw=[-math.degrees(self.yaw), 0., 0.],
                    imu=dict(accel_raw=[ax/9.81, -ay/9.81, -1.], gyro_raw=[0., 0., -wz]),
                    esc=dict(angle_raw=angles, speed_raw=speeds, time_raw=[ms]*4, status_raw=[0]*4),
                    battery=dict(voltage_raw=round(9900+2700*self._charge), current_raw=-current,
                                 temp_raw=260, percent=round(100*self._charge), status_raw=0),
                    status_raw=status, gimbal_deg=dict(yaw=self.gimbal[0], pitch=self.gimbal[1]),
                    gimbal_deg_s=dict(yaw=self.gimbal_speed[0], pitch=self.gimbal_speed[1]))
