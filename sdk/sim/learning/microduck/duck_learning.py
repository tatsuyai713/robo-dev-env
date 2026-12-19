"""Training runtime of Microduck projects (`duck train NAME`).

The project owns io.yaml (the bridge signals the model reads and the intents it sends), model.py
(PyTorch model) and train.py (task, reward, optimizer), the same files as an S1 project. This module
connects them to a simulator through the same intent path as the robot (control.py: duck_bridge,
robotd's smoothing, the stock walk policy) and stores the trained model as model.onnx. An app gets
it as C source, converted by onnx2c, and runs as an LWRCL node next to duck_bridge.

Engines (training.json "engine", run.envs(engine)):
  mujoco     real biped physics with the stock walk policy in the loop (physics.py). GPU: MuJoCo Warp;
             CPU: the MuJoCo C library in threads.
  isaac      Isaac Lab PhysX with the stock walk policy (isaac_bodies.py).
  surrogate  a fitted velocity-response model of the robotd SIM (surrogate.py). Not physics.
"""
import argparse
import contextlib
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sys
import time
import warnings
from types import SimpleNamespace as NS

import numpy as np

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SDK/'policy'))
sys.path.insert(0, str(SDK/'tools'))
import app_io  # noqa: E402
import duck_app_io  # noqa: E402
import control  # noqa: E402

VERSION = 1
ROBOT = 'microduck'
SOURCES = ('io.yaml', 'model.py', 'train.py')
ENGINES = ('mujoco', 'surrogate', 'isaac')
DEVICES = ('auto', 'gpu', 'cpu')
OPSET = 17
SAMPLES = 64
# Inputs the training engines compute. Other inputs come from envs.set() (target) or are not available in training.
SIMULATED = ('odom', 'pose', 'imu', 'joints', 'applied')
OUTPUTS = duck_app_io.OUTPUTS


# ------------------------------------------------------------------ randomization

RANDOMIZE = {
    'observation_noise': 'モデルの入力に足す正規分布の雑音の標準偏差（入力の単位）。数値 1 個か、入力ごとのリスト',
    'command_delay': '出力が duck_bridge に届くまでの遅れ（envs.act() の回数）。整数か [最小, 最大]',
    'response_gain': '速度指令に掛ける倍率（弱い・強い機体）。[最小, 最大]',
    'deadband': '歩き出す指令の大きさ（約 0.18 m/s）に掛ける倍率。[最小, 最大]',
    'push': '押される強さ。{"speed": [最小, 最大] m/s, "interval": 平均間隔 s}',
    'odometry_scale': 'odom と pose の位置（試行の開始点からの移動量）に掛ける倍率。[最小, 最大]。robotd SIM のオドメトリは歩くと約 1.1 倍に読みます',
}


def randomization(settings, inputs=None):
    """Checked randomization settings, or None for none."""
    if settings is None or settings is False or settings == {}:
        return None
    if not isinstance(settings, dict) or not settings.keys() <= RANDOMIZE.keys():
        raise ValueError('randomize に書けるのは ' + '、'.join(RANDOMIZE) + ' です')
    checked = {}

    def pair(key, value, low_limit, high_limit, integer=False):
        low, high = value if isinstance(value, (list, tuple)) and len(value) == 2 else (value, value)
        kinds = (int,) if integer else (int, float)
        if (type(low) not in kinds or type(high) not in kinds or not math.isfinite(low) or not math.isfinite(high)
                or not low_limit <= low <= high <= high_limit):
            raise ValueError(f'randomize.{key} は {low_limit}〜{high_limit} の{"整数" if integer else "数値"}か [最小, 最大] にしてください')
        return [low, high] if integer else [float(low), float(high)]
    for key, value in settings.items():
        if value is None:
            continue
        if key == 'observation_noise':
            values = value if isinstance(value, (list, tuple)) else [value]
            if (not values or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values)
                    or (inputs is not None and len(values) not in (1, inputs))):
                raise ValueError('randomize.observation_noise は 0 以上の数値 1 個か、入力の数と同じ長さのリストにしてください')
            checked[key] = [float(v) for v in values] if isinstance(value, (list, tuple)) else float(value)
        elif key == 'command_delay':
            checked[key] = pair(key, value, 0, 50, integer=True)
        elif key in ('response_gain', 'deadband'):
            checked[key] = pair(key, value, 0.1, 3.0)
        elif key == 'odometry_scale':
            checked[key] = pair(key, value, 0.5, 2.0)
        elif key == 'push':
            if not isinstance(value, dict) or set(value) - {'speed', 'interval'} or 'speed' not in value:
                raise ValueError('randomize.push は {"speed": [最小, 最大], "interval": 秒} の形で書いてください')
            interval = value.get('interval', 3.0)
            if type(interval) not in (int, float) or not 0.1 <= interval <= 600:
                raise ValueError('randomize.push.interval は 0.1〜600 秒にしてください')
            checked[key] = dict(speed=pair('push.speed', value['speed'], 0., 2.), interval=float(interval))
    return checked or None


