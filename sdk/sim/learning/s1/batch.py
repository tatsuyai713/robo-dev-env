"""Several simulated S1 advanced together, for training.

All three classes have the same interface, with one row per chassis:
  place(x, y, yaw)   start poses
  drive(v)           body velocity commands, shape (count, 3): vx, vy, wz
  wheels(rates)      wheel rates, shape (count, 4): FL, FR, RL, RR in rad/s
  stop()
  step(dt)           advance all by dt seconds and return the state
  close()
The state is a dict of arrays of length count: x, y, yaw (odom frame), vx, vy, wz, ax, ay
(body frame) and contact (True in the step in which the chassis reached a wall).

  PlanarBodies  the planar simulator for all chassis at once, in numpy
  Bodies        single simulators of this process, stepped one after another (inside a MuJoCo worker)
  Workers       the same in several processes, one group of chassis per CPU core (MuJoCo)
  IsaacBodies   chassis of one PhysX scene, all advanced by the same physics step (Isaac)
"""
import os
import pickle
import subprocess
import sys

import numpy as np

KEYS = ('x', 'y', 'yaw', 'vx', 'vy', 'wz', 'ax', 'ay', 'contact')


def _state(rows):
    state = {key: np.array([row[i] for row in rows], dtype=np.float64) for i, key in enumerate(KEYS[:-1])}
    state['contact'] = np.array([row[-1] for row in rows], dtype=bool)
    return state


def _factory(engine):
    """Function that returns a fresh single simulator of this engine."""
    if engine == 'planar':
        from s1_ros2.simulation import Simulation
        return Simulation, None
    if engine == 'mujoco':
        from engines import Mujoco
        backend = Mujoco()
        return backend.reset, backend.sim.close
    raise ValueError(engine)


