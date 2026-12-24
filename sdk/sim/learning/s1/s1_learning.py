"""Training runtime of S1 projects.

The project owns io.yaml (interface), model.py (PyTorch model) and train.py (task, reward,
optimizer). This module connects them to a simulator and stores the trained model as
model.onnx. An inference app gets it as C source, converted by onnx2c (see onnx_c.py).
"""
import argparse
import contextlib
from hashlib import sha256
import importlib.util
import os
import json
import math
import shutil
from pathlib import Path
import sys
import time
import warnings
from types import SimpleNamespace as NS

import numpy as np

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
sys.path.insert(0, str(SDK/'policy'))
sys.path.insert(0, str(SDK/'robot/s1/ros2/s1_ros2'))
import app_io
import onnx_c
sys.path.insert(0, str(SDK/'tools'))
import robot_config  # noqa: E402  the default device of s1 train lives there
DEVICE_DEFAULT, DEVICES = robot_config.OPTIONS['s1']['train.device'][:2]

VERSION = 3
SOURCES = ('io.yaml', 'model.py', 'train.py')
PPO_SOURCES = ('task.py', 'reward.py')
MODEL_FILES = ('model.c', 'model.hpp')  # generated into an inference app
OPSET = 17        # ONNX operator set of model.onnx
SAMPLES = 64      # reference inputs stored with the result
TOLERANCE = 1e-4  # allowed difference between PyTorch and the generated C
TWIST = {'linear.x': 'vx', 'linear.y': 'vy', 'angular.z': 'wz'}
DRIVES = ('velocity', 'cmd_vel', 'wheel_rates')  # outputs that move the chassis
# Outputs that do not move the chassis. Envs keeps their state itself, the same way for every engine:
# the gimbal turns at the commanded rate (as in s1_ros2.simulation), the LEDs show the commanded colour.
GIMBAL = ('yaw_speed', 'pitch_speed')  # /cmd_gimbal, rad/s: yaw left and pitch down are positive
COLOR = ('r', 'g', 'b', 'a')           # /leds/color, 0 to 1
GIMBAL_RATE = math.radians(180.)       # the robot scales faster commands down to this (onboard/controls.hpp)
GIMBAL_YAW = math.radians(250.)        # limit either side (simulation._GIMBAL_YAW)
GIMBAL_PITCH = (math.radians(-35.), math.radians(20.))  # up and down (simulation._GIMBAL_PITCH, pitch down positive)
GIMBAL_TIMEOUT = .3                    # s a gimbal command lasts, as the onboard watchdog
LED_START = (0., 198/255, 198/255)     # colour after power-on


def _vector(x=0., y=0., z=0.):
    return NS(x=x, y=y, z=z)


def _yaw(q):
    return math.atan2(2*(q.w*q.z + q.x*q.y), 1 - 2*(q.y*q.y + q.z*q.z))


def _read(message, field):
    value = message
    for i, key in enumerate(field.path):
        if field.yaw and i == len(field.path)-1:
            return _yaw(value)
        if not hasattr(value, key):
            raise ValueError(f'{field.text}: 学習用 SIM の {field.signal} に {key} はありません。'
                             f'使えるのは {", ".join(vars(value))} です')
        value = getattr(value, key)
    if field.index is not None:
        if not isinstance(value, (list, tuple)) or field.index >= len(value):
            raise ValueError(f'{field.text}: 番号 {field.index} の要素がありません')
        value = value[field.index]
    if isinstance(value, (NS, list, tuple)):
        raise ValueError(f'{field.text}: 数値のフィールドまで書いてください')
    return float(value)


class Env:
    """One simulated S1 seen through the model interface of io.yaml.

    sim is the simulator itself (sim.x, sim.y, sim.yaw, sim.contact). Use it for
    rewards. The model only sees observe().
    """
    def __init__(self, simulator, model, engine):
        self.simulator, self.model, self.engine = simulator, model, engine
        self.signals = list(dict.fromkeys(f.signal for f in model['inputs']))
        self.drive = _drive(model)
        if not self.drive or any(f.signal != self.drive for f in model['outputs']) or 'joints' in self.signals:
            raise ValueError('gimbal、led_color、joints を使うモデルや、車体を動かす出力のないモデルは、'
                             'run.env() ではなく run.envs() で学習してください')
        self.sim = None
        self.manual = {}

    def reset(self, x=0., y=0., yaw=0.):
        """Start a new episode at this pose (m, m, rad). Values given by set() are cleared."""
        self.sim = sim = self.simulator()
        if hasattr(sim, 'place'):
            sim.place(x, y, yaw)
        else:
            sim.x, sim.y, sim.yaw = float(x), float(y), float(yaw)
            if hasattr(sim, 'data'):  # MuJoCo keeps the pose in its own state
                sim.data.qpos[:3] = x, y, yaw
        self.manual = {}
        self.packet = None

    def set(self, name, **fields):
        """Supply an input the simulator does not produce, e.g. set('target', x=1., y=0.)."""
        if name not in self.signals:
            raise ValueError(f'{name} は io.yaml の model.inputs にありません')
        message = _vector() if name == 'target' else NS()
        for key, value in fields.items():
            setattr(message, key, value)
        self.manual[name] = message

    def message(self, name):
        if name in self.manual:
            return self.manual[name]
        sim, packet = self.sim, self.packet
        vx = vy = wz = ax = ay = 0.
        if packet:
            vx, vy = packet['velocity_raw'][3], -packet['velocity_raw'][4]
            wz = -packet['imu']['gyro_raw'][2]
            ax, ay = 9.81*packet['imu']['accel_raw'][0], -9.81*packet['imu']['accel_raw'][1]
        orientation = NS(x=0., y=0., z=math.sin(sim.yaw/2), w=math.cos(sim.yaw/2))
        if name == 'pose':
            return NS(pose=NS(pose=NS(position=_vector(sim.x, sim.y), orientation=orientation)),
                      twist=NS(twist=NS(linear=_vector(vx, vy), angular=_vector(z=wz))))
        if name == 'imu':
            return NS(orientation=orientation, angular_velocity=_vector(z=wz),
                      linear_acceleration=_vector(ax, ay, 9.81))
        raise ValueError(f'入力 {name} は学習用 SIM が作りません。train.py で env.set({name!r}, ...) を呼んでください')

    def observe(self):
        """Model input x, in the order of model.inputs."""
        if self.sim is None:
            raise ValueError('先に env.reset() を呼んでください')
        messages = {name: self.message(name) for name in self.signals}
        return np.array([_read(messages[f.signal], f) for f in self.model['inputs']], dtype=np.float32)

    def act(self, y):
        """Apply the model output y, in the order of model.outputs."""
        y = np.asarray(y, dtype=np.float64).reshape(-1)
        if y.shape != (len(self.model['outputs']),) or not np.isfinite(y).all():
            raise ValueError(f'env.act(y) には有限の値を {len(self.model["outputs"])} 個渡してください: {y}')
        if self.drive == 'wheel_rates':
            rates = [0.]*4
            for field, value in zip(self.model['outputs'], y):
                rates[field.index] = float(value)
            self.sim.apply('wheels', rad_s=rates)
        else:
            command = dict(vx=0., vy=0., wz=0.)
            for field, value in zip(self.model['outputs'], y):
                command[TWIST['.'.join(field.path)]] = float(value)
            self.sim.apply('drive', **command)

    def stop(self):
        self.sim.apply('stop')

    def step(self, dt):
        """Advance the simulator by dt seconds."""
        self.packet = self.sim.step(dt)


