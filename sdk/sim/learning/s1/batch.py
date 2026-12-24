"""Several simulated S1 advanced together, for training.

All classes have the same interface, with one row per chassis:
  place(x, y, yaw)   start poses
  drive(v)           body velocity commands, shape (count, 3): vx, vy, wz
  wheels(rates)      wheel rates, shape (count, 4): FL, FR, RL, RR in rad/s
  stop()
  configure(params)  per-chassis dynamics for the next place(): None (nominal) or shape (count, 3) with the
                     multipliers friction (wheel slip stiffness), mass and drive force (wheel force limit)
  step(dt)           advance all by dt seconds and return the state
  close()
The state is a dict of arrays of length count: x, y, yaw (odom frame), vx, vy, wz, ax, ay
(body frame) and contact (True in the step in which the chassis reached a wall).
`ops` says which arrays a class takes and returns: NUMPY (numpy, float64) or a Torch (tensors on its device).

  PlanarBodies  the planar simulator for all chassis at once, in numpy, or with ops=Torch(device) in PyTorch
                (on the GPU, thousands of chassis in one batch)
  Bodies        single simulators of this process, stepped one after another (inside a MuJoCo worker)
  Workers       the same in several processes, one group of chassis per CPU core (MuJoCo)
  IsaacBodies   chassis of one PhysX scene, all advanced by the same physics step (Isaac), in PyTorch
  NumpyView, TensorView  the other kind of arrays in front of a class
"""
import contextlib
import math
import os
import re
import pickle
import subprocess
import sys

import numpy as np

KEYS = ('x', 'y', 'yaw', 'vx', 'vy', 'wz', 'ax', 'ay', 'contact')
NOMINAL = (1., 1., 1.)  # friction, mass, drive force multipliers
ROLLERS = ((1., -1.), (1., 1.), (1., 1.), (1., -1.))  # traction axis of each 45-degree roller, FL FR RL RR


class Numpy:
    """The array functions the engines and Envs use, on numpy. The same calls as Torch."""
    name, device = 'numpy', None
    float, float32, bool = np.float64, np.float32, bool
    inf, pi = np.inf, np.pi
    sin, cos, arctan2, sqrt, abs = np.sin, np.cos, np.arctan2, np.sqrt, np.abs
    minimum, maximum, remainder, isfinite = np.minimum, np.maximum, np.remainder, np.isfinite

    def array(self, value, dtype=np.float64):
        return np.asarray(value, dtype=dtype)

    def zeros(self, shape, dtype=np.float64):
        return np.zeros(shape, dtype)

    def ones(self, shape, dtype=np.float64):
        return np.ones(shape, dtype)

    def stack(self, rows, axis=0):
        return np.stack(rows, axis=axis)

    def cat(self, rows, axis=0):
        return np.concatenate(rows, axis=axis)

    def where(self, condition, a, b):
        return np.where(condition, a, b)

    def clip(self, value, low, high):
        return np.clip(value, low, high)

    def amax(self, value, axis=None, keepdims=False):
        return value.max(axis=axis, keepdims=keepdims)

    def amin(self, value, axis=None):
        return value.min(axis=axis)

    def any(self, value, axis=None):
        return value.any(axis=axis)

    def all(self, value, axis=None):
        return value.all(axis=axis)

    def item(self, value):
        return float(value)

    def copy(self, value):
        return value.copy()

    def numpy(self, value):
        return np.asarray(value)

    def tile(self, row, count):
        return np.tile(row, (count, 1))

    def errstate(self):
        return np.errstate(divide='ignore', invalid='ignore')

    def is_array(self, value):
        return isinstance(value, np.ndarray)


NUMPY = Numpy()


