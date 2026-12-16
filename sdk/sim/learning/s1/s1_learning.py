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
import warnings
from types import SimpleNamespace as NS

import numpy as np

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
sys.path.insert(0, str(SDK/'policy'))
sys.path.insert(0, str(SDK/'robot/s1/ros2/s1_ros2'))
import app_io
import onnx_c

VERSION = 3
SOURCES = ('io.yaml', 'model.py', 'train.py')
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


def _read_all(message, field, count):
    """_read for count chassis at once: the leaves of message are arrays of length count (or numbers)."""
    value = message
    for i, key in enumerate(field.path):
        if field.yaw and i == len(field.path)-1:
            value = np.arctan2(2*(value.w*value.z + value.x*value.y), 1 - 2*(value.y*value.y + value.z*value.z))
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
    return np.broadcast_to(np.asarray(value, dtype=np.float64), (count,))


class Envs:
    """Several simulated S1 advanced together, seen through the model interface of io.yaml.

    Every value has one row per chassis: observe() is (count, inputs), act() takes (count, outputs),
    and x, y, yaw, contact are arrays of length count. Use those for rewards.
    """
    def __init__(self, bodies, model, engine):
        self.bodies, self.model, self.engine, self.count = bodies, model, engine, bodies.count
        self.signals = list(dict.fromkeys(f.signal for f in model['inputs']))
        self.drive = _drive(model)
        self.state = None
        self.manual = {}
        self._gimbal_reset()

    def _gimbal_reset(self):
        zero = np.zeros(self.count)
        self.gimbal_yaw, self.gimbal_pitch = zero, zero.copy()   # rad against the chassis: left and down positive
        self._gimbal_speed = np.zeros((self.count, 2))           # measured, rad/s
        self._gimbal_rate = np.zeros((self.count, 2))            # commanded, rad/s
        self._gimbal_left = 0.                                   # s the command still lasts
        self.led = np.tile(LED_START, (self.count, 1))           # r, g, b in 0 to 1

    def _rows(self, value, name):
        value = np.asarray(value, dtype=np.float64)
        if value.ndim > 1 or (value.ndim == 1 and len(value) != self.count) or not np.isfinite(value).all():
            raise ValueError(f'{name} は数値 1 個か、車体の数（{self.count}）と同じ長さの配列にしてください')
        return np.broadcast_to(value, (self.count,)).copy()

    def reset(self, x=0., y=0., yaw=0.):
        """Start a new episode on every chassis. Each argument is one number or an array of length count."""
        self.state = self.bodies.place(self._rows(x, 'x'), self._rows(y, 'y'), self._rows(yaw, 'yaw'))
        self.manual = {}
        self._gimbal_reset()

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
        s = self.state
        orientation = NS(x=0., y=0., z=np.sin(s['yaw']/2), w=np.cos(s['yaw']/2))
        if name == 'pose':
            return NS(pose=NS(pose=NS(position=_vector(s['x'], s['y']), orientation=orientation)),
                      twist=NS(twist=NS(linear=_vector(s['vx'], s['vy']), angular=_vector(z=s['wz']))))
        if name == 'imu':
            return NS(orientation=orientation, angular_velocity=_vector(z=s['wz']),
                      linear_acceleration=_vector(s['ax'], s['ay'], 9.81))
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
        """Model inputs, shape (count, inputs), in the order of model.inputs."""
        self._started()
        messages = {name: self._message(name) for name in self.signals}
        return np.stack([_read_all(messages[f.signal], f, self.count) for f in self.model['inputs']],
                        axis=1).astype(np.float32)

    def act(self, y):
        """Apply the model outputs, shape (count, outputs), in the order of model.outputs."""
        self._started()
        y = np.asarray(y, dtype=np.float64)
        if y.shape != (self.count, len(self.model['outputs'])) or not np.isfinite(y).all():
            raise ValueError(f'envs.act(y) には、形 ({self.count}, {len(self.model["outputs"])}) の有限の値を渡してください: '
                             f'形 {y.shape}')
        outputs = list(enumerate(self.model['outputs']))
        if self.drive == 'wheel_rates':
            rates = np.zeros((self.count, 4))
            for i, field in outputs:
                if field.signal == self.drive:
                    rates[:, field.index] = y[:, i]
            self.bodies.wheels(rates)
        elif self.drive:
            command = np.zeros((self.count, 3))
            for i, field in outputs:
                if field.signal == self.drive:
                    command[:, 'vx vy wz'.split().index(TWIST['.'.join(field.path)])] = y[:, i]
            self.bodies.drive(command)
        if any(field.signal == 'gimbal' for _, field in outputs):
            rate = np.zeros((self.count, 2))
            for i, field in outputs:
                if field.signal == 'gimbal':
                    rate[:, GIMBAL.index(field.path[0])] = y[:, i]
            # As on the robot: a faster command keeps its direction and is scaled down to the limit.
            self._gimbal_rate = rate/np.maximum(1., np.abs(rate).max(axis=1, keepdims=True)/GIMBAL_RATE)
            self._gimbal_left = GIMBAL_TIMEOUT
        if any(field.signal == 'led_color' for _, field in outputs):
            color = np.concatenate([self.led, np.ones((self.count, 1))], axis=1)
            for i, field in outputs:
                if field.signal == 'led_color':
                    color[:, COLOR.index(field.path[0])] = y[:, i]
            # As on the robot: a colour outside 0 to 1 is ignored and the LEDs keep what they show.
            valid = ((color >= 0.) & (color <= 1.)).all(axis=1)
            self.led = np.where(valid[:, None], color[:, :3], self.led)

    def stop(self):
        self._started()
        self.bodies.stop()
        self._gimbal_rate = np.zeros((self.count, 2))

    def step(self, dt):
        """Advance every chassis by dt seconds."""
        self._started()
        self.state = self.bodies.step(dt)
        active = min(dt, self._gimbal_left)  # the gimbal stops when its command is older than GIMBAL_TIMEOUT
        self._gimbal_left -= active
        yaw = np.clip(self.gimbal_yaw + self._gimbal_rate[:, 0]*active, -GIMBAL_YAW, GIMBAL_YAW)
        pitch = np.clip(self.gimbal_pitch + self._gimbal_rate[:, 1]*active, *GIMBAL_PITCH)
        self._gimbal_speed = np.stack([yaw - self.gimbal_yaw, pitch - self.gimbal_pitch], axis=1)/dt
        self.gimbal_yaw, self.gimbal_pitch = yaw, pitch

    x = property(lambda self: self.state['x'], doc='positions m, odom frame')
    y = property(lambda self: self.state['y'])
    yaw = property(lambda self: self.state['yaw'], doc='headings rad, counterclockwise')
    contact = property(lambda self: self.state['contact'], doc='True where the chassis reached a wall in this step')