def _drive(model):
    """The output signal that moves the chassis (None without one), after checking the fields of all outputs."""
    drives = {f.signal for f in model['outputs']} & set(DRIVES)
    if len(drives) > 1:
        raise ValueError('車体を動かす出力は 1 つの信号にまとめてください: ' + '、'.join(sorted(drives)))
    drive = drives.pop() if drives else None
    for field in model['outputs']:
        path = '.'.join(field.path)
        if field.signal == 'gimbal':
            if path not in GIMBAL or field.index is not None:
                raise ValueError(f'{field.text}: gimbal で使えるのは ' + '、'.join(GIMBAL) + ' です')
        elif field.signal == 'led_color':
            if path not in COLOR or field.index is not None:
                raise ValueError(f'{field.text}: led_color で使えるのは ' + '、'.join(COLOR) + ' です')
        elif field.signal == 'ball':
            continue  # a detector: nothing to apply to the chassis. Its training compares with envs.marker().
        elif field.signal != drive:
            raise ValueError(f'{field.text}: 学習用 SIM が扱える出力は ' + '、'.join(DRIVES + ('gimbal', 'led_color')) + ' です')
        elif drive == 'wheel_rates':
            if path != 'data' or field.index is None or field.index > 3:
                raise ValueError(f'{field.text}: wheel_rates.data.0〜data.3 を使ってください')
        elif path not in TWIST or field.index is not None:
            raise ValueError(f'{field.text}: 学習用 SIM で使えるのは linear.x、linear.y、angular.z です')
    return drive


class _Joints(tuple):
    """position or velocity of /joint_states where only the gimbal joints (4 and 5) exist."""
    def __new__(cls, wheel, yaw, pitch):
        self = super().__new__(cls, (None, None, None, None, yaw, pitch))
        self.wheel = wheel
        return self


def _read_all(message, field, count, ops=None):
    """_read for count chassis at once: the leaves of message are arrays of length count (or numbers)."""
    import batch
    o = ops or batch.NUMPY
    value = message
    for i, key in enumerate(field.path):
        if field.yaw and i == len(field.path)-1:
            value = o.arctan2(2*(value.w*value.z + value.x*value.y), 1 - 2*(value.y*value.y + value.z*value.z))
            break
        if not hasattr(value, key):
            raise ValueError(f'{field.text}: 学習用 SIM の {field.signal} に {key} はありません。'
                             f'使えるのは {", ".join(vars(value))} です')
        value = getattr(value, key)
    if field.index is not None:
        if not isinstance(value, (list, tuple)) or field.index >= len(value):
            raise ValueError(f'{field.text}: 番号 {field.index} の要素がありません')
        if isinstance(value, _Joints) and field.index < 4:
            raise ValueError(f'{field.text}: {value.wheel}')
        value = value[field.index]
    if isinstance(value, (NS, list, tuple)):
        raise ValueError(f'{field.text}: 数値のフィールドまで書いてください')
    if o is batch.NUMPY:
        return np.broadcast_to(np.asarray(value, dtype=np.float64), (count,))
    return o.array(value).expand(count)


# Domain randomization of run.envs(): training.json "randomize", run.randomize(...) or run.envs(randomize=...).
# A range is [low, high] (uniform, drawn per chassis at every envs.reset()), or one number for a fixed value.
RANDOMIZE = {
    'observation_noise': 'モデルの入力に足す正規分布の雑音の標準偏差（入力の単位）。数値 1 個か、入力ごとのリスト',
    'action_delay': '出力が機体に届くまでの遅れ（envs.act() の回数）。整数か [最小, 最大]',
    'friction': '車輪の滑りにくさ（滑りに対する駆動力の傾き）の倍率',
    'mass': '質量（と慣性モーメント）の倍率',
    'drive_force': '車輪 1 個が出せる力（4 N）の倍率',
}
DYNAMICS = ('friction', 'mass', 'drive_force')