class Torch:
    """Numpy's interface on PyTorch tensors of one device (float64 unless a call says otherwise)."""
    name = 'torch'
    inf, pi = math.inf, math.pi

    def __init__(self, device='cpu'):
        import torch
        self.torch = torch
        self.device = torch.device(device)
        self.float, self.float32, self.bool = torch.float64, torch.float32, torch.bool
        self.sin, self.cos, self.arctan2, self.sqrt, self.abs = torch.sin, torch.cos, torch.atan2, torch.sqrt, torch.abs
        self.remainder, self.isfinite = torch.remainder, torch.isfinite

    def __eq__(self, other):
        return isinstance(other, Torch) and other.device == self.device

    def __hash__(self):
        return hash(('torch', str(self.device)))

    def _dtype(self, dtype):
        return {np.float64: self.float, float: self.float, np.float32: self.float32, bool: self.bool}.get(dtype, dtype)

    def array(self, value, dtype=np.float64):
        dtype = self._dtype(dtype)
        if isinstance(value, self.torch.Tensor):
            return value.to(device=self.device, dtype=dtype)
        if isinstance(value, np.ndarray) or not isinstance(value, (list, tuple)):
            value = np.asarray(value)
        elif any(isinstance(v, self.torch.Tensor) for v in value):
            return self.torch.stack([self.array(v, dtype) for v in value])
        return self.torch.as_tensor(np.asarray(value), dtype=dtype, device=self.device)

    def _scalar(self, value, like):
        return value if isinstance(value, self.torch.Tensor) else self.torch.as_tensor(value, dtype=like.dtype, device=self.device)

    def zeros(self, shape, dtype=np.float64):
        return self.torch.zeros(shape, dtype=self._dtype(dtype), device=self.device)

    def ones(self, shape, dtype=np.float64):
        return self.torch.ones(shape, dtype=self._dtype(dtype), device=self.device)

    def stack(self, rows, axis=0):
        return self.torch.stack(list(rows), dim=axis)

    def cat(self, rows, axis=0):
        return self.torch.cat(list(rows), dim=axis)

    def where(self, condition, a, b):
        like = a if isinstance(a, self.torch.Tensor) else b if isinstance(b, self.torch.Tensor) else None
        if like is None:
            like = self.torch.zeros((), dtype=self.float, device=self.device)
        return self.torch.where(condition, self._scalar(a, like), self._scalar(b, like))

    def minimum(self, a, b):
        like = a if isinstance(a, self.torch.Tensor) else b
        return self.torch.minimum(self._scalar(a, like), self._scalar(b, like))

    def maximum(self, a, b):
        like = a if isinstance(a, self.torch.Tensor) else b
        return self.torch.maximum(self._scalar(a, like), self._scalar(b, like))

    def clip(self, value, low, high):
        if isinstance(low, self.torch.Tensor) or isinstance(high, self.torch.Tensor):
            return self.maximum(self.minimum(value, high), low)
        return self.torch.clamp(value, low, high)

    def amax(self, value, axis=None, keepdims=False):
        return value.max() if axis is None else self.torch.amax(value, dim=axis, keepdim=keepdims)

    def amin(self, value, axis=None):
        return value.min() if axis is None else self.torch.amin(value, dim=axis)

    def any(self, value, axis=None):
        return value.any() if axis is None else value.any(dim=axis)

    def all(self, value, axis=None):
        return value.all() if axis is None else value.all(dim=axis)

    def item(self, value):
        return float(value)

    def copy(self, value):
        return value.clone()

    def numpy(self, value):
        return value.detach().cpu().numpy()

    def tile(self, row, count):
        return self.array(row).repeat(count, 1)

    def errstate(self):
        return contextlib.nullcontext()

    def is_array(self, value):
        return isinstance(value, self.torch.Tensor)


def wheel_error(rates, count):
    """The message for wheel rates that are missing, not finite or beyond the limit."""
    if hasattr(rates, 'detach'):
        rates = rates.detach().cpu().numpy()
    rates = np.asarray(rates, dtype=float)
    if rates.shape != (count, 4):
        return ValueError(f'車輪の指令は、形 ({count}, 4) で渡してください: 形 {rates.shape}')
    if not np.isfinite(rates).all():
        return ValueError('モデルの出力（車輪の指令）に NaN か無限大が入っています。model.py の計算と train.py を確認してください')
    return ValueError(limit_text(float(np.abs(rates).max())))


LIMIT = 'S1 の車輪は ±4 rad/s までです'


def limit_text(peak, output=None):
    """The wheel-limit message, naming the model's drive output when it is known (s1_learning: for_output)."""
    twist = ('|linear.x| + |linear.y| + 0.2×|angular.z| ≤ 0.2 にしてください'
             '（単独なら linear.x と linear.y は ±0.2 m/s、angular.z は ±1.0 rad/s）。')
    if output == 'wheel_rates':
        body, example = '出力 wheel_rates の各車輪を ±4 rad/s 以内にしてください。', 'torch.tanh(…) * 4'
    elif output:
        body, example = f'出力 {output} は ' + twist, 'torch.tanh(…) * 0.2'
    else:
        body, example = '出力 wheel_rates なら各車輪を ±4 rad/s 以内に、出力 velocity か cmd_vel なら ' + twist, 'torch.tanh(…) * 0.2'
    return f'{LIMIT}（指令の最大 {peak:.2f} rad/s）。{body}model.py で出力を範囲に収めてください（例: {example}）'