# ------------------------------------------------------------------ device choice

def cuda_available():
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


# Heuristics for CUDA-capable PCs, not hardware-specific crossover guarantees.
# The surrogate has a much lower per-body cost. Keep small NumPy batches on CPU.
# See docs/MD/Technical/Environment/06-learning.md for measured ranges.
AUTO_MUJOCO_GPU = 128
AUTO_SURROGATE_GPU = 8192


def choose_device(requested, engine, parallel, cuda):
    """('cpu' or 'gpu', reason) for the requested device ('auto', 'gpu' or 'cpu')."""
    if requested == 'cpu':
        return 'cpu', 'device: cpu の指定'
    if requested == 'gpu':
        if cuda:
            return 'gpu', 'device: gpu の指定'
        return 'cpu', 'device: gpu ですが、この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。'
    if not cuda:
        return 'cpu', 'device: auto。この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。'
    if engine == 'isaac':
        return 'gpu', 'device: auto。Isaac Lab では CUDA を利用'
    limit = AUTO_MUJOCO_GPU if engine == 'mujoco' else AUTO_SURROGATE_GPU
    if parallel >= limit:
        return 'gpu', f'device: auto。{engine} で並列数 {parallel}（{limit} 以上）なので GPU'
    return 'cpu', f'device: auto。{engine} で並列数 {parallel}（{limit} 未満）では CPU のほうが速いので CPU'


# ------------------------------------------------------------------ model interface

def _vector(x=0., y=0., z=0.):
    return NS(x=x, y=y, z=z)


def _quat(yaw, torch):
    zero = torch.zeros_like(yaw)
    return NS(x=zero, y=zero, z=torch.sin(yaw/2), w=torch.cos(yaw/2))


def _read(message, field, count, torch, device):
    value = message
    for i, key in enumerate(field.path):
        if field.yaw and i == len(field.path) - 1:
            value = torch.atan2(2*(value.w*value.z + value.x*value.y), 1 - 2*(value.y*value.y + value.z*value.z))
            break
        if not hasattr(value, key):
            raise ValueError(f'{field.text}: 学習用 SIM の {field.signal} に {key} はありません。'
                             f'使えるのは {", ".join(vars(value))} です')
        value = getattr(value, key)
    if field.index is not None:
        if not hasattr(value, 'shape') or value.dim() != 2 or field.index >= value.shape[1]:
            raise ValueError(f'{field.text}: 番号 {field.index} の要素がありません')
        value = value[:, field.index]
    if isinstance(value, NS) or (hasattr(value, 'dim') and value.dim() > 1):
        raise ValueError(f'{field.text}: 数値のフィールドまで書いてください')
    if not hasattr(value, 'shape'):
        return torch.full((count,), float(value), device=device)
    return value.float().expand(count)