def randomization(settings, inputs=None):
    """Checked randomization settings: a dict of the RANDOMIZE keys that are used, or None for none."""
    if settings is None or settings is False or settings == {}:
        return None
    if not isinstance(settings, dict) or not settings.keys() <= RANDOMIZE.keys():
        raise ValueError('randomize に書けるのは ' + '、'.join(RANDOMIZE) + ' です')
    checked = {}
    for key, value in settings.items():
        if value is None:
            continue
        if key == 'observation_noise':
            values = value if isinstance(value, (list, tuple)) else [value]
            if (not values or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values)
                    or (inputs is not None and len(values) not in (1, inputs))):
                raise ValueError('randomize.observation_noise は 0 以上の数値 1 個か、入力の数と同じ長さのリストにしてください')
            checked[key] = [float(v) for v in values] if isinstance(value, (list, tuple)) else float(value)
            continue
        low, high = value if isinstance(value, (list, tuple)) and len(value) == 2 else (value, value)
        if key == 'action_delay':
            if type(low) is not int or type(high) is not int or not 0 <= low <= high <= 50:
                raise ValueError('randomize.action_delay は 0〜50 の整数か [最小, 最大] にしてください')
            checked[key] = [low, high]
        else:
            if (type(low) not in (int, float) or type(high) not in (int, float) or not math.isfinite(low)
                    or not math.isfinite(high) or not 0 < low <= high <= 10):
                raise ValueError(f'randomize.{key} は 0 より大きく 10 以下の数値か [最小, 最大] にしてください')
            checked[key] = [float(low), float(high)]
    return checked or None