class Bodies:
    def __init__(self, engine, count):
        self.count = count
        made = [_factory(engine) for _ in range(count)]
        self.make = [m for m, _ in made]
        self.closers = [c for _, c in made if c]
        self.sims = [None]*count

    def place(self, x, y, yaw):
        for i, make in enumerate(self.make):
            self.sims[i] = sim = make()
            sim.x, sim.y, sim.yaw = float(x[i]), float(y[i]), float(yaw[i])
            if hasattr(sim, 'data'):  # MuJoCo keeps the pose in its own state
                sim.data.qpos[:3] = sim.x, sim.y, sim.yaw
        return _state([(sim.x, sim.y, sim.yaw, 0., 0., 0., 0., 0., False) for sim in self.sims])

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
    """s1_ros2.simulation.Simulation (ideal mecanum kinematics, inelastic wall stop) for many chassis, in numpy."""

    def __init__(self, count):
        from s1_ros2 import simulation
        self.count, self.limit = count, simulation.Simulation.limit
        self.r, self.k = simulation._WHEEL_RADIUS, simulation._K
        self.x = self.y = self.yaw = None

    def place(self, x, y, yaw):
        n = self.count
        self.x, self.y, self.yaw = (np.array(v, dtype=np.float64) for v in (x, y, yaw))
        self.v = np.zeros((n, 3))            # commanded body velocity
        self.world = np.zeros((n, 2))        # world velocity of the last step
        self.walls = np.zeros((n, 4), bool)  # east, west, north, south: touching at the end of the last step
        zero = np.zeros(n)
        return dict(x=self.x.copy(), y=self.y.copy(), yaw=self.yaw.copy(), vx=zero, vy=zero.copy(), wz=zero.copy(),
                    ax=zero.copy(), ay=zero.copy(), contact=np.zeros(n, bool))

    def wheels(self, rates):
        rates = np.asarray(rates, dtype=np.float64)
        if rates.shape != (self.count, 4) or not np.isfinite(rates).all() or np.abs(rates).max() > 4.0 + 1e-9:
            raise ValueError('expected four wheel rates in [-4, 4] rad/s')
        fl, fr, rl, rr = rates.T
        self.v = np.stack([self.r*(fl+fr+rl+rr)/4, self.r*(-fl+fr+rl-rr)/4, self.r*(-fl+fr-rl+rr)/(4*self.k)], axis=1)

    def drive(self, v):
        x, y, w = np.asarray(v, dtype=np.float64).T
        turn = self.k*w
        self.wheels(np.stack([x-y-turn, x+y+turn, x+y-turn, x-y+turn], axis=1)/self.r)

    def stop(self):
        self.v = np.zeros((self.count, 3))

    def step(self, dt):
        limit = self.limit
        vx, vy, wz = self.v.T
        moving = np.ones(self.count, bool)        # False once a chassis has stopped at a wall in this step
        touched = np.zeros((self.count, 4), bool)
        # Constant twist, integrated exactly in slices of at most 0.02 rad so that a curved path cannot cross a
        # wall and come back within one slice.
        slices = max(1, int(np.ceil(dt*np.abs(wz).max()/.02)))
        h = dt/slices
        theta = wz*h
        half = theta/2
        scale = h*np.where(theta != 0, np.sin(half)/np.where(theta != 0, half, 1.), 1.)
        for _ in range(slices):
            c, s = np.cos(self.yaw + half), np.sin(self.yaw + half)
            dx, dy = (c*vx - s*vy)*scale, (s*vx + c*vy)*scale
            fraction = np.ones(self.count)
            hits = []
            for p, delta in ((self.x, dx), (self.y, dy)):
                with np.errstate(divide='ignore', invalid='ignore'):
                    high = np.where((delta > 1e-14) & (p + delta >= limit - 1e-12), np.minimum(1., (limit-p)/delta), np.inf)
                    low = np.where((delta < -1e-14) & (p + delta <= -limit + 1e-12), np.minimum(1., (-limit-p)/delta), np.inf)
                hits += [high, low]
            hits = np.stack(hits, axis=1)  # east, west, north, south
            crossing = np.isfinite(hits).any(axis=1) & moving
            fraction = np.where(crossing, np.clip(hits.min(axis=1), 0., 1.), 1.)*moving
            self.x = np.clip(self.x + dx*fraction, -limit, limit)
            self.y = np.clip(self.y + dy*fraction, -limit, limit)
            self.yaw = np.remainder(self.yaw + theta*fraction + np.pi, 2*np.pi) - np.pi
            touched |= (hits <= fraction[:, None] + 1e-8) & crossing[:, None]
            moving &= ~crossing
            if not moving.any():
                break
        stopped = touched.any(axis=1)
        contact = (touched & ~self.walls).any(axis=1)
        self.walls = np.stack([limit-self.x, limit+self.x, limit-self.y, limit+self.y], axis=1) <= 1e-9
        self.v[stopped] = 0.  # as in Simulation: a wall clears the command
        vx, vy, wz = self.v.T
        c, s = np.cos(self.yaw), np.sin(self.yaw)
        world = np.stack([c*vx - s*vy, s*vx + c*vy], axis=1)
        ax, ay = ((world - self.world)/dt).T
        self.world = world
        return dict(x=self.x.copy(), y=self.y.copy(), yaw=self.yaw.copy(), vx=vx.copy(), vy=vy.copy(), wz=wz.copy(),
                    ax=c*ax + s*ay, ay=-s*ax + c*ay, contact=contact)

    def close(self):
        pass


def _serve(engine, count):
    """One worker process: its own group of simulators, driven with pickled calls on stdin and stdout."""
    source, sink = sys.stdin.buffer, os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)  # anything a library prints goes to stderr, not into the replies

    def reply(*message):
        pickle.dump(message, sink)
        sink.flush()
    try:
        bodies = Bodies(engine, count)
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
    def __init__(self, engine, count, processes=None):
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
        self.children = [subprocess.Popen([sys.executable, '-B', __file__, engine, str(size)], env=environment,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) for size in sizes]
        self._collect()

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

    def place(self, x, y, yaw):
        return self._merge(self._call('place', x, y, yaw))

    def drive(self, v):
        self._call('drive', v)

    def wheels(self, rates):
        self._call('wheels', rates)

    def stop(self):
        self._call('stop')

    def step(self, dt):
        return self._merge(self._call('step', extra=(dt,)))

    def close(self):
        for child in self.children:
            try:
                pickle.dump(('close', ()), child.stdin)
                child.stdin.close()
            except OSError:
                pass
        for child in self.children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()