class Envs:
    """Several simulated Microducks advanced together, seen through the model interface of io.yaml.

    observe() is (count, inputs), act() takes (count, outputs). x, y, yaw, fallen, ... have one row per duck.
    numpy arrays by default, PyTorch tensors on run.torch_device with run.envs(tensors=True).
    """

    def __init__(self, bodies, model, engine, randomize=None, seed=0, tensors=False):
        import torch
        self.torch, self.bodies, self.model, self.engine = torch, bodies, model, engine
        self.count, self.tensors = bodies.count, tensors
        self.device = bodies.device
        self.signals = list(dict.fromkeys(f.signal for f in model['inputs']))
        self.randomize = randomization(randomize, len(model['inputs']))
        self._rng = np.random.default_rng([seed, 2])
        self._generator = torch.Generator(device=self.device)
        self._generator.manual_seed(int(self._rng.integers(2**62)))
        self.state = None
        self.manual = {}
        self._queue = []
        self._delay = None
        self._gain = None
        self._push_left = None
        self._odometry = None
        self.time = 0.

    # -- helpers
    def _rows(self, value, name):
        t = self.torch
        if hasattr(value, 'detach'):
            value = value.detach().to(self.device, t.float32)
        else:
            value = t.as_tensor(np.asarray(value, dtype=np.float32), device=self.device)
        if value.dim() > 1 or (value.dim() == 1 and len(value) != self.count) or not bool(t.isfinite(value).all()):
            raise ValueError(f'{name} は数値 1 個か、ダックの数（{self.count}）と同じ長さの配列にしてください')
        return value.expand(self.count).clone()

    def _out(self, value):
        if self.tensors:
            return value
        return value.detach().cpu().numpy()

    def _draw(self):
        r, n, t = self.randomize or {}, self.count, self.torch
        self._delay = None
        if 'command_delay' in r:
            self._delay = t.as_tensor(self._rng.integers(r['command_delay'][0], r['command_delay'][1] + 1, n),
                                      device=self.device)
        self._gain = (t.as_tensor(self._rng.uniform(*r['response_gain'], n), dtype=t.float32, device=self.device)
                      if 'response_gain' in r else None)
        self._wake = (t.as_tensor(self._rng.uniform(*r['deadband'], n), dtype=t.float32, device=self.device)
                      if 'deadband' in r else None)
        if hasattr(self.bodies, 'configure'):
            self.bodies.configure(wake_scale=self._wake if self._wake is not None else t.ones(n, device=self.device))
        self._push_left = (t.as_tensor(self._rng.exponential(r['push']['interval'], n), dtype=t.float32,
                                       device=self.device) if 'push' in r else None)
        self._odometry = (t.as_tensor(self._rng.uniform(*r['odometry_scale'], n), dtype=t.float32, device=self.device)
                          if 'odometry_scale' in r else None)

    # -- API
    def reset(self, x=0., y=0., yaw=0.):
        """Start a new episode on every duck, standing at (x, y) m facing yaw rad (numbers or arrays)."""
        x, y, yaw = self._rows(x, 'x'), self._rows(y, 'y'), self._rows(yaw, 'yaw')
        self._draw()
        self.state = self.bodies.place(x, y, yaw)
        self.origin = (x.clone(), y.clone(), yaw.clone())
        self.manual = {}
        self._queue = []
        self.time = 0.

    def set(self, name, **fields):
        """Supply an input the simulator does not produce, e.g. set('target', x=xs, y=ys)."""
        if name not in self.signals:
            raise ValueError(f'{name} は io.yaml の model.inputs にありません')
        message = _vector() if name == 'target' else NS()
        for key, value in fields.items():
            setattr(message, key, self._rows(value, f'{name}.{key}'))
        self.manual[name] = message

    def _started(self):
        if self.state is None:
            raise ValueError('先に envs.reset() を呼んでください')

    def _message(self, name):
        if name in self.manual:
            return self.manual[name]
        t, s = self.torch, self.state
        orientation = NS(w=s['quat'][:, 0], x=s['quat'][:, 1], y=s['quat'][:, 2], z=s['quat'][:, 3])
        zero = t.zeros_like(s['x'])
        x, y = s['x'], s['y']
        if self._odometry is not None:
            # robotd's odometry integrates the gait: the distance walked reads off by a factor
            x = self.origin[0] + self._odometry*(x - self.origin[0])
            y = self.origin[1] + self._odometry*(y - self.origin[1])
        if name == 'odom':
            # duck_bridge's odometry: pose in the odom frame (the true pose unless odometry_scale), body-frame velocity
            return NS(pose=NS(pose=NS(position=_vector(x, y, s['z']), orientation=_quat(s['yaw'], t))),
                      twist=NS(twist=NS(linear=_vector(s['vx'], s['vy'], zero), angular=_vector(zero, zero, s['wz']))))
        if name == 'pose':
            return NS(pose=NS(position=_vector(x, y, s['z']), orientation=orientation))
        if name == 'imu':
            return NS(orientation=orientation, angular_velocity=_vector(s['gyro'][:, 0], s['gyro'][:, 1], s['gyro'][:, 2]))
        if name == 'joints':
            return NS(position=s['joint_pos'], velocity=s['joint_vel'])
        if name == 'applied':
            a = s['applied']
            return NS(linear=_vector(a[:, 0], a[:, 1], zero), angular=_vector(zero, zero, a[:, 2]))
        raise ValueError(f'入力 {name} は学習用 SIM が作りません。train.py で envs.set({name!r}, ...) を呼んでください')

    def observe(self):
        """Model inputs, shape (count, inputs), in the order of model.inputs."""
        self._started()
        t = self.torch
        messages = {name: self._message(name) for name in self.signals}
        x = t.stack([_read(messages[f.signal], f, self.count, t, self.device) for f in self.model['inputs']], dim=1)
        noise = (self.randomize or {}).get('observation_noise')
        if noise is not None:
            scale = t.as_tensor(noise, dtype=t.float32, device=self.device)
            x = x + scale*t.randn(x.shape, generator=self._generator, device=self.device)
        return self._out(x.float())

    def act(self, y):
        """Send the model outputs (count, outputs) through duck_bridge: cmd_vel, cmd_head, cmd_mouth."""
        self._started()
        t = self.torch
        y = self._rows_2d(y)
        if self._delay is not None:
            self._queue = (self._queue + [y])[-(int(self.randomize['command_delay'][1]) + 1):]
            queue = t.stack(self._queue)
            age = len(self._queue) - 1 - self._delay
            rows = age.clamp(0, len(self._queue) - 1)
            picked = queue[rows, t.arange(self.count, device=self.device)]
            arrived = age >= 0
            if not bool(arrived.all()):
                picked = picked.clone()
                picked[~arrived] = 0.
            y = picked
        outputs = self.model['outputs']
        twist = t.zeros(self.count, 3, device=self.device)
        head = None
        mouth = None
        for i, field in enumerate(outputs):
            if field.signal == 'velocity':
                twist[:, OUTPUTS['velocity'].index('.'.join(field.path))] = y[:, i]
            elif field.signal == 'head':
                head = self.bodies.intents.head.clone() if head is None else head
                head[:, field.index] = y[:, i]
            elif field.signal == 'mouth':
                mouth = y[:, i]
        if self._gain is not None:
            twist = twist*self._gain[:, None]
        if self._wake is not None:
            # A duck that wakes at wake*k: forward commands are shifted by (k - 1) * wake in front of the gait
            from surrogate import DEFAULTS
            shift = (self._wake - 1.)*DEFAULTS['wake']
            if self.engine in ('mujoco', 'isaac'):
                moving = twist[:, 0] > 0
                twist[:, 0] = t.where(moving, (twist[:, 0] - shift).clamp(min=0.), twist[:, 0])
        self.bodies.intents.move(twist)
        if head is not None:
            self.bodies.intents.look(head)
        if mouth is not None:
            self.bodies.intents.open_mouth(mouth)

    def _rows_2d(self, y):
        t = self.torch
        if hasattr(y, 'detach'):
            y = y.detach().to(self.device, t.float32)
        else:
            y = t.as_tensor(np.asarray(y, dtype=np.float32), device=self.device)
        n = len(self.model['outputs'])
        if tuple(y.shape) != (self.count, n):
            raise ValueError(f'envs.act(y) には、形 ({self.count}, {n}) の値を渡してください: 形 {tuple(y.shape)}')
        if not bool(t.isfinite(y).all()):
            raise ValueError('envs.act(y) の y に NaN か無限大が入っています（モデルの出力が有限ではありません）。'
                             'model.py の計算（0 での割り算、log、発散した学習）と train.py の学習率を確認してください')
        return y

    def stop(self):
        """Zero velocity now (what duck_bridge sends when cmd_vel stops)."""
        self._started()
        self.bodies.intents.stop()
        self._queue = []

    def step(self, dt):
        """Advance every duck by dt seconds (robotd ticks of 20 ms)."""
        self._started()
        started = time.perf_counter()
        ticks = max(1, round(dt/control.TICK))
        for _ in range(ticks):
            if self._push_left is not None:
                self._push_left -= control.TICK
                due = self._push_left <= 0
                if bool(due.any()):
                    t, r = self.torch, self.randomize['push']
                    speed = t.as_tensor(self._rng.uniform(*r['speed'], self.count), dtype=t.float32, device=self.device)
                    angle = t.as_tensor(self._rng.uniform(-math.pi, math.pi, self.count), dtype=t.float32, device=self.device)
                    kick = t.stack([speed*t.cos(angle), speed*t.sin(angle)], 1)*due[:, None].float()
                    self.bodies.push(kick)
                    self._push_left = t.where(due, t.as_tensor(self._rng.exponential(r['interval'], self.count),
                                                               dtype=t.float32, device=self.device), self._push_left)
            self.bodies.tick()
        self.time += ticks*control.TICK
        self.state = self.bodies.state()
        if hasattr(self.bodies, 'timed'):
            if self.device.type == 'cuda':
                self.torch.cuda.synchronize(self.device)  # count the queued GPU work in this step's time
            self.bodies.timed(time.perf_counter() - started)

    # -- state for rewards (true values, not what the model sees)
    x = property(lambda self: self._out(self.state['x']), doc='positions m (true, odom frame)')
    y = property(lambda self: self._out(self.state['y']))
    yaw = property(lambda self: self._out(self.state['yaw']), doc='headings rad, counterclockwise')
    vx = property(lambda self: self._out(self.state['vx']), doc='forward speed m/s (body frame)')
    vy = property(lambda self: self._out(self.state['vy']))
    wz = property(lambda self: self._out(self.state['wz']), doc='yaw rate rad/s')
    fallen = property(lambda self: self._out(self.state['fallen']), doc='True where the duck lies on the floor')
    head_yaw = property(lambda self: self._out(self.state['joint_pos'][:, control.JOINTS.index('head_yaw')]),
                        doc='head yaw joint rad (left positive)')
    mouth = property(lambda self: self._out(self.bodies.intents.mouth), doc='mouth opening 0..1 sent to robotd')
    applied = property(lambda self: self._out(self.state['applied']), doc='robotd smoothed twist (vx, vy, wz)')


