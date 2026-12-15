"""MuJoCo SIL. ROS coordinates internally, SDK wire conventions at the boundary."""
import math
import os
from pathlib import Path

os.environ.setdefault('MUJOCO_GL', 'egl')
import mujoco as mj
import numpy as np
from .simulation import Simulation, _IDLE, _K, _WHEEL_RADIUS, _rotate

# Each row projects body twist onto a 45-degree roller's traction axis.
_J = np.array([[1, -1, -_K], [1, 1, _K], [1, 1, -_K], [1, -1, _K]])


class Physics(Simulation):
    def __init__(self, path=None):
        super().__init__()
        if path is None:
            from ament_index_python.packages import get_package_share_directory
            path = Path(get_package_share_directory('s1_ros2'))/'models/s1.xml'
        self.model = mj.MjModel.from_xml_path(str(path))
        self.data = mj.MjData(self.model)
        self.renderer = None
        mj.mj_forward(self.model, self.data)

    def render(self):
        if self.renderer is None:
            self.renderer = mj.Renderer(self.model, height=360, width=640)
        self.renderer.update_scene(self.data, camera='rgb')
        return self.renderer.render()

    def close(self):
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None

    def step(self, dt):
        m, d = self.model, self.data
        n = round(dt/m.opt.timestep)
        if n < 1 or not math.isclose(n*m.opt.timestep, dt):
            raise ValueError('expected a positive multiple of the physics timestep')
        d.ctrl[:4] = self._rates if self._charge else _IDLE
        walls = set()
        for _ in range(n):
            d.ctrl[4:] = -np.radians(self._gimbal_rate) if d.time < self._gimbal_until else 0.
            # Saturating longitudinal slip force, with reaction torque at each hub.
            u, v = _rotate(*d.qvel[:2], -d.qpos[2])
            slip = _WHEEL_RADIUS*d.qvel[3:7] - _J @ (u, v, d.qvel[2])
            traction = np.clip(80.*slip, -4., 4.)
            fx, fy, torque = _J.T @ traction
            d.qfrc_applied[:2] = _rotate(fx, fy, d.qpos[2])
            d.qfrc_applied[2] = torque
            d.qfrc_applied[3:7] = -_WHEEL_RADIUS*traction
            mj.mj_step(m, d)
            for contact in d.contact:
                for index in contact.geom:
                    name = m.geom(index).name
                    if name in ('east','west','north','south'):
                        walls.add(name)
        mj.mj_forward(m, d)  # Align IMU and camera transforms with final qpos.
        self.elapsed = d.time
        self._display()
        self.x, self.y, self.yaw = d.qpos[:3].tolist()
        self.gimbal = (-np.degrees(d.qpos[7:9])).tolist()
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