class Envs:
    """Several simulated S1 advanced together, seen through the model interface of io.yaml.

    Every value has one row per chassis: observe() is (count, inputs), act() takes (count, outputs),
    and x, y, yaw, contact are arrays of length count. Use those for rewards.
    The arrays are numpy, or with run.envs(tensors=True) PyTorch tensors on run.torch_device (envs.ops says which).
    randomize (see RANDOMIZE) adds observation noise, action delay and per-chassis dynamics drawn at reset().
    """
    def __init__(self, bodies, model, engine, randomize=None, seed=0, tensors=False):
        import batch
        if not tensors and bodies.ops.name == 'torch':  # numpy unless asked for tensors
            bodies = batch.NumpyView(bodies)
        self.bodies, self.model, self.engine, self.count = bodies, model, engine, bodies.count
        self.ops = bodies.ops
        self.signals = list(dict.fromkeys(f.signal for f in model['inputs']))
        self.image = app_io.training_input_width(model) != len(model['inputs'])  # the input is one camera frame
        self.ball_x = self.ball_y = None  # set by ball()
        self.drive = _drive(model)
        self.randomize = randomization(randomize, len(model['inputs']))
        if self.randomize and set(self.randomize) & set(DYNAMICS) and not hasattr(bodies, 'configure'):
            raise ValueError(f'{engine} の車体は摩擦・質量・駆動力のばらつきに対応していません')
        self._rng = np.random.default_rng([seed, 1])
        self._noise = None
        if self.randomize and self.ops.name == 'torch':
            self._noise = self.ops.torch.Generator(device=self.ops.device)
            self._noise.manual_seed(int(self._rng.integers(2**62)))
        self.state = None
        self.manual = {}
        self._queue = []
        self._gimbal_reset()

    def _gimbal_reset(self):
        o = self.ops
        zero = o.zeros(self.count)
        self.gimbal_yaw, self.gimbal_pitch = zero, o.copy(zero)  # rad against the chassis: left and down positive
        self._gimbal_speed = o.zeros((self.count, 2))            # measured, rad/s
        self._gimbal_rate = o.zeros((self.count, 2))             # commanded, rad/s
        self._gimbal_left = 0.                                   # s the command still lasts
        self.led = o.tile(LED_START, self.count)                 # r, g, b in 0 to 1

    def _rows(self, value, name):
        o = self.ops
        if o.name == 'numpy' and hasattr(value, 'detach'):  # a tensor given to numpy envs
            value = value.detach().cpu().numpy()
        value = o.array(value)
        if value.ndim > 1 or (value.ndim == 1 and len(value) != self.count) or not bool(o.all(o.isfinite(value))):
            raise ValueError(f'{name} は数値 1 個か、車体の数（{self.count}）と同じ長さの配列にしてください')
        if o.name == 'numpy':
            return np.broadcast_to(value, (self.count,)).copy()
        return value.expand(self.count).clone()

    def _draw(self):
        """Per-chassis dynamics and delays of the next episode."""
        r, n = self.randomize or {}, self.count
        if set(r) & set(DYNAMICS):
            params = np.ones((n, 3))
            for column, key in enumerate(DYNAMICS):
                if key in r:
                    params[:, column] = self._rng.uniform(*r[key], n)
            self.bodies.configure(params)
        elif self.bodies.params is not None:  # the bodies are shared: undo what other envs configured
            self.bodies.configure(None)
        self._delay = None
        if 'action_delay' in r:
            low, high = r['action_delay']
            self._delay = self.ops.array(self._rng.integers(low, high + 1, n), np.float64)

    def reset(self, x=0., y=0., yaw=0.):
        """Start a new episode on every chassis. Each argument is one number or an array of length count."""
        x, y, yaw = self._rows(x, 'x'), self._rows(y, 'y'), self._rows(yaw, 'yaw')
        self._draw()
        self.state = self.bodies.place(x, y, yaw)
        self.manual = {}
        self._queue = []
        self._gimbal_reset()
        self.ball_x = self.ball_y = None

    def ball(self, x, y):
        """Put the red ball of a ball world on the floor at x, y (m, odom frame). After reset(), before observe().

        Each argument is one number or an array of length count. The camera of every chassis then sees its own ball.
        """
        self._started()
        if not hasattr(self.bodies, 'ball'):
            import batch
            raise ValueError(batch.CAMERA_ONLY)
        x, y = self._rows(x, 'x'), self._rows(y, 'y')
        if float(self.ops.amax(self.ops.maximum(self.ops.abs(x), self.ops.abs(y)))) > 1.9:
            raise ValueError('球は壁の内側（x、y とも ±1.9 m 以内）に置いてください')
        self.bodies.ball(x, y)
        self.ball_x, self.ball_y = x, y

    def marker(self):
        """The ball as each camera sees it, shape (count, 4): action (0 seen, 1 not seen), centre x and y in pixels of
        the 640x360 image, and scale (the diameter in pixels). The values of local/ball (ImageMarker). A ball world only."""
        self._started()
        if not hasattr(self.bodies, 'marker'):
            import batch
            raise ValueError(batch.CAMERA_ONLY)
        if self.ball_x is None:
            raise ValueError('先に envs.ball(x, y) で球を置いてください')
        return self.bodies.marker()

    def set(self, name, **fields):
        """Supply an input the simulator does not produce, e.g. set('target', x=xs, y=ys)."""
        if name not in self.signals:
            raise ValueError(f'{name} は io.yaml の model.inputs にありません')
        message = _vector() if name == 'target' else NS()
        for key, value in fields.items():
            setattr(message, key, self._rows(value, f'{name}.{key}'))
        self.manual[name] = message

    def _message(self, name):
        if name in self.manual:
            return self.manual[name]
        o, s = self.ops, self.state
        orientation = NS(x=0., y=0., z=o.sin(s['yaw']/2), w=o.cos(s['yaw']/2))
        if name == 'pose':
            return NS(pose=NS(pose=NS(position=_vector(s['x'], s['y']), orientation=orientation)),
                      twist=NS(twist=NS(linear=_vector(s['vx'], s['vy']), angular=_vector(z=s['wz']))))
        if name == 'imu':
            return NS(orientation=orientation, angular_velocity=_vector(z=s['wz']),
                      linear_acceleration=_vector(s['ax'], s['ay'], 9.81))
        if name == 'ball' and hasattr(self.bodies, 'marker') and self.ball_x is not None:
            # local/ball of a ball world: what a perfect detector would publish for the present camera image.
            action, x, y, scale = self.marker().T
            return NS(action=action, position=NS(x=x, y=y), scale=scale)
        if name == 'joints':
            # /joint_states: four wheels, then gimbal_joint and blaster_joint. Only the gimbal is simulated here.
            wheel = 'joints の 0〜3（車輪）は学習用 SIM が作りません。4（gimbal_joint）と 5（blaster_joint）を使ってください'
            return NS(position=_Joints(wheel, self.gimbal_yaw, self.gimbal_pitch),
                      velocity=_Joints(wheel, self._gimbal_speed[:, 0], self._gimbal_speed[:, 1]))
        raise ValueError(f'入力 {name} は学習用 SIM が作りません。train.py で envs.set({name!r}, ...) を呼んでください')

    def _started(self):
        if self.state is None:
            raise ValueError('先に envs.reset() を呼んでください')

    def observe(self):
        """Model inputs, shape (count, inputs), in the order of model.inputs (float32 numpy, or a tensor)."""
        self._started()
        o = self.ops
        if self.image:
            # The camera frame as the app gets it: every byte of the 640x360 YUY2 image as a float32.
            if not hasattr(self.bodies, 'camera'):
                import batch
                raise ValueError(batch.CAMERA_ONLY)
            if self.ball_x is None:
                raise ValueError('先に envs.ball(x, y) で球を置いてください')
            return o.array(self.bodies.camera(), o.float32)
        messages = {name: self._message(name) for name in self.signals}
        x = o.stack([_read_all(messages[f.signal], f, self.count, o) for f in self.model['inputs']], axis=1)
        noise = (self.randomize or {}).get('observation_noise')
        if noise is not None:
            if o.name == 'torch':
                x = x + o.array(noise)*o.torch.randn(x.shape, generator=self._noise, dtype=x.dtype, device=o.device)
            else:
                x = x + np.asarray(noise)*self._rng.standard_normal(x.shape)
        return o.array(x, o.float32)

    def _delayed(self, y):
        """The outputs that reach each chassis now: those of action_delay calls ago (NaN rows before the first)."""
        o = self.ops
        self._queue = (self._queue + [y])[-(int(self.randomize['action_delay'][1]) + 1):]
        queue = o.stack(self._queue, axis=0)                        # (calls, count, outputs)
        age = len(self._queue) - 1 - self._delay                    # row of the queue for each chassis
        rows = o.clip(age, 0, len(self._queue) - 1)
        if o.name == 'torch':
            picked = queue[rows.long(), o.torch.arange(self.count, device=o.device)]
        else:
            picked = queue[rows.astype(int), np.arange(self.count)]
        return o.where((age >= 0)[:, None], picked, o.inf*0)      # nothing commanded yet: NaN

    def act(self, y):
        """Apply the model outputs, shape (count, outputs), in the order of model.outputs."""
        self._started()
        o = self.ops
        if o.name == 'numpy' and hasattr(y, 'detach'):  # a tensor given to numpy envs
            y = y.detach().cpu().numpy()
        y = o.array(y)
        if tuple(y.shape) != (self.count, len(self.model['outputs'])):
            raise ValueError(f'envs.act(y) には、形 ({self.count}, {len(self.model["outputs"])}) の値を渡してください: '
                             f'形 {tuple(y.shape)}')
        if not bool(o.all(o.isfinite(y))):
            raise ValueError('envs.act(y) の y に NaN か無限大が入っています（モデルの出力が有限ではありません）。'
                             'model.py の計算（0 での割り算、log、発散した学習）と train.py の学習率を確認してください')
        outputs = list(enumerate(self.model['outputs']))
        if self.randomize and self._delay is not None:
            y = self._delayed(y)
            waiting = ~o.isfinite(y[:, 0])
            # Before the first command arrives the chassis and gimbal stand still, the LEDs keep their colour.
            moving = o.where(waiting[:, None], 0., y)
            y = o.cat([moving[:, i:i+1] if field.signal != 'led_color' else y[:, i:i+1] for i, field in outputs], axis=1)
        if self.drive == 'wheel_rates':
            rates = o.zeros((self.count, 4))
            for i, field in outputs:
                if field.signal == self.drive:
                    rates[:, field.index] = y[:, i]
            try:
                self.bodies.wheels(rates)
            except ValueError as error:
                import batch
                raise batch.for_output(error, self.drive) from None
        elif self.drive:
            command = o.zeros((self.count, 3))
            for i, field in outputs:
                if field.signal == self.drive:
                    command[:, 'vx vy wz'.split().index(TWIST['.'.join(field.path)])] = y[:, i]
            try:
                self.bodies.drive(command)
            except ValueError as error:
                import batch
                raise batch.for_output(error, self.drive) from None  # names velocity or cmd_vel, not both
        if any(field.signal == 'gimbal' for _, field in outputs):
            rate = o.zeros((self.count, 2))
            for i, field in outputs:
                if field.signal == 'gimbal':
                    rate[:, GIMBAL.index(field.path[0])] = y[:, i]
            # As on the robot: a faster command keeps its direction and is scaled down to the limit.
            self._gimbal_rate = rate/o.maximum(1., o.amax(o.abs(rate), axis=1, keepdims=True)/GIMBAL_RATE)
            self._gimbal_left = GIMBAL_TIMEOUT
        if any(field.signal == 'led_color' for _, field in outputs):
            color = o.cat([self.led, o.ones((self.count, 1))], axis=1)
            for i, field in outputs:
                if field.signal == 'led_color':
                    color[:, COLOR.index(field.path[0])] = y[:, i]
            # As on the robot: a colour outside 0 to 1 is ignored and the LEDs keep what they show.
            valid = o.all((color >= 0.) & (color <= 1.), axis=1)
            self.led = o.where(valid[:, None], color[:, :3], self.led)

    def stop(self):
        self._started()
        self.bodies.stop()
        self._queue = []
        self._gimbal_rate = self.ops.zeros((self.count, 2))

    def step(self, dt):
        """Advance every chassis by dt seconds."""
        self._started()
        o = self.ops
        self.state = self.bodies.step(dt)
        active = min(dt, self._gimbal_left)  # the gimbal stops when its command is older than GIMBAL_TIMEOUT
        self._gimbal_left -= active
        yaw = o.clip(self.gimbal_yaw + self._gimbal_rate[:, 0]*active, -GIMBAL_YAW, GIMBAL_YAW)
        pitch = o.clip(self.gimbal_pitch + self._gimbal_rate[:, 1]*active, *GIMBAL_PITCH)
        self._gimbal_speed = o.stack([yaw - self.gimbal_yaw, pitch - self.gimbal_pitch], axis=1)/dt
        self.gimbal_yaw, self.gimbal_pitch = yaw, pitch

    x = property(lambda self: self.state['x'], doc='positions m, odom frame')
    y = property(lambda self: self.state['y'])
    yaw = property(lambda self: self.state['yaw'], doc='headings rad, counterclockwise')
    contact = property(lambda self: self.state['contact'], doc='True where the chassis reached a wall in this step')
    device = property(lambda self: self.ops.device, doc='torch.device of the tensors, None for numpy')