class Run:
    """Settings of one `duck train` and access to the simulators."""

    def __init__(self, args, model, metrics):
        self.engine, self.seed, self.parallel = args.engine, args.seed, args.parallel
        self.iterations = getattr(args, 'iterations', None)
        if self.iterations is not None:
            self.algorithm = getattr(args, 'algorithm', 'ppo')
            if self.algorithm == 'bc':
                self.demonstrations = args.demonstrations
            self.task, self.reward = args.task, args.reward
        self.device = args.device  # 'cpu' or 'gpu', after the fallback
        self.requested_device = getattr(args, 'requested_device', args.device)  # 'auto', 'gpu' or 'cpu'
        self.randomization = randomization(getattr(args, 'randomize', None), len(model['inputs']))
        self._model, self._metrics, self._bodies = model, metrics, {}
        self._made = 0
        # Per engine: duck ticks advanced by envs.step (env-steps of 20 ms), ticks spent settling after
        # envs.reset, the seconds inside envs.step, and the devices and duck counts used. For the manifest.
        self.stats = {}
        self._started = self._last_output = time.monotonic()

    # A physics engine can run for minutes between two run.log() lines (the goal example's MuJoCo phase).
    HEARTBEAT_S = 30.0

    def heartbeat(self, engine):
        """Print a progress line when nothing was printed for HEARTBEAT_S seconds."""
        now = time.monotonic()
        if now - self._last_output < self.HEARTBEAT_S:
            return
        self._last_output = now
        stat = self.stats.get(engine, {})
        print(f'…学習中: {engine} でダックを歩かせています（開始から {now - self._started:.0f} 秒、'
              f'{engine} の累計 {stat.get("steps", 0):,} 歩。止まってはいません）', flush=True)

    @property
    def steps(self):
        """Duck ticks advanced by envs.step on every engine (without the settling after envs.reset)."""
        return sum(stat['steps'] for stat in self.stats.values())

    @property
    def torch_device(self):
        import torch
        return torch.device('cuda:0' if self.device == 'gpu' else 'cpu')

    def randomize(self, **settings):
        """Randomization of the envs made from now on. No argument: none."""
        self.randomization = randomization(settings, len(self._model['inputs']))
        return self.randomization

    def envs_device(self, engine, count, tensors=False):
        """torch.device of run.envs(engine, count, tensors).

        Normally run.torch_device. With device auto on the GPU, the surrogate is placed by its own count
        (AUTO_SURROGATE_GPU): a model that only takes numpy arrays is faster with the surrogate on the CPU
        below that, even while MuJoCo uses the GPU. tensors=True keeps run.torch_device, so that tensors and
        a model placed on run.torch_device stay on one device.
        """
        import torch
        device = self.torch_device
        if (engine == 'surrogate' and not tensors and self.requested_device == 'auto' and device.type == 'cuda'
                and count < AUTO_SURROGATE_GPU):
            return torch.device('cpu')
        return device

    def envs(self, engine=None, count=None, tensors=False, randomize=None):
        """count ducks advanced together on an engine (default: training.json's engine and parallel)."""
        engine = engine or self.engine
        count = self.parallel if count is None else count
        if type(count) is not int or count < 1:
            raise ValueError('並列数は 1 以上の整数にしてください')
        if engine not in ENGINES:
            raise ValueError(f'エンジン {engine} はありません。' + '、'.join(ENGINES) + ' のどれかです')
        device = self.envs_device(engine, count, tensors)
        key = engine, count, str(device)
        if key not in self._bodies:
            if engine == 'isaac':
                if self.engine != 'isaac':
                    raise ValueError('Isaac を使うには duck train NAME --engine isaac を指定してください')
                import isaac_bodies
                if not hasattr(self, '_world'):
                    self._world = isaac_bodies.World(max(64, self.parallel, count), device)
                bodies = isaac_bodies.IsaacBodies(self._world, count, device)
            elif engine == 'mujoco':
                if self.engine == 'isaac':
                    raise ValueError('MuJoCo の学習には --engine mujoco を指定してください')
                import physics
                bodies = physics.WalkBodies(count, device)
            else:
                import surrogate
                bodies = surrogate.SurrogateBodies(count, device)
            self._bodies[key] = _Counting(bodies, self)
        settings = self.randomization if randomize is None else randomize
        self._made += 1
        return Envs(self._bodies[key], self._model, engine, randomize=settings, seed=self.seed*1000 + self._made,
                    tensors=tensors)

    def env(self, engine=None):
        """One duck (count 1). Values are arrays of length 1."""
        return self.envs(engine, 1)

    def log(self, **row):
        text = json.dumps(row)
        print(text, file=self._metrics, flush=True)
        print(text, flush=True)
        self._last_output = time.monotonic()

    def _stat(self, bodies):
        stat = self.stats.setdefault(bodies.engine, dict(steps=0, settle_steps=0, step_seconds=0., devices=[], counts=[]))
        device = 'gpu' if bodies.device.type == 'cuda' else 'cpu'
        if device not in stat['devices']:
            stat['devices'].append(device)
        if bodies.count not in stat['counts']:
            stat['counts'].append(bodies.count)
        return stat

    def throughput(self):
        """{engine: {env_steps, settle_steps, step_seconds, env_steps_per_second, devices, counts}}.

        env_steps_per_second is env-steps per second inside envs.step on that engine alone. The surrogate is
        a fitted response, not physics: its rate is not comparable with mujoco's, so the two are kept apart.
        """
        result = {}
        for engine, stat in self.stats.items():
            seconds = stat['step_seconds']
            result[engine] = dict(env_steps=stat['steps'], settle_steps=stat['settle_steps'],
                                  step_seconds=round(seconds, 1),
                                  env_steps_per_second=round(stat['steps']/seconds) if seconds > 0 else None,
                                  devices=list(stat['devices']), counts=sorted(stat['counts']))
        return result

    def close(self):
        for bodies in self._bodies.values():
            bodies.close()


