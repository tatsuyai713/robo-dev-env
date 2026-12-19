"""MuJoCo SIL. ROS coordinates internally, SDK wire conventions at the boundary."""
import math
import socket
import threading
import time
import json
import os
from pathlib import Path

os.environ.setdefault('MUJOCO_GL', 'egl')
import mujoco as mj
import numpy as np
from .simulation import Simulation, _IDLE, _K, _WHEEL_RADIUS, _rotate

# Each row projects body twist onto a 45-degree roller's traction axis.
_J = np.array([[1, -1, -_K], [1, 1, _K], [1, 1, -_K], [1, -1, _K]])
_WALLS = ('east', 'west', 'north', 'south')


class Physics(Simulation):
    def __init__(self, path=None, world='arena', ball=None):
        """world: a scene.WORLDS name. ball: a scene.Ball for world='ball' (default: from S1_SIM_BALL*)."""
        super().__init__()
        if path is None:
            from ament_index_python.packages import get_package_share_directory
            path = Path(get_package_share_directory('s1_ros2'))/'models/s1.xml'
        self.world, self.ball, self._ball_body = world, None, -1
        if world == 'arena':
            self.model = mj.MjModel.from_xml_path(str(path))
        else:
            from . import scene
            self.ball = ball or scene.Ball.from_env()
            self.model = mj.MjModel.from_xml_string(scene.model_xml(path, world, self.ball))
            self._ball_body = self.model.body('ball').mocapid[0]
        self.data = mj.MjData(self.model)
        self.ball_position = None  # (x, y, z) m in the odom frame, with a ball
        # Arena walls by geom id, so that the contact check in every substep is one array lookup.
        ids = {mj.mj_name2id(self.model, mj.mjtObj.mjOBJ_GEOM, name): name for name in _WALLS}
        self._wall_names = {index: name for index, name in ids.items() if index >= 0}
        self._wall_ids = np.array(sorted(self._wall_names), dtype=np.int32)
        # Wheel traction: slip stiffness N per m/s and force limit N per wheel. randomize() scales them.
        self.traction_gain, self.traction_limit = 80., 4.
        self._nominal = self.model.body_mass.copy(), self.model.body_inertia.copy()
        self.renderer = None
        self.lock = threading.Lock()  # data, while a camera thread copies it
        self.stepped = time.monotonic()
        self.physx = None
        if os.environ.get('ROBOT_ISAAC_SOCKET'):
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(5)
                sock.connect(os.environ['ROBOT_ISAAC_SOCKET'])
                self.physx = sock.makefile('rwb')
        self._move_ball()
        mj.mj_forward(self.model, self.data)

    def _move_ball(self):
        """The ball's place at the current simulation time. It has no contacts, so only images change."""
        if self.ball is not None:
            self.ball_position = self.ball.position(self.data.time)
            self.data.mocap_pos[self._ball_body] = self.ball_position

    def randomize(self, friction=1., mass=1., force=1.):
        """Multipliers for training: wheel slip stiffness, mass and inertia of every body, wheel force limit."""
        self.traction_gain, self.traction_limit = 80.*friction, 4.*force
        self.model.body_mass[:] = self._nominal[0]*mass
        self.model.body_inertia[:] = self._nominal[1]*mass

    def snapshot(self, data, moment):
        """Copy the pose into data, moved on from the last step to a monotonic time."""
        with self.lock:
            data.qpos[:], data.qvel[:] = self.data.qpos, self.data.qvel
            data.mocap_pos[:] = self.data.mocap_pos
            age = moment-self.stepped
        mj.mj_integratePos(self.model, data.qpos, data.qvel, min(max(age, 0.), .04))
        mj.mj_forward(self.model, data)

    def render(self, width=1280, height=720, fovy=None, data=None):
        """data: another MjData than the physics one. Use one thread for all calls and close_renderer."""
        if fovy is not None:
            self.model.camera('rgb').fovy[:] = fovy
        if self.renderer is not None and (self.renderer.width, self.renderer.height) != (width, height):
            self.renderer.close()
            self.renderer = None
        if self.renderer is None:
            buffer = self.model.vis.global_
            buffer.offwidth, buffer.offheight = max(width, buffer.offwidth), max(height, buffer.offheight)
            self.renderer = mj.Renderer(self.model, height=height, width=width)
        self.renderer.update_scene(self.data if data is None else data, camera='rgb')
        return self.renderer.render()

    def close(self):
        if self.physx:
            self.physx.close()
        self.close_renderer()

    def close_renderer(self):
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None

    def step(self, dt):
        with self.lock:
            packet = self._step(dt)
            self.stepped = time.monotonic()
        return packet

    def _step(self, dt):
        m, d = self.model, self.data
        n = round(dt/m.opt.timestep)
        if n < 1 or not math.isclose(n*m.opt.timestep, dt):
            raise ValueError('expected a positive multiple of the physics timestep')
        # Array views taken once: every d.qvel / d.contact access builds a new object in the bindings, and this
        # loop runs every 2 ms of simulated time (most of the training time of the MuJoCo engine went there).
        ctrl, qpos, qvel, qfrc = d.ctrl, d.qpos, d.qvel, d.qfrc_applied
        wall_ids, wall_names = self._wall_ids, self._wall_names
        ctrl[:4] = self._rates if self._charge else _IDLE
        walls = set()
        if self.physx:
            start = dict(dt=dt, position=qpos[:2].tolist(), velocity=qvel[:2].tolist())
            force = np.zeros(2)
        for _ in range(n):
            ctrl[4:] = -np.radians(self._gimbal_rate) if d.time < self._gimbal_until else 0.
            # Saturating longitudinal slip force, with reaction torque at each hub.
            u, v = _rotate(*qvel[:2], -qpos[2])
            slip = _WHEEL_RADIUS*qvel[3:7] - _J @ (u, v, qvel[2])
            traction = np.clip(self.traction_gain*slip, -self.traction_limit, self.traction_limit)
            fx, fy, torque = _J.T @ traction
            qfrc[:2] = _rotate(fx, fy, qpos[2])
            qfrc[2] = torque
            qfrc[3:7] = -_WHEEL_RADIUS*traction
            if self.physx:
                force += qfrc[:2] / n
            mj.mj_step(m, d)
            if d.ncon and wall_ids.size:
                geoms = d.contact.geom[:d.ncon]
                hit = np.isin(geoms, wall_ids)
                if hit.any():
                    walls.update(wall_names[int(index)] for index in geoms[hit])
        if self.physx:
            start['force'] = force.tolist()
            self.physx.write((json.dumps(start, allow_nan=False) + '\n').encode())
            self.physx.flush()
            position, velocity = json.loads(self.physx.readline())
            # Keep the contact solver's correction on collision frames.
            if not walls:
                d.qpos[:2], d.qvel[:2] = position, velocity
        self._move_ball()
        mj.mj_forward(m, d)  # Align IMU and camera transforms with final qpos.
        self.elapsed = d.time
        self._display()
        self.x, self.y, self.yaw = d.qpos[:3].tolist()
        self.gimbal = (-np.degrees(d.qpos[7:9])).tolist()
        self.gimbal_speed = (-np.degrees(d.qvel[7:9])).tolist()
        self._angles = d.qpos[3:7].tolist()
        status = int(max(abs(d.qvel[3:7])) < .01)
        self.contact = None
        entered = walls - self._walls
        if entered:
            axes = set()
            for wall in entered:
                x, y = _rotate(float(wall in ('east','west')), float(wall in ('north','south')), -self.yaw)
                axes.add('x' if abs(x) >= abs(y) else 'y')
            status |= (64 if 'x' in axes else 0) | (128 if 'y' in axes else 0)
            self.contact = dict(source='simulation', axes=sorted(axes), walls=sorted(entered),
                                contact=True, bump=False)
            self._rates = _IDLE
        self._walls = walls
        wx, wy = d.qvel[:2].tolist()
        vx, vy = _rotate(wx, wy, -self.yaw)
        ax, ay, az, gx, gy, gz = d.sensordata.tolist()
        actual = d.qvel[3:7].tolist()
        self._charge = max(0., self._charge-(.9+.1*sum(map(abs,actual)))*dt/8640)
        packet = self._packet(status, wx, wy, vx, vy, gz, ax, ay, actual)
        packet['imu'] = dict(accel_raw=[ax/9.81,-ay/9.81,-az/9.81], gyro_raw=[gx,-gy,-gz])
        return packet