# Where `--device auto` computes, and how many chassis each engine may advance together: robot_config
# (S1_AUTO_GPU, S1_PARALLEL) is the one place, measured in docs/MD/Technical/Environment/06-learning.md.
AUTO_GPU, PARALLEL = robot_config.S1_AUTO_GPU, robot_config.S1_PARALLEL
CUDA_IMAGE = 'S1_SIM_TORCH=cu128 ./dev-env/scripts/workspace build s1-sim'


def choose_device(requested, engine, parallel, cuda, cuda_build=True):
    """('cpu' or 'gpu', reason) for the requested device ('cpu', 'gpu' or 'auto') and whether CUDA works.

    cuda_build: PyTorch was built with CUDA (False for the CPU build of the s1-sim image)."""
    limit = AUTO_GPU.get(engine)
    faster = limit is not None and parallel >= limit
    if requested == 'cpu':
        return 'cpu', 'device: cpu の指定'
    if requested == 'gpu':
        if cuda:
            return 'gpu', 'device: gpu の指定'
        return 'cpu', 'device: gpu ですが、この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。' + (
            '' if cuda_build else f'この PyTorch は CPU 版です。CUDA 版は {CUDA_IMAGE} で入ります')
    if not cuda:
        reason = 'device: auto。この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。'
        if faster and not cuda_build:
            reason += (f'{engine} で並列数 {parallel}（{limit} 以上）では GPU のほうが速くなります。この PyTorch は CPU 版です。'
                       f'CUDA 版は {CUDA_IMAGE} で入ります')
        return 'cpu', reason
    if faster:
        return 'gpu', f'device: auto。{engine} で並列数 {parallel}（{limit} 以上）なので GPU'
    return 'cpu', (f'device: auto。{engine} で並列数 {parallel} では、測った範囲で CPU のほうが速いので CPU'
                   + (f'（GPU が速くなるのは {limit} 台から）' if limit else
                      '（MuJoCo の物理は CPU で計算します）' if engine == 'mujoco' else
                      f'（上限の {PARALLEL[engine]} 台まで CPU のほうが速いと測定済み。'
                      f'GPU で計算するには --device gpu を付けます）'))


ISAAC_SCENE = 64  # chassis of the Isaac scene at least, so that evaluate() can use 64 with a smaller parallel