def for_output(error, output):
    """The same wheel-limit error, naming the drive output (velocity, cmd_vel or wheel_rates). The bodies raise it
    without knowing the output, also from worker processes (only the text crosses), so the text is rebuilt."""
    match = re.match(re.escape(LIMIT) + r'（指令の最大 ([0-9.]+) rad/s）', str(error))
    return ValueError(limit_text(float(match[1]), output)) if match and output else error


def _state(rows):
    state = {key: np.array([row[i] for row in rows], dtype=np.float64) for i, key in enumerate(KEYS[:-1])}
    state['contact'] = np.array([row[-1] for row in rows], dtype=bool)
    return state


def _factory(engine, world=None):
    """(function that returns a fresh single simulator of this engine, its close function, the camera backend)."""
    if engine == 'planar':
        from s1_ros2.simulation import Simulation
        return Simulation, None, None
    if engine == 'mujoco':
        from engines import Mujoco
        backend = Mujoco(world)
        return backend.reset, backend.sim.close, backend if world else None
    raise ValueError(engine)


CAMERA_ONLY = 'カメラ画像を作れるのは MuJoCo の球の世界だけです。train.py で run.envs(\'mujoco\', world=\'ball\') を使ってください'


def _check_params(params, count):
    """None for nominal dynamics, else a (count, 3) float64 array of positive multipliers."""
    if params is None:
        return None
    params = np.asarray(params, dtype=np.float64)
    if params.shape != (count, 3) or not np.isfinite(params).all() or (params <= 0).any():
        raise ValueError('摩擦・質量・駆動力の倍率は、車体ごとに正の値 3 個にしてください')
    return params


class Bodies:
    ops = NUMPY

    def __init__(self, engine, count, world=None):
        self.count = count
        made = [_factory(engine, world) for _ in range(count)]
        self.make = [m for m, _, _ in made]
        self.closers = [c for _, c, _ in made if c]
        self.cameras = [b for _, _, b in made if b]  # with a ball world: one per chassis
        self.sims = [None]*count
        self.params = None

    def configure(self, params):
        self.params = _check_params(params, self.count)

    def place(self, x, y, yaw):
        for i, make in enumerate(self.make):
            self.sims[i] = sim = make()
            sim.x, sim.y, sim.yaw = float(x[i]), float(y[i]), float(yaw[i])
            if hasattr(sim, 'data'):  # MuJoCo keeps the pose in its own state
                sim.data.qpos[:3] = sim.x, sim.y, sim.yaw
            row = NOMINAL if self.params is None else tuple(self.params[i])
            if hasattr(sim, 'randomize'):
                sim.randomize(*row)
            elif row != NOMINAL:
                raise ValueError('この単体シミュレーターは、摩擦・質量・駆動力のばらつきに対応していません')
        return _state([(sim.x, sim.y, sim.yaw, 0., 0., 0., 0., 0., False) for sim in self.sims])

    def ball(self, x, y):
        if not self.cameras:
            raise ValueError(CAMERA_ONLY)
        for backend, bx, by in zip(self.cameras, x, y):
            backend.ball(bx, by)

    def marker(self):
        """(count, 4): action, x, y, scale of the ball in every chassis' camera image (engines.Mujoco.marker)."""
        if not self.cameras:
            raise ValueError(CAMERA_ONLY)
        return np.array([backend.marker() for backend in self.cameras])

    def camera(self):
        """(count, 460800) uint8: the YUY2 frame of every chassis."""
        if not self.cameras:
            raise ValueError(CAMERA_ONLY)
        return np.stack([backend.camera().reshape(-1) for backend in self.cameras])

    def drive(self, v):
        for sim, (vx, vy, wz) in zip(self.sims, np.asarray(v, dtype=float).tolist()):
            sim.apply('drive', vx=vx, vy=vy, wz=wz)

    def wheels(self, rates):
        for sim, row in zip(self.sims, np.asarray(rates, dtype=float).tolist()):
            sim.apply('wheels', rad_s=row)

    def stop(self):
        for sim in self.sims:
            sim.apply('stop')

    def step(self, dt):
        rows = []
        for sim in self.sims:
            packet = sim.step(dt)
            rows.append((sim.x, sim.y, sim.yaw, packet['velocity_raw'][3], -packet['velocity_raw'][4],
                         -packet['imu']['gyro_raw'][2], 9.81*packet['imu']['accel_raw'][0],
                         -9.81*packet['imu']['accel_raw'][1], sim.contact is not None))
        return _state(rows)

    def close(self):
        for close in self.closers:
            close()