class Run:
    """Settings of one `s1 train` and access to the simulators."""
    def __init__(self, args, model, metrics):
        self.engine, self.seed = args.engine, args.seed
        self.physics_generations = args.physics_generations
        self.parallel = args.parallel
        self.device = getattr(args, 'device', 'cpu')  # 'cpu' or 'gpu': where Isaac's PhysX and the user's model run
        self.isaac_device = 'cuda:0' if self.device == 'gpu' else 'cpu'
        self._model, self._metrics, self._backends, self._batches = model, metrics, {}, {}

    @property
    def torch_device(self):
        """torch.device for the user's model: the GPU when device is 'gpu', else the CPU."""
        import torch
        return torch.device('cuda:0' if self.device == 'gpu' else 'cpu')

    def envs(self, engine=None, count=None):
        """count chassis advanced together on the selected engine (default: training.json's parallel).

        envs('planar') is the fast kinematic simulator. MuJoCo runs in one process per CPU core,
        Isaac advances all chassis in one physics step.
        """
        import batch
        engine = engine or self.engine
        count = self.parallel if count is None else count
        if type(count) is not int or count < 1:
            raise ValueError('並列数は 1 以上の整数にしてください')
        if engine == 'isaac':
            self._backend('isaac')  # starts the scene, with `parallel` chassis
            return Envs(batch.IsaacBodies(self._backends['isaac'][2], count), self._model, engine)
        if (engine, count) not in self._batches:
            self._batches[engine, count] = (batch.PlanarBodies(count) if engine == 'planar'
                                            else batch.Workers(engine, count))
        return Envs(self._batches[engine, count], self._model, engine)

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
                context = make_engine(engine, self.parallel, self.isaac_device) if engine == 'isaac' else make_engine(engine)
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
    return sha256(Path(path).read_bytes()).hexdigest()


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
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (*saved, null):
            os.close(fd)


def export_onnx(net, model, out):
    """Write the trained torch model as model.onnx, with reference inputs and outputs for later checks."""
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


def load(directory):
    """Manifest of a finished training, after checking that its files are the trained ones."""
    manifest = json.loads((directory/'manifest.json').read_text())
    if manifest.get('version') != VERSION:
        raise ValueError(f'{directory}: 学習結果の形式が違います。もう一度学習してください')
    for name, digest in manifest['files'].items():
        if not (directory/name).is_file() or _digest(directory/name) != digest:
            raise ValueError(f'{directory/name}: 学習時から変更されています')
    return manifest