class Run:
    """Settings of one `s1 train` and access to the simulators."""
    def __init__(self, args, model, metrics):
        self.engine, self.seed = args.engine, args.seed
        self.physics_generations = args.physics_generations
        self.parallel = args.parallel
        self.device = getattr(args, 'device', 'cpu')  # 'cpu' or 'gpu': where Isaac's PhysX and the user's model run
        self.isaac_device = 'cuda:0' if self.device == 'gpu' else 'cpu'
        self.randomization = randomization(getattr(args, 'randomize', None), len(model['inputs']))
        self._model, self._metrics, self._backends, self._batches = model, metrics, {}, {}
        self._made = 0

    @property
    def torch_device(self):
        """torch.device for the user's model: the GPU when device is 'gpu', else the CPU."""
        import torch
        return torch.device('cuda:0' if self.device == 'gpu' else 'cpu')

    def randomize(self, **settings):
        """Randomization of the envs made from now on (training.json's randomize until then). No argument: none.

        run.randomize(observation_noise=0.01, action_delay=[0, 2], friction=[0.5, 1.0], mass=[0.9, 1.2],
        drive_force=[0.7, 1.0]). A range is drawn per chassis at every envs.reset().
        """
        self.randomization = randomization(settings, len(self._model['inputs']))
        return self.randomization

    def envs(self, engine=None, count=None, tensors=False, randomize=None, world=None):
        """count chassis advanced together on the selected engine (default: training.json's parallel).

        envs('planar') is the fast kinematic simulator. MuJoCo runs in one process per CPU core,
        Isaac advances all chassis in one physics step.
        tensors=True: observe(), x, y, yaw, ... are PyTorch tensors on run.torch_device, and act() takes them.
        With the GPU, the planar simulator then runs in PyTorch on the GPU and Isaac's state stays there.
        randomize: None for run.randomize()/training.json, False for none, or a dict of RANDOMIZE settings.
        world: 'ball', 'ball-court', 'ball-dark' or 'ball-panels' (MuJoCo only). The arena then has a red ball that
        envs.ball(x, y) places, and with the model input camera_yuy2.data.* observe() is the rendered camera frame.
        """
        import batch
        engine = engine or self.engine
        count = self.parallel if count is None else count
        if type(count) is not int or count < 1:
            raise ValueError('並列数は 1 以上の整数にしてください')
        if engine not in ('planar', 'mujoco', 'isaac'):
            raise ValueError(f'エンジン {engine} はありません。planar、mujoco、isaac のどれかです')
        if world is not None:
            from s1_ros2 import scene
            if world not in scene.WORLDS[1:]:
                raise ValueError(f'world は {"、".join(scene.WORLDS[1:])} のどれかです: {world}')
            if engine != 'mujoco':
                raise ValueError(batch.CAMERA_ONLY)
        if engine == 'isaac':
            self._backend('isaac')  # starts the scene, with `parallel` chassis (at least ISAAC_SCENE)
            bodies = batch.IsaacBodies(self._backends['isaac'][2], count)
        elif engine == 'planar' and self.device == 'gpu' and (tensors or count >= AUTO_GPU['planar']):
            # On the GPU with tensors, or with numpy arrays from AUTO_GPU['planar'] chassis on (copied each step:
            # still faster there; below it the numpy planar simulator on the CPU is faster)
            key = engine, count, 'torch'
            if key not in self._batches:
                self._batches[key] = batch.PlanarBodies(count, batch.Torch(self.torch_device))
            bodies = self._batches[key]
        else:
            if (engine, count, world) not in self._batches:
                self._batches[engine, count, world] = (batch.PlanarBodies(count) if engine == 'planar'
                                                       else batch.Workers(engine, count, world=world))
            bodies = self._batches[engine, count, world]
        if tensors:
            if bodies.ops.name == 'torch' and bodies.ops.device != self.torch_device:
                bodies = batch.NumpyView(bodies)
            if bodies.ops.name == 'numpy':
                bodies = batch.TensorView(bodies, batch.Torch(self.torch_device))
        settings = self.randomization if randomize is None else randomize
        self._made += 1
        return Envs(bodies, self._model, engine, randomize=settings, seed=self.seed*1000 + self._made, tensors=tensors)

    def env(self, engine=None):
        """Env on the selected engine. env('planar') is the fast kinematic simulator."""
        engine = engine or self.engine
        return Env(self._backend(engine)[1], self._model, engine)

    def _backend(self, engine):
        """Start the simulator of an engine once."""
        if engine not in self._backends:
            if engine == 'planar':
                from s1_ros2.simulation import Simulation
                self._backends[engine] = (None, Simulation, None)
            else:
                from engines import make_engine
                context = (make_engine(engine, max(self.parallel, ISAAC_SCENE), self.isaac_device) if engine == 'isaac'
                           else make_engine(engine))
                backend = context.__enter__()
                self._backends[engine] = (context, backend.reset, backend)
        return self._backends[engine]

    def log(self, **row):
        """Append one line to metrics.jsonl and print it."""
        text = json.dumps(row)
        print(text, file=self._metrics, flush=True)
        print(text, flush=True)

    def close(self):
        for bodies in self._batches.values():
            bodies.close()
        for context, _, _ in self._backends.values():
            if context:
                context.__exit__(None, None, None)


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _digest(path):
    digest = sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