class PlanarBodies:
    """s1_ros2.simulation.Simulation (ideal mecanum kinematics, inelastic wall stop) for many chassis.

    In numpy by default, with ops=Torch(device) in PyTorch on that device. Both compute the same.
    configure() with multipliers replaces the ideal kinematics by the traction model of engines.Isaac:
    each wheel pushes towards the commanded velocity with a 100 ms response, at most 4 N, and the chassis
    has the mass and inertia of the Isaac chassis. The pose is integrated in steps of at most DYNAMICS_DT.
    """
    DYNAMICS_DT = .025  # 4 steps per 100 ms response: stable and within 1 mm of the exact response over 2 s

    def __init__(self, count, ops=None):
        from s1_ros2 import simulation
        self.ops = ops or NUMPY
        self.count, self.limit = count, simulation.Simulation.limit
        self.r, self.k = simulation._WHEEL_RADIUS, simulation._K
        self.x = self.y = self.yaw = None
        self.params = self.dynamics = None

    def configure(self, params):
        self.params = _check_params(params, self.count)

    def place(self, x, y, yaw):
        o, n = self.ops, self.count
        self.x, self.y, self.yaw = (o.copy(o.array(v)) for v in (x, y, yaw))
        self.v = o.zeros((n, 3))            # commanded body velocity
        self.world = o.zeros((n, 2))        # world velocity of the last step
        self.walls = o.zeros((n, 4), bool)  # east, west, north, south: touching at the end of the last step
        self.dynamics = None
        if self.params is not None:
            from engines import Isaac
            friction, mass, force = (o.array(p) for p in self.params.T)
            self.velocity = o.zeros((n, 3))  # actual body velocity, which follows the command
            self.dynamics = dict(gain=Isaac.mass/.4*friction[:, None], limit=4.*force[:, None], mass=Isaac.mass*mass[:, None],
                                 turn_gain=Isaac.inertia/.1*friction, turn=Isaac.turn*force, inertia=Isaac.inertia*mass,
                                 rollers=o.array(ROLLERS))
        zero = o.zeros(n)
        return dict(x=o.copy(self.x), y=o.copy(self.y), yaw=o.copy(self.yaw), vx=zero, vy=o.copy(zero), wz=o.copy(zero),
                    ax=o.copy(zero), ay=o.copy(zero), contact=o.zeros(n, bool))

    def wheels(self, rates):
        o = self.ops
        rates = o.array(rates)
        # One check (one wait for the GPU): NaN compares False, so it fails the bound as well.
        if tuple(rates.shape) != (self.count, 4) or not bool(o.all(o.abs(rates) <= 4.0 + 1e-9)):
            raise wheel_error(rates, self.count)
        fl, fr, rl, rr = rates.T
        self.v = o.stack([self.r*(fl+fr+rl+rr)/4, self.r*(-fl+fr+rl-rr)/4, self.r*(-fl+fr-rl+rr)/(4*self.k)], axis=1)

    def drive(self, v):
        o = self.ops
        x, y, w = o.array(v).T
        turn = self.k*w
        self.wheels(o.stack([x-y-turn, x+y+turn, x+y-turn, x-y+turn], axis=1)/self.r)

    def stop(self):
        self.v = self.ops.zeros((self.count, 3))

    def _move(self, vx, vy, wz, dt, touched):
        """Constant twist for dt: stop at the first wall. Marks the walls reached in touched."""
        o, limit = self.ops, self.limit
        moving = o.ones(self.count, bool)        # False once a chassis has stopped at a wall in this step
        # Constant twist, integrated exactly in slices of at most 0.02 rad so that a curved path cannot cross a
        # wall and come back within one slice.
        slices = max(1, int(math.ceil(dt*o.item(o.amax(o.abs(wz)))/.02)))
        h = dt/slices
        theta = wz*h
        half = theta/2
        scale = h*o.where(theta != 0, o.sin(half)/o.where(theta != 0, half, 1.), 1.)
        for _ in range(slices):
            c, s = o.cos(self.yaw + half), o.sin(self.yaw + half)
            dx, dy = (c*vx - s*vy)*scale, (s*vx + c*vy)*scale
            hits = []
            for p, delta in ((self.x, dx), (self.y, dy)):
                with o.errstate():
                    high = o.where((delta > 1e-14) & (p + delta >= limit - 1e-12), o.minimum(1., (limit-p)/delta), o.inf)
                    low = o.where((delta < -1e-14) & (p + delta <= -limit + 1e-12), o.minimum(1., (-limit-p)/delta), o.inf)
                hits += [high, low]
            hits = o.stack(hits, axis=1)  # east, west, north, south
            crossing = o.any(o.isfinite(hits), axis=1) & moving
            fraction = o.where(crossing, o.clip(o.amin(hits, axis=1), 0., 1.), 1.)*moving
            self.x = o.clip(self.x + dx*fraction, -limit, limit)
            self.y = o.clip(self.y + dy*fraction, -limit, limit)
            self.yaw = o.remainder(self.yaw + theta*fraction + o.pi, 2*o.pi) - o.pi
            touched |= (hits <= fraction[:, None] + 1e-8) & crossing[:, None]
            moving &= ~crossing
            if slices > 1 and not bool(o.any(moving)):
                break
        return touched

    def _traction(self, h):
        """One step of the wheel traction model: the actual velocity moves towards the command."""
        o, d, v = self.ops, self.dynamics, self.velocity
        slip = (self.v[:, :2] - v[:, :2]) @ d['rollers'].T
        traction = o.clip(d['gain']*slip, -d['limit'], d['limit'])
        linear = v[:, :2] + (traction @ d['rollers'])/d['mass']*h
        torque = o.clip(d['turn_gain']*(self.v[:, 2] - v[:, 2]), -d['turn'], d['turn'])
        self.velocity = o.cat([linear, (v[:, 2] + torque/d['inertia']*h)[:, None]], axis=1)

    def step(self, dt):
        o, limit = self.ops, self.limit
        touched = o.zeros((self.count, 4), bool)
        if self.dynamics is None:
            vx, vy, wz = self.v.T
            touched = self._move(vx, vy, wz, dt, touched)
            stopped = o.any(touched, axis=1)
        else:
            substeps = max(1, int(math.ceil(dt/self.DYNAMICS_DT - 1e-9)))
            for _ in range(substeps):
                self._traction(dt/substeps)
                vx, vy, wz = self.velocity.T
                touched = self._move(vx, vy, wz, dt/substeps, touched)
                stopped = o.any(touched, axis=1)[:, None]
                self.velocity = o.where(stopped, 0., self.velocity)  # inelastic stop
                self.v = o.where(stopped, 0., self.v)
            stopped = o.any(touched, axis=1)
        contact = o.any(touched & ~self.walls, axis=1)
        self.walls = o.stack([limit-self.x, limit+self.x, limit-self.y, limit+self.y], axis=1) <= 1e-9
        self.v = o.where(stopped[:, None], 0., self.v)  # as in Simulation: a wall clears the command
        vx, vy, wz = (self.v if self.dynamics is None else self.velocity).T
        c, s = o.cos(self.yaw), o.sin(self.yaw)
        world = o.stack([c*vx - s*vy, s*vx + c*vy], axis=1)
        ax, ay = ((world - self.world)/dt).T
        self.world = world
        return dict(x=o.copy(self.x), y=o.copy(self.y), yaw=o.copy(self.yaw), vx=o.copy(vx), vy=o.copy(vy),
                    wz=o.copy(wz), ax=c*ax + s*ay, ay=-s*ax + c*ay, contact=contact)

    def close(self):
        pass