def convert(run):
    """model.c and model.hpp of a training result, checked against the outputs PyTorch gave at training."""
    manifest = load(run)
    source = onnx_c.convert(run/'model.onnx')
    hpp = onnx_c.header(manifest['io']['inputs'], manifest['io']['outputs'])
    with np.load(run/'reference.npz', allow_pickle=False) as reference:
        xs, expected = reference['x'], reference['y']
    actual = onnx_c.run(source, hpp, xs, expected.shape[1])
    error = np.abs(actual - expected).max(axis=1)
    worst = int(error.argmax())
    if not np.isfinite(actual).all() or error[worst] > TOLERANCE:
        raise ValueError('生成した C のコードの出力が、学習時の PyTorch の出力と一致しません。\n'
                         'model.py の forward() で、テンソルの値によって if や for の回数を変えていないか確認してください'
                         '（ONNX には 1 回実行したときの計算だけが記録されます。分岐は torch.where で書きます）。\n'
                         f'  入力 x   {xs[worst].tolist()}\n  PyTorch  {expected[worst].tolist()}\n'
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
        (dest/'CMakeLists.txt.bak').write_text(cmake.read_text())
        cmake.unlink()
        print('CMakeLists.txt を、model.c をビルドする形に作り直しました。元の内容は CMakeLists.txt.bak にあります。')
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
    if record.get('version') != VERSION or any(
            not (folder/name).is_file() or _digest(folder/name) != digest for name, digest in record['files'].items()):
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
    parser.add_argument('--physics-generations', type=int, default=3)
    parser.add_argument('--parallel', type=int, default=16, help='chassis advanced together by run.envs()')
    parser.add_argument('--device', choices=('cpu', 'gpu'), default='gpu',
                        help="where Isaac's physics and the model run; gpu falls back to cpu when CUDA is not usable")
    args = parser.parse_args(argv)
    project = args.project.resolve()
    missing = [name for name in SOURCES if not (project/name).is_file()]
    if missing:
        sys.exit(f'{", ".join(missing)} がありません。io.yaml を編集して s1 project generate {project.name} を実行してください')
    try:
        selected, model = app_io.require_model(project/'io.yaml')
        app_io.check_training(selected, model)
    except ValueError as error:
        sys.exit(str(error))
    sys.path.insert(0, str(project))
    try:
        import torch
        import onnx  # used by torch.onnx.export
    except ImportError as error:
        sys.exit(f'学習には PyTorch と onnx が必要です（{error}）。コンテナのイメージを作り直してください: dev-env/scripts/setup-s1-sim')
    if args.device == 'gpu' and not torch.cuda.is_available():
        print('device: gpu ですが、この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。', flush=True)
        args.device = 'cpu'
    import model as user_model
    import train as user_train
    if not (isinstance(getattr(user_model, 'Model', None), type) and issubclass(user_model.Model, torch.nn.Module)):
        sys.exit(f'model.py に class Model(torch.nn.Module) がありません。s1 project generate {project.name} を実行してください')
    out = args.output
    if args.engine != 'isaac' or not out.is_dir() or any(out.iterdir()):
        out.mkdir(parents=True, exist_ok=False)
    try:
        with (out/'metrics.jsonl').open('x') as metrics:
            run = Run(args, model, metrics)
            try:
                net = user_train.train(run)
                if not isinstance(net, torch.nn.Module):
                    raise ValueError('train(run) は学習したモデル（model.py の Model）を返してください')
                evaluation = user_train.evaluate(net, run) if hasattr(user_train, 'evaluate') else None
            finally:
                run.close()
        exported = export_onnx(net, model, out)
        for name in SOURCES:  # what was trained
            (out/name).write_bytes((project/name).read_bytes())
        manifest = dict(version=VERSION, engine=args.engine, seed=args.seed,
                        physics_generations=args.physics_generations, parallel=args.parallel, device=args.device, **exported,
                        io=app_io.describe(model), evaluation=evaluation, numpy=np.__version__,
                        files={name: _digest(out/name) for name in ('model.onnx', 'reference.npz', 'model.pt', 'io.yaml', 'model.py')})
        (out/'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+'\n')
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    except BaseException:
        # Keep the name free for the next attempt. Isaac's folder is a mount, so only empty it.
        if args.engine != 'isaac':
            shutil.rmtree(out, ignore_errors=True)
        else:
            for path in out.iterdir():
                path.unlink()
        raise


if __name__ == '__main__':
    try:
        main()
    except (ValueError, NotImplementedError) as error:
        sys.exit(f'{type(error).__name__}: {error}' if isinstance(error, NotImplementedError) else str(error))
