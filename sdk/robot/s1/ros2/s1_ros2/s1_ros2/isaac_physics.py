"""ROS-side adapter for the single S1 scene in the Isaac Sim process."""
import json
import socket
import threading

import numpy as np

from .scene import objects_for, primary_ball, render_objects, world_name
from .simulation import Simulation, _IDLE, _rotate


class IsaacPhysics(Simulation):
    def __init__(self, endpoint, world='arena', ball=None):
        super().__init__()
        self.world = world_name(world)
        self.objects = objects_for(self.world, ball)
        self.ball = primary_ball(self.objects)
        self.ball_position = self.ball.position(0.) if self.ball else None
        # A step and a camera read must each consume exactly one complete reply.
        self.lock = threading.Lock()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(10)
            sock.connect(endpoint)
            self.stream = sock.makefile('rwb')
        # 世界の構成は接続時だけ送る。初期化に失敗した状態で車体を動かさない。
        try:
            self._send(op='configure_scene', world=self.world, objects=render_objects(self.objects, 0.))
            reply = self.stream.readline()
            if not reply or json.loads(reply) != {'ready': True}:
                raise ConnectionError('Isaac Sim が世界を初期化できませんでした')
        except Exception:
            self.stream.close()
            raise

    def _send(self, **request):
        self.stream.write((json.dumps(request, allow_nan=False)+'\n').encode())
        self.stream.flush()

    def step(self, dt):
        with self.lock:
            self._send(op='step', dt=dt,
                       positions=[obj.position(self.elapsed + dt) for obj in self.objects],
                       rates=self._rates if self._charge else _IDLE,
                       gimbal=self._gimbal_rate if self.elapsed < self._gimbal_until else (0., 0.))
            line = self.stream.readline()
            if not line:
                raise ConnectionError('Isaac Sim disconnected during physics step')
            state = json.loads(line)
            self.elapsed += dt
            if self.ball:
                self.ball_position = self.ball.position(self.elapsed)
        self._display()
        self.x, self.y, self.yaw = state['pose']
        self.gimbal, self.gimbal_speed = state['gimbal'], state['gimbal_speed']
        self._angles, rates = state['angles'], state['rates']
        self._charge = max(0., self._charge-(.9+.1*sum(map(abs, rates)))*dt/8640)
        status = int(max(map(abs, rates)) < .01)
        self.contact = None
        walls = set(state['walls'])
        entered = walls - self._walls
        self._walls = walls
        if entered:
            axes = set()
            for wall in entered:
                x, y = _rotate(float(wall in ('east', 'west')), float(wall in ('north', 'south')), -self.yaw)
                axes.add('x' if abs(x) >= abs(y) else 'y')
            status |= (64 if 'x' in axes else 0) | (128 if 'y' in axes else 0)
            self.contact = dict(source='simulation', axes=sorted(axes), walls=sorted(entered),
                                contact=True, bump=False)
            self._rates = _IDLE
        wx, wy, wz = state['velocity']
        vx, vy = _rotate(wx, wy, -self.yaw)
        ax, ay = _rotate((wx-self._world_velocity[0])/dt, (wy-self._world_velocity[1])/dt, -self.yaw)
        self._world_velocity = wx, wy
        return self._packet(status, wx, wy, vx, vy, wz, ax, ay, rates)

    def render(self, width=1280, height=720, fovy=58.72):
        with self.lock:
            self._send(op='render', width=width, height=height, fovy=fovy)
            pixels = self.stream.read(width*height*3)
        if len(pixels) != width*height*3:
            raise ConnectionError('Isaac Sim disconnected during camera read')
        return np.frombuffer(pixels, np.uint8).reshape(height, width, 3)

    def camera_renderer(self):
        return lambda moment: self.render

    def close_renderer(self):
        # Owned by the remote scene. Closing the physics connection ends the session.
        pass

    def close(self):
        self.stream.close()