@contextlib.contextmanager
def _quiet():
    """Silence stdout and stderr, including text written by native code."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
        yield
    finally:
        try:  # text native code left in the C library's buffers belongs to the silenced part
            import ctypes
            ctypes.CDLL(None).fflush(None)
        except (OSError, AttributeError):
            pass
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (*saved, null):
            os.close(fd)


def export_onnx(net, model, out):
    """Write the trained torch model as model.onnx, with reference inputs and outputs for later checks."""
    import torch
    n, m = app_io.training_input_width(model), len(model['outputs'])
    net = net.cpu().float().eval()
    if n != len(model['inputs']):
        # 画像の照合には実際のバイト値の範囲を使い、黒、無彩色、赤い領域、雑音を含めます。
        xs = np.random.default_rng(0).integers(0, 256, (4, n), dtype=np.uint8).astype(np.float32)
        xs[1:3] = 128
        xs[2].reshape(360, 320, 4)[180:220, 100:120, 3] = 220
    else:
        xs = np.random.default_rng(0).uniform(-2, 2, (SAMPLES, n)).astype(np.float32)
    xs[0] = 0
    with torch.no_grad():
        ys = [net(torch.from_numpy(x)[None]) for x in xs]
    if any(not isinstance(y, torch.Tensor) or tuple(y.shape) != (1, m) for y in ys):
        raise ValueError(f'Model.forward() は形 (1, {m}) のテンソルを返してください')
    ys = torch.cat(ys).numpy().astype(np.float32)
    if not np.isfinite(ys).all():
        raise ValueError('Model.forward() が数値でない値を返しました。-2〜2 の入力で確認しています')
    try:
        # The exporter traces forward() once. dynamo=False selects the exporter that only needs the onnx package.
        # It announces its own replacement and prints the whole graph on failure. Neither helps the user here.
        with warnings.catch_warnings(), _quiet():
            warnings.simplefilter('ignore')
            torch.onnx.export(net, torch.zeros(1, n), str(out/'model.onnx'), input_names=['x'], output_names=['y'],
                              opset_version=OPSET, dynamo=False)
    except Exception as error:
        raise ValueError('モデルを ONNX に書き出せません。model.py で ONNX にない演算を使っている可能性があります。\n'
                         f'{type(error).__name__}: {str(error).strip().splitlines()[0]}') from error
    np.savez(out/'reference.npz', x=xs, y=ys)
    torch.save(net.state_dict(), out/'model.pt')  # the same weights for PyTorch, e.g. Model().load_state_dict(torch.load(...))
    return dict(torch=torch.__version__, opset=OPSET, parameters=sum(p.numel() for p in net.parameters()))


def ppo_sources(project):
    """Projects predating task_api use the SDK defaults. Never mix project and default hooks."""
    spec = project/'project.json'
    version = json.loads(spec.read_text()).get('task_api') if spec.is_file() else None
    if version not in (None, 1):
        raise ValueError('未対応の PPO task_api です')
    if version is None and not any((project/name).exists() for name in PPO_SOURCES):
        project = SDK/'policy/s1_app/examples/ppo'
    missing = [name for name in PPO_SOURCES if not (project/name).is_file()]
    if missing:
        raise ValueError(f'PPO の {", ".join(missing)} がありません')
    return {name: (project/name).read_bytes() for name in PPO_SOURCES}


def load(directory):
    """Manifest of a finished training, after checking that its files are the trained ones."""
    manifest = json.loads((directory/'manifest.json').read_text())
    if manifest.get('version') != VERSION:
        raise ValueError(f'{directory}: 学習結果の形式が違います。もう一度学習してください')
    if manifest.get('algorithm') == 'bc' and 'demonstrations.npz' not in manifest['files']:
        raise ValueError(f'{directory}: BC の demonstrations.npz の記録がありません')
    if 'task_api' in manifest or set(PPO_SOURCES).intersection(manifest['files']):
        if manifest.get('task_api') != 1 or not set(PPO_SOURCES).issubset(manifest['files']):
            raise ValueError(f'{directory}: PPO の task.py と reward.py の記録を確認してください')
    for name, digest in manifest['files'].items():
        if not (directory/name).is_file() or _digest(directory/name) != digest:
            raise ValueError(f'{directory/name}: 学習時から変更されています')
    return manifest


def convert(run):
    """model.c and model.hpp of a training result, checked against the outputs PyTorch gave at training."""
    manifest = load(run)
    source = onnx_c.convert(run/'model.onnx')
    image = manifest['io']['inputs'] == ['camera_yuy2.data.*']
    hpp = onnx_c.header(manifest['io']['inputs'], manifest['io']['outputs'], run/'model.onnx' if image else None)
    with np.load(run/'reference.npz', allow_pickle=False) as reference:
        xs, expected = reference['x'], reference['y']
    if image and xs.shape != (4, 360 * 1280):
        raise ValueError('YUY2 の照合入力の形が学習時と異なります')
    actual = onnx_c.run(source, hpp, xs, expected.shape[1])
    # float32 keeps about 7 digits, so an output in pixels (hundreds) is compared relative to its size
    error = (np.abs(actual - expected) / np.maximum(1.0, np.abs(expected))).max(axis=1)
    worst = int(error.argmax())
    if not np.isfinite(actual).all() or error[worst] > TOLERANCE:
        raise ValueError('生成した C のコードの出力が、学習時の PyTorch の出力と一致しません。\n'
                         'model.py の forward() で、テンソルの値によって if や for の回数を変えていないか確認してください'
                         '（ONNX には 1 回実行したときの計算だけが記録されます。分岐は torch.where で書きます）。\n'
                         f'  入力 x   {xs[worst][:32].tolist()}\n  PyTorch  {expected[worst].tolist()}\n'
                         f'  C        {actual[worst].tolist()}')
    return source, hpp, float(error.max()), manifest


def export_app(run, dest, io=None):
    """Put the trained model and the code generated from io.yaml into an app folder. User regions stay."""
    code, hpp, error, manifest = convert(run)
    source = run/'io.yaml'
    if io is not None:  # other topics or extra signals, same model interface
        _, model = app_io.require_model(io)
        if app_io.describe(model) != manifest['io']:
            raise ValueError(f'{io}: model は学習時と同じにしてください（変えられるのはトピック名と追加の信号です）')
        source = io
    cmake = dest/'CMakeLists.txt'
    if cmake.is_file() and 'ROBOT_MODEL_SOURCES' not in cmake.read_text():
        saved = app_io.backup(cmake)
        cmake.unlink()
        print(f'CMakeLists.txt を、model.c をビルドする形に作り直しました。元の内容は {saved.name} にあります。')
    if not cmake.is_file():
        shutil.copyfile(app_io.TEMPLATE/'CMakeLists.txt', cmake)
    if Path(source).resolve() != (dest/'io.yaml').resolve():
        shutil.copyfile(source, dest/'io.yaml')
    (dest/'model.c').write_text(code)
    (dest/'model.hpp').write_text(hpp)
    for old in ('weights.hpp',):  # from the earlier format
        (dest/old).unlink(missing_ok=True)
    info = app_io.generate_app(dest)
    record = dict(version=VERSION, training=run.name, parameters=manifest['parameters'], io=manifest['io'],
                  topics=info['topics'], engine=manifest['engine'], seed=manifest['seed'],
                  evaluation=manifest['evaluation'], pytorch_c_max_difference=error,
                  onnx_sha256=manifest['files']['model.onnx'],
                  files={name: _digest(dest/name) for name in MODEL_FILES})
    (dest/'model.json').write_text(json.dumps(record, indent=2, ensure_ascii=False)+'\n')
    print(f'model.onnx を onnx2c で model.c に変換しました。学習時の PyTorch の出力と一致しています（最大差 {error:.2g}）')


def verify_app(folder):
    """The model files of an inference app must still be the generated ones."""
    record = json.loads((folder/'model.json').read_text())
    files = record.get('files')
    if (record.get('version') != VERSION or not isinstance(files, dict)
            or set(files) != set(MODEL_FILES)
            or any(not (folder/name).is_file() or _digest(folder/name) != digest for name, digest in files.items())):
        raise ValueError(f'{folder.name}: model.c か model.hpp が学習結果と違います。'
                         'モデルを変えるときは学習用プロジェクトを直して学習し、s1 project new --from で作り直してください。')
    _, model = app_io.require_model(folder/'io.yaml')
    if app_io.describe(model) != record['io']:
        raise ValueError(f'{folder.name}: io.yaml の model が学習時と違います。変えられるのはトピック名と追加の信号です。')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--engine', choices=('planar', 'mujoco', 'isaac'), default='planar')
    parser.add_argument('--seed', type=int, default=43)
    parser.add_argument('--iterations', type=int)
    parser.add_argument('--physics-generations', type=int, default=3)
    parser.add_argument('--parallel', type=int, default=16, help='chassis advanced together by run.envs()')
    parser.add_argument('--device', choices=DEVICES, default=DEVICE_DEFAULT,
                        help="where Isaac's physics and the model run; gpu falls back to cpu when CUDA is not usable, "
                             "auto chooses by engine and parallel (choose_device)")
    args = parser.parse_args(argv)
    if not 1 <= args.parallel <= PARALLEL[args.engine]:
        parser.error(f'--parallel は {args.engine} では 1〜{PARALLEL[args.engine]} にしてください')
    project = args.project.resolve()
    missing = [name for name in SOURCES if not (project/name).is_file()]
    if missing:
        sys.exit(f'{", ".join(missing)} がありません。io.yaml を編集して s1 project generate {project.name} を実行してください')
    algorithm = None
    sources = {name: (project/name).read_bytes() for name in SOURCES}
    try:
        selected, model = app_io.require_model(project/'io.yaml')
        app_io.check_training(selected, model)
        if args.iterations is not None:
            app_io.check_goal_interface(model)
            sources.update(ppo_sources(project))
            spec = project/'project.json'
            algorithm = json.loads(spec.read_text()).get('algorithm', 'ppo') if spec.is_file() else 'ppo'
            if algorithm not in ('ppo', 'sac', 'bc'):
                raise ValueError('project.json の algorithm は ppo、sac、bc のいずれかです')
            if args.engine == 'isaac' and algorithm == 'ppo' and (project/'isaac_scene.py').is_file():
                sources['isaac_scene.py'] = (project/'isaac_scene.py').read_bytes()
            if algorithm == 'bc' and not (project/'demonstrations.npz').is_file():
                raise ValueError('BC には demonstrations.npz が必要です')
    except ValueError as error:
        sys.exit(str(error))
    try:  # randomize of training.json (the other settings arrive as options)
        settings = json.loads((project/'training.json').read_text()) if (project/'training.json').is_file() else {}
        args.randomize = randomization(settings.get('randomize') if isinstance(settings, dict) else None,
                                       len(model['inputs']))
    except (ValueError, json.JSONDecodeError) as error:
        sys.exit(f'training.json: {error}')
    sys.path.insert(0, str(project))
    try:
        import torch
        import onnx  # used by torch.onnx.export
    except ImportError as error:
        sys.exit(f'学習には PyTorch と onnx が必要です（{error}）。コンテナのイメージを作り直してください: dev-env/scripts/setup-s1-sim')
    requested = args.device
    args.device, reason = choose_device(requested, args.engine, args.parallel, torch.cuda.is_available(),
                                        torch.version.cuda is not None)
    print(reason if requested == 'gpu' and args.device == 'cpu' else f'計算に使う装置: {args.device}（{reason}）', flush=True)
    import model as user_model
    import train as user_train
    if not (isinstance(getattr(user_model, 'Model', None), type) and issubclass(user_model.Model, torch.nn.Module)):
        sys.exit(f'model.py に class Model(torch.nn.Module) がありません。s1 project generate {project.name} を実行してください')
    problem = app_io.check_model(user_model.Model, model, 's1', project.name)
    if problem:
        sys.exit(problem)
    out = args.output
    if args.engine != 'isaac' or not out.is_dir() or any(out.iterdir()):
        out.mkdir(parents=True, exist_ok=False)
    try:
        with (out/'metrics.jsonl').open('x') as metrics:
            run = Run(args, model, metrics)
            run.output, run.iterations, run.algorithm = out, args.iterations, algorithm
            if algorithm == 'bc':
                run.demonstrations = out/'demonstrations.npz'
                shutil.copyfile(project/'demonstrations.npz', run.demonstrations)
            if args.iterations is not None:
                from ppo_task import Task
                run.task = Task(sources)
            started = time.monotonic()
            try:
                net = user_train.train(run)
                trained = time.monotonic() - started
                if not isinstance(net, torch.nn.Module):
                    raise ValueError('train(run) は学習したモデル（model.py の Model）を返してください')
                evaluation = user_train.evaluate(net, run) if hasattr(user_train, 'evaluate') else None
            finally:
                run.close()
        exported = export_onnx(net, model, out)
        for name, data in sources.items():  # save the exact hooks executed by Task
            (out/name).write_bytes(data)
        manifest = dict(version=VERSION, engine=args.engine, seed=args.seed,
                        physics_generations=args.physics_generations, parallel=args.parallel, device=args.device,
                        requested_device=requested, randomize=args.randomize, train_seconds=round(trained, 1), **exported,
                        io=app_io.describe(model), evaluation=evaluation, numpy=np.__version__,
                        files={name: _digest(out/name) for name in ('model.onnx', 'reference.npz', 'model.pt', *sources)})
        if args.iterations is not None:
            manifest.update(algorithm=algorithm, iterations=args.iterations, task_api=1)
            if getattr(run, 'custom_learner', False):
                manifest['learner_type'] = 'custom'
            if algorithm == 'bc':
                manifest['files']['demonstrations.npz'] = _digest(run.demonstrations)
            manifest.pop('physics_generations')
        (out/'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+'\n')
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    except BaseException:
        # Keep the name free for the next attempt. Isaac's folder is a mount, so only empty it.
        if args.engine != 'isaac':
            shutil.rmtree(out, ignore_errors=True)
        else:
            for path in out.iterdir():
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
        raise


if __name__ == '__main__':
    try:
        main()
    except (ValueError, NotImplementedError) as error:
        sys.exit(f'{type(error).__name__}: {error}' if isinstance(error, NotImplementedError) else str(error))