def _serve(engine, count, world=None):
    """One worker process: its own group of simulators, driven with pickled calls on stdin and stdout."""
    source, sink = sys.stdin.buffer, os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)  # anything a library prints goes to stderr, not into the replies

    def reply(*message):
        pickle.dump(message, sink)
        sink.flush()
    try:
        bodies = Bodies(engine, count, world)
        reply('ok', None)
        while True:
            name, args = pickle.load(source)
            if name == 'close':
                bodies.close()
                return
            try:
                reply('ok', getattr(bodies, name)(*args))
            except Exception as error:  # reported to the caller, the worker stays usable
                reply('error', f'{type(error).__name__}: {error}')
    except (EOFError, KeyboardInterrupt):
        pass
    except Exception as error:
        reply('error', f'{type(error).__name__}: {error}')


class Workers:
    ops = NUMPY

    def __init__(self, engine, count, processes=None, world=None):
        self.count = count
        processes = max(1, min(count, processes or os.cpu_count() or 1))
        self.processes = processes
        sizes = [count//processes + (i < count % processes) for i in range(processes)]
        self.slices, start = [], 0
        for size in sizes:
            self.slices.append(slice(start, start + size))
            start += size
        # Separate Python processes: MuJoCo's step for the S1 spends most of its time in Python, so threads
        # would not run in parallel. The workers get the import path of this process.
        environment = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p), OMP_NUM_THREADS='1')
        self.children = []
        self.params = None
        try:
            for size in sizes:
                self.children.append(subprocess.Popen(
                    [sys.executable, '-B', __file__, engine, str(size), *([world] if world else [])], env=environment,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            self._collect()
        except BaseException:
            self.close()
            raise

    def _collect(self):
        results = []
        for child in self.children:
            try:
                results.append(pickle.load(child.stdout))
            except EOFError:
                raise RuntimeError('学習用 SIM のプロセスが終了しました') from None
        for status, value in results:
            if status == 'error':
                raise ValueError(value)
        return [value for _, value in results]

    def _call(self, name, *arrays, extra=()):
        for child, part in zip(self.children, self.slices):
            pickle.dump((name, tuple(np.asarray(a)[part] for a in arrays) + tuple(extra)), child.stdin)
            child.stdin.flush()
        return self._collect()

    def _merge(self, states):
        return {key: np.concatenate([state[key] for state in states]) for key in KEYS}

    def configure(self, params):
        self.params = params = _check_params(params, self.count)
        if params is None:
            self._call('configure', extra=(None,))
        else:
            self._call('configure', params)

    def place(self, x, y, yaw):
        return self._merge(self._call('place', x, y, yaw))

    def ball(self, x, y):
        self._call('ball', x, y)

    def marker(self):
        return np.concatenate(self._call('marker'))

    def camera(self):
        return np.concatenate(self._call('camera'))

    def drive(self, v):
        self._call('drive', v)

    def wheels(self, rates):
        self._call('wheels', rates)

    def stop(self):
        self._call('stop')

    def step(self, dt):
        return self._merge(self._call('step', extra=(dt,)))

    def close(self):
        children, self.children = self.children, []
        for child in children:
            try:
                with child.stdin:
                    pickle.dump(('close', ()), child.stdin)
            except OSError:
                pass
        for child in children:
            child.stdout.close()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


class IsaacBodies:
    """The first count chassis of engines.Isaac. Same servo and limits as engines.IsaacBody.

    Takes and returns tensors on the device of the PhysX scene (ops), so that nothing leaves the GPU.
    A chassis that reaches the wall square of the planar simulator (|x| or |y| = Simulation.limit) stops there:
    it is put back on the wall, its velocity and its command are cleared, as in the planar simulator.
    """

    def __init__(self, isaac, count):
        from s1_ros2.simulation import Simulation
        if count > isaac.count:
            raise ValueError(f'Isaac の車体は {isaac.count} 台です。{count} 台は使えません')
        self.isaac, self.count, self.limit = isaac, count, Simulation.limit
        self.ops = Torch(isaac.origins.device)
        self.target = None
        self.params = None

    def configure(self, params):
        self.params = _check_params(params, self.count)

    def place(self, x, y, yaw):
        o, isaac, n = self.ops, self.isaac, self.count
        torch = o.torch
        x, y, yaw = (o.array(v) for v in (x, y, yaw))
        state = torch.zeros_like(isaac.robot.data.default_root_state)
        state[:, :2] = isaac.origins
        state[:, 2] = .08
        state[:, 3] = 1.
        pose = torch.stack([x, y, yaw], dim=1).to(state.dtype)
        state[:n, :2] += pose[:, :2]
        state[:n, 3] = torch.cos(pose[:, 2]/2)
        state[:n, 6] = torch.sin(pose[:, 2]/2)
        isaac.robot.write_root_state_to_sim(state)
        isaac.robot.reset()
        dtype = state.dtype
        self.target = torch.zeros((n, 3), dtype=dtype, device=state.device)
        params = self.params if self.params is not None else np.tile(NOMINAL, (n, 1))
        self.friction, self.mass, self.force = (torch.as_tensor(p, dtype=dtype, device=state.device) for p in params.T)
        self.walls = o.zeros((n, 4), bool)
        zero = o.zeros(n)
        return dict(x=o.copy(x), y=o.copy(y), yaw=o.copy(yaw), vx=zero, vy=o.copy(zero), wz=o.copy(zero),
                    ax=o.copy(zero), ay=o.copy(zero), contact=o.zeros(n, bool))

    def drive(self, v):
        self.target = self.ops.array(v, self.ops.float32).to(self.target.dtype)

    def wheels(self, rates):
        from s1_ros2 import simulation
        o = self.ops
        rates = o.array(rates)
        # One check (one wait for the GPU): NaN compares False, so it fails the bound as well.
        if tuple(rates.shape) != (self.count, 4) or not bool(o.all(o.abs(rates) <= 4.0 + 1e-9)):
            raise wheel_error(rates, self.count)
        fl, fr, rl, rr = rates.T
        r, k = simulation._WHEEL_RADIUS, simulation._K  # same mecanum geometry as the planar simulator
        self.drive(o.stack([r*(fl+fr+rl+rr)/4, r*(-fl+fr+rl-rr)/4, r*(-fl+fr-rl+rr)/(4*k)], axis=1))

    def stop(self):
        self.target = self.target*0

    def step(self, dt):
        o = self.ops
        torch = o.torch
        isaac, data, n, limit = self.isaac, self.isaac.robot.data, self.count, self.limit
        steps = round(dt/isaac.dt)
        if steps < 1 or abs(steps*isaac.dt - dt) > 1e-9:
            raise ValueError(f'Isaac の envs.step(dt) の dt は、物理計算の刻み {isaac.dt} 秒の倍数にしてください（dt={dt}）')
        forces = torch.zeros((isaac.count, 1, 3), device=isaac.origins.device)
        torque = torch.zeros_like(forces)
        before = data.root_lin_vel_b[:n, :2].clone()
        touched = o.zeros((n, 4), bool)
        limit_force = 4.*self.force
        for _ in range(steps):
            target = self.target
            # Wheel traction towards the commanded velocity: 100 ms response, at most 4 N per wheel.
            # friction scales the slip stiffness, drive force the 4 N, mass the inertia (as 1/mass on the forces).
            slip = (target[:, :2]-data.root_lin_vel_b[:n, :2]) @ isaac.rollers.T
            traction = o.clip(isaac.mass / .4 * slip * self.friction[:, None], -limit_force[:, None], limit_force[:, None])
            forces[:n, 0, :2] = (traction @ isaac.rollers) / self.mass[:, None]
            # Yaw: the same response, limited to what four wheels at 4 N can turn.
            error = target[:, 2]-data.root_ang_vel_b[:n, 2]
            turn = isaac.turn*self.force
            torque[:n, 0, 2] = o.clip(isaac.inertia/.1*error*self.friction, -turn, turn) / self.mass
            isaac.robot.set_external_force_and_torque(forces, torque)
            isaac.robot.write_data_to_sim()
            isaac.sim.step(render=False)
            isaac.robot.update(isaac.dt)
        # The walls: a chassis past the limit is put back on it and stops (inelastic, as the planar simulator).
        # Checked once per call, not per physics step: each check waits for the GPU. Within one call a chassis can
        # pass the wall by at most dt times its speed before it is put back.
        position = data.root_pos_w[:n, :2]-isaac.origins[:n]
        beyond = torch.stack([position[:, 0] > limit, position[:, 0] < -limit,
                              position[:, 1] > limit, position[:, 1] < -limit], dim=1)
        hit = beyond.any(dim=1)
        if bool(hit.any()):
            ids = hit.nonzero()[:, 0]
            state = data.root_state_w[ids].clone()
            state[:, :2] = position[ids].clamp(-limit, limit) + isaac.origins[ids]
            state[:, 7:] = 0.
            isaac.robot.write_root_state_to_sim(state, env_ids=ids)
            isaac.robot.update(0.)
            self.target = torch.where(hit[:, None], torch.zeros_like(self.target), self.target)
            touched |= beyond
        position = (data.root_pos_w[:n, :2]-isaac.origins[:n]).to(torch.float64)
        w, qx, qy, qz = data.root_quat_w[:n].to(torch.float64).T
        yaw = torch.atan2(2*(w*qz + qx*qy), 1 - 2*(qy*qy + qz*qz))
        velocity = data.root_lin_vel_b[:n, :2]
        acceleration = ((velocity-before)/dt).to(torch.float64)
        velocity = velocity.to(torch.float64)
        wz = data.root_ang_vel_b[:n, 2].to(torch.float64)
        if not (bool(torch.isfinite(position).all()) and bool(torch.isfinite(yaw).all())):
            raise ValueError('Non-finite pose in physics')
        # Reported once, when the chassis reaches a wall it did not touch before (float32 poses: 1 mm tolerance).
        walls = torch.stack([limit-position[:, 0], limit+position[:, 0], limit-position[:, 1], limit+position[:, 1]],
                            dim=1) <= 1e-3
        contact = (touched & ~self.walls).any(dim=1)
        self.walls = walls
        return dict(x=position[:, 0], y=position[:, 1], yaw=yaw, vx=velocity[:, 0], vy=velocity[:, 1], wz=wz,
                    ax=acceleration[:, 0], ay=acceleration[:, 1], contact=contact)

    def close(self):
        pass


class NumpyView:
    """Numpy arrays in front of bodies that take and return tensors (IsaacBodies, PlanarBodies on Torch)."""
    ops = NUMPY

    def __init__(self, bodies):
        self.bodies, self.count = bodies, bodies.count

    params = property(lambda self: self.bodies.params)

    def configure(self, params):
        self.bodies.configure(params)

    def _state(self, state):
        o = self.bodies.ops
        return {key: o.numpy(value).astype(bool if key == 'contact' else np.float64) for key, value in state.items()}

    def place(self, x, y, yaw):
        o = self.bodies.ops
        return self._state(self.bodies.place(*(o.array(v) for v in (x, y, yaw))))

    def drive(self, v):
        self.bodies.drive(self.bodies.ops.array(v))

    def wheels(self, rates):
        rates = np.asarray(rates, dtype=np.float64)
        if rates.shape != (self.count, 4) or not np.isfinite(rates).all() or np.abs(rates).max() > 4.0 + 1e-9:
            raise wheel_error(rates, self.count)
        self.bodies.wheels(self.bodies.ops.array(rates))

    def stop(self):
        self.bodies.stop()

    def step(self, dt):
        return self._state(self.bodies.step(dt))

    def close(self):
        self.bodies.close()


class TensorView:
    """Tensors of ops in front of bodies that take and return numpy arrays (PlanarBodies, Workers, Bodies)."""

    def __init__(self, bodies, ops):
        self.bodies, self.count, self.ops = bodies, bodies.count, ops

    params = property(lambda self: self.bodies.params)

    def configure(self, params):
        self.bodies.configure(params)

    def _state(self, state):
        o = self.ops
        return {key: o.array(value, bool if key == 'contact' else np.float64) for key, value in state.items()}

    def place(self, x, y, yaw):
        return self._state(self.bodies.place(*(self.ops.numpy(self.ops.array(v)) for v in (x, y, yaw))))

    def ball(self, x, y):
        self.bodies.ball(*(self.ops.numpy(self.ops.array(v)) for v in (x, y)))

    def marker(self):
        return self.ops.array(self.bodies.marker())

    def camera(self):
        return self.ops.torch.from_numpy(self.bodies.camera()).to(self.ops.device)

    def drive(self, v):
        self.bodies.drive(self.ops.numpy(self.ops.array(v)))

    def wheels(self, rates):
        self.bodies.wheels(self.ops.numpy(self.ops.array(rates)))

    def stop(self):
        self.bodies.stop()

    def step(self, dt):
        return self._state(self.bodies.step(dt))

    def close(self):
        self.bodies.close()


if __name__ == '__main__':
    _serve(sys.argv[1], int(sys.argv[2]), *sys.argv[3:4])