class _Counting:
    """Bodies that count the duck ticks they simulate, per engine (Run.stats)."""

    def __init__(self, bodies, run):
        self._b, self._run = bodies, run

    def __getattr__(self, name):
        return getattr(self._b, name)

    def tick(self):
        self._b.tick()
        self._run._stat(self._b)['steps'] += self._b.count
        self._run.heartbeat(self._b.engine)

    def place(self, *args, **kwargs):
        state = self._b.place(*args, **kwargs)
        self._run._stat(self._b)['settle_steps'] += self._b.count*getattr(self._b, 'ticks', 0)
        return state

    def timed(self, seconds):
        self._run._stat(self._b)['step_seconds'] += seconds


# ------------------------------------------------------------------ export

def _digest(path):
    digest = sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


@contextlib.contextmanager
def _quiet():
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
        yield
    finally:
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (*saved, null):
            os.close(fd)


def export_onnx(net, model, out):
    """model.onnx, reference inputs/outputs and model.pt. Same rules as S1 (s1_learning.export_onnx)."""
    import torch
    n, m = len(model['inputs']), len(model['outputs'])
    net = net.cpu().float().eval()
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
        with warnings.catch_warnings(), _quiet():
            warnings.simplefilter('ignore')
            torch.onnx.export(net, torch.zeros(1, n), str(out/'model.onnx'), input_names=['x'], output_names=['y'],
                              opset_version=OPSET, dynamo=False)
    except Exception as error:
        raise ValueError('モデルを ONNX に書き出せません。model.py で ONNX にない演算を使っている可能性があります。\n'
                         f'{type(error).__name__}: {str(error).strip().splitlines()[0]}') from error
    np.savez(out/'reference.npz', x=xs, y=ys)
    torch.save(net.state_dict(), out/'model.pt')
    return dict(torch=torch.__version__, opset=OPSET, parameters=sum(p.numel() for p in net.parameters()))