class IsaacBodies:
    """The first count chassis of engines.Isaac. Same servo and limits as engines.IsaacBody."""

    def __init__(self, isaac, count):
        from s1_ros2.simulation import Simulation
        if count > isaac.count:
            raise ValueError(f'Isaac の車体は {isaac.count} 台です。{count} 台は使えません')
        self.isaac, self.count, self.limit = isaac, count, Simulation.limit
        self.target = None
        self.inside = np.ones(count, dtype=bool)

    def place(self, x, y, yaw):
        import torch
        isaac, n = self.isaac, self.count
        state = torch.zeros_like(isaac.robot.data.default_root_state)
        state[:, :2] = isaac.origins
        state[:, 2] = .08
        state[:, 3] = 1.
        pose = torch.as_tensor(np.stack([x, y, yaw], axis=1), dtype=state.dtype, device=state.device)
        state[:n, :2] += pose[:, :2]
        state[:n, 3] = torch.cos(pose[:, 2]/2)
        state[:n, 6] = torch.sin(pose[:, 2]/2)
        isaac.robot.write_root_state_to_sim(state)
        isaac.robot.reset()
        self.target = torch.zeros((n, 3), dtype=state.dtype, device=state.device)
        self.inside = np.ones(n, dtype=bool)
        zero = np.zeros(n)
        return dict(x=np.array(x, dtype=float), y=np.array(y, dtype=float), yaw=np.array(yaw, dtype=float),
                    vx=zero, vy=zero.copy(), wz=zero.copy(), ax=zero.copy(), ay=zero.copy(),
                    contact=np.zeros(n, dtype=bool))

    def drive(self, v):
        import torch
        self.target = torch.as_tensor(np.asarray(v, dtype=np.float32), dtype=self.target.dtype,
                                      device=self.target.device)

    def wheels(self, rates):
        from s1_ros2 import simulation
        rates = np.asarray(rates, dtype=float)
        if rates.shape != (self.count, 4) or not np.isfinite(rates).all() or np.abs(rates).max() > 4.0 + 1e-9:
            raise ValueError('expected four wheel rates in [-4, 4] rad/s')
        fl, fr, rl, rr = rates.T
        r, k = simulation._WHEEL_RADIUS, simulation._K  # same mecanum geometry as the planar simulator
        self.drive(np.stack([r*(fl+fr+rl+rr)/4, r*(-fl+fr+rl-rr)/4, r*(-fl+fr-rl+rr)/(4*k)], axis=1))

    def stop(self):
        self.target = self.target*0

    def step(self, dt):
        import torch
        isaac, data, n = self.isaac, self.isaac.robot.data, self.count
        forces = torch.zeros((isaac.count, 1, 3), device=isaac.origins.device)
        torque = torch.zeros_like(forces)
        target = self.target
        before = data.root_lin_vel_b[:n, :2].clone()
        for _ in range(max(1, round(dt/isaac.dt))):
            # Wheel traction towards the commanded velocity: 100 ms response, at most 4 N per wheel.
            slip = (target[:, :2]-data.root_lin_vel_b[:n, :2]) @ isaac.rollers.T
            traction = (isaac.mass / .4 * slip).clamp(-4., 4.)
            forces[:n, 0, :2] = traction @ isaac.rollers
            # Yaw: the same response, limited to what four wheels at 4 N can turn.
            error = target[:, 2]-data.root_ang_vel_b[:n, 2]
            torque[:n, 0, 2] = (isaac.inertia/.1*error).clamp(-isaac.turn, isaac.turn)
            isaac.robot.set_external_force_and_torque(forces, torque)
            isaac.robot.write_data_to_sim()
            isaac.sim.step(render=False)
            isaac.robot.update(isaac.dt)
        position = (data.root_pos_w[:n, :2]-isaac.origins[:n]).cpu().numpy().astype(float)
        w, qx, qy, qz = data.root_quat_w[:n].cpu().numpy().astype(float).T
        yaw = np.arctan2(2*(w*qz + qx*qy), 1 - 2*(qy*qy + qz*qz))
        velocity = data.root_lin_vel_b[:n, :2]
        acceleration = ((velocity-before)/dt).cpu().numpy().astype(float)
        velocity = velocity.cpu().numpy().astype(float)
        wz = data.root_ang_vel_b[:n, 2].cpu().numpy().astype(float)
        if not (np.isfinite(position).all() and np.isfinite(yaw).all()):
            raise ValueError('Non-finite pose in physics')
        inside = np.abs(position).max(axis=1) < self.limit
        contact = self.inside & ~inside  # reported once, when the chassis reaches the wall
        self.inside = inside
        return dict(x=position[:, 0], y=position[:, 1], yaw=yaw, vx=velocity[:, 0], vy=velocity[:, 1], wz=wz,
                    ax=acceleration[:, 0], ay=acceleration[:, 1], contact=contact)

    def close(self):
        pass


if __name__ == '__main__':
    _serve(sys.argv[1], int(sys.argv[2]))