def load(directory):
    """Manifest of a finished training, after checking that its files are the trained ones."""
    manifest = json.loads((Path(directory)/'manifest.json').read_text())
    if manifest.get('version') != VERSION or manifest.get('robot') != ROBOT:
        raise ValueError(f'{directory}: Microduck の学習結果の形式ではありません。もう一度 duck train で学習してください')
    for name, digest in manifest['files'].items():
        if not (Path(directory)/name).is_file() or _digest(Path(directory)/name) != digest:
            raise ValueError(f'{Path(directory)/name}: 学習時から変更されています')
    return manifest


def gpu_name():
    try:
        import torch
        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:
        return None


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def training_sources(project, ppo):
    sources = {name: project/name for name in SOURCES}
    if ppo:
        # Projects made without local hooks run the SDK defaults. Snapshot the exact inputs used.
        template = SDK/'policy/duck_app/examples/ppo'
        for name in ('task.py', 'reward.py'):
            sources[name] = project/name if (project/name).exists() else template/name
    return sources


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--engine', choices=ENGINES, default='mujoco')
    parser.add_argument('--seed', type=int, default=43)
    parser.add_argument('--parallel', type=int, default=256)
    parser.add_argument('--device', choices=DEVICES, default='auto')
    parser.add_argument('--iterations', type=int)
    parser.add_argument('--algorithm', choices=['ppo', 'sac', 'bc'], default='ppo')
    args = parser.parse_args(argv)
    project = args.project.resolve()
    missing = [name for name in SOURCES if not (project/name).is_file()]
    if missing:
        sys.exit(f'{", ".join(missing)} がありません。io.yaml を編集して duck project generate {project.name} を実行してください')
    sources = training_sources(project, args.iterations is not None)
    if args.algorithm == 'bc':
        args.demonstrations = project/'demonstrations.npz'
        if not args.demonstrations.is_file():
            sys.exit(f'BC requires {args.demonstrations}')
        sources['demonstrations.npz'] = args.demonstrations
    hashes = {name: _digest(path) for name, path in sources.items()}
    try:
        selected, model = duck_app_io.require_model(project/'io.yaml')
        duck_app_io.check_training(selected, model)
        if args.iterations is not None:
            if args.engine not in ('isaac', 'mujoco') or args.iterations < 1:
                raise ValueError('Goal training requires Isaac Lab or MuJoCo and at least one iteration')
            goal = duck_app_io.require_model(SDK/'policy/duck_app/examples/goal/io.yaml')[1]
            for group in ('inputs', 'outputs'):
                if app_io.describe(model)[group] != app_io.describe(goal)[group]:
                    raise ValueError('目標追従には goal と同じモデル入出力を指定してください')
    except ValueError as error:
        sys.exit(str(error))
    try:
        settings = json.loads((project/'training.json').read_text()) if (project/'training.json').is_file() else {}
        args.randomize = randomization(settings.get('randomize') if isinstance(settings, dict) else None,
                                       len(model['inputs']))
    except (ValueError, json.JSONDecodeError) as error:
        sys.exit(f'training.json: {error}')
    sys.path.insert(0, str(project))
    try:
        import torch
        import onnx  # noqa: F401  used by torch.onnx.export
    except ImportError as error:
        sys.exit(f'学習には PyTorch と onnx が必要です（{error}）。duck stock setup で学習用の環境を作ってください')
    requested = args.device
    args.device, reason = choose_device(requested, args.engine, args.parallel, torch.cuda.is_available())
    args.requested_device = requested
    print(reason if requested == 'gpu' and args.device == 'cpu' else f'計算に使う装置: {args.device}（{reason}）', flush=True)
    user_model = _module(project/'model.py', 'model')
    sys.modules['model'] = user_model
    if args.iterations is not None:
        args.task = _module(sources['task.py'], 'task')
        sys.modules['task'] = args.task
        args.reward = _module(sources['reward.py'], 'reward')
        sys.modules['reward'] = args.reward
    user_train = _module(project/'train.py', 'train')
    if not (isinstance(getattr(user_model, 'Model', None), type) and issubclass(user_model.Model, torch.nn.Module)):
        sys.exit(f'model.py に class Model(torch.nn.Module) がありません。duck project generate {project.name} を実行してください')
    problem = app_io.check_model(user_model.Model, model, 'duck', project.name)
    if problem:
        sys.exit(problem)
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    if args.engine == 'isaac' and os.geteuid() == 0:
        # Kit runs as root; the launcher must still be able to clean a failed run.
        owner = out.parent.stat()
        os.chown(out, owner.st_uid, owner.st_gid)
    try:
        with (out/'metrics.jsonl').open('x') as metrics:
            run = Run(args, model, metrics)
            started = time.monotonic()
            try:
                net = user_train.train(run)
                trained = time.monotonic() - started
                train_steps = run.steps
                speed = run.throughput()  # of train() only, before evaluate()
                if not isinstance(net, torch.nn.Module):
                    raise ValueError('train(run) は学習したモデル（model.py の Model）を返してください')
                evaluation = user_train.evaluate(net, run) if hasattr(user_train, 'evaluate') else None
            finally:
                run.close()
        wall = time.monotonic() - started
        exported = export_onnx(net, model, out)
        for name, path in sources.items():
            shutil.copyfile(path, out/name)
            if _digest(out/name) != hashes[name]:
                raise ValueError(f'{name} が学習中に変更されました')
        import physics
        import surrogate
        engines = {'mujoco': physics, 'surrogate': surrogate}
        if args.engine == 'isaac':
            import isaac_bodies
            engines['isaac'] = isaac_bodies
        # Where each engine computed (with device auto the surrogate may be on the CPU next to MuJoCo on the GPU)
        where = engines[args.engine].describe(run.envs_device(args.engine, args.parallel))
        for engine, stat in speed.items():
            stat['simulation'] = ', '.join(engines[engine].describe('cuda:0' if device == 'gpu' else 'cpu')['physics']
                                           for device in stat['devices'])
        manifest = dict(version=VERSION, robot=ROBOT, engine=args.engine, seed=args.seed, parallel=args.parallel,
                        device=args.device, requested_device=requested, device_reason=reason, gpu=gpu_name(),
                        simulation=where, learner=f'torch ({run.torch_device})', randomize=args.randomize,
                        train_seconds=round(trained, 1), wall_seconds=round(wall, 1), train_env_steps=train_steps,
                        throughput=speed, **exported,
                        io=app_io.describe(model), evaluation=evaluation, numpy=np.__version__,
                        python=platform.python_version(),
                        sources=hashes,
                        files={name: _digest(out/name) for name in ('model.onnx', 'reference.npz', 'model.pt', *sources)})
        if args.iterations is not None:
            manifest.update(algorithm=args.algorithm, iterations=args.iterations)
            if getattr(run, 'custom_learner', False):
                manifest['learner_type'] = 'custom'
        (out/'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
        if args.engine == 'isaac' and os.geteuid() == 0:
            for path in out.iterdir():
                os.chown(path, owner.st_uid, owner.st_gid, follow_symlinks=False)
        print(json.dumps(manifest, indent=2, ensure_ascii=False), flush=True)
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise


if __name__ == '__main__':
    try:
        main()
    except (ValueError, NotImplementedError) as error:
        sys.exit(str(error))
