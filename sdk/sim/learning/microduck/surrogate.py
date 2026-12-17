"""The `surrogate` engine: a fitted model of how the stock robotd SIM answers velocity intents.

This is NOT a physics simulation. Each duck is a point with a heading whose velocity follows the
command through the same duck_bridge/robotd intent path as the real thing (control.Intents: clamp,
watchdog, EMA) and then through a response fitted to measurements of the robotd SIM
(sdk/sim/learning/microduck/measure.py -> fit.py -> surrogate.json):

  * the gait only walks when the smoothed forward command reaches `wake` (about 0.18 m/s); below it,
    and for backward, sideways-only or turn-in-place commands, the stock gait stands still,
  * walking forward, speed = forward_a + forward_b * command, reached with time constant tau_v,
  * walking, the heading turns at yaw_drift + k1 * c + k2 * c * |c| for the yaw command c, with separate
    k1, k2 for left (yaw_left) and right (yaw_right) turns (tau_w); standing, it does not turn at all,
  * sideways only for |vy| at or above lateral_wake, with lateral_gain,
  * the head follows robotd's smoothed head intent with time constant tau_head (no physics),
  * nobody falls. Train the last part on the `mujoco` engine and check with `duck sim`.

Thousands of ducks run in a few PyTorch operations per tick, on the CPU or the GPU.
"""
import json
import math
from pathlib import Path

import control

HERE = Path(__file__).resolve().parent
PARAMS = HERE/'surrogate.json'
# Fallback when surrogate.json is missing: the values fitted to robotd SIM (fit.py).
DEFAULTS = dict(wake=0.165, forward_a=0.0281, forward_b=0.409, tau_v=0.3, start_delay=0.3,
                yaw_drift=0.0478, yaw_left=[0.0921, 0.2206], yaw_right=[0.1517, 0.2807], tau_w=0.3,
                lateral_wake=0.275, lateral_gain=0.2466, tau_head=0.12)


def parameters(path=PARAMS):
    if Path(path).is_file():
        data = json.loads(Path(path).read_text())
        return {**DEFAULTS, **data['parameters']}
    return dict(DEFAULTS)


class SurrogateBodies:
    engine = 'surrogate'

    def __init__(self, count, device='cpu', params=None):
        import torch
        self.torch, self.count, self.device = torch, count, torch.device(device)
        self.p = params or parameters()
        self.intents = control.Intents(torch, count, self.device)
        zeros = lambda *shape: torch.zeros(*shape, dtype=torch.float32, device=self.device)
        self.x, self.y, self.yaw = zeros(count), zeros(count), zeros(count)
        self.v = zeros(count, 3)          # body-frame vx, vy and yaw rate
        self.walking = zeros(count)       # s the gait has been asked to walk (start delay)
        self.head = zeros(count, 4)       # head joints relative to home
        self.wake_scale = torch.ones(count, device=self.device)
        self.gain = torch.ones(count, device=self.device)
        self.pushes = zeros(count, 2)
        self.ticks = 0
        p, dt = self.p, control.TICK
        self._rate = torch.tensor([dt/p['tau_v'], dt/p['tau_v'], dt/p['tau_w']], device=self.device).clamp(max=1.)
        self._head_ix = torch.tensor(control.HEAD, device=self.device)

    def place(self, x, y, yaw, settle=0):
        self.x.copy_(x)
        self.y.copy_(y)
        self.yaw.copy_(yaw)
        for value in (self.v, self.walking, self.head, self.pushes):
            value.zero_()
        self.intents.reset()
        self.ticks = 0
        return self.state()

    def tick(self):
        t, p, dt = self.torch, self.p, control.TICK
        self.intents.tick()
        c = self.intents.twist_ema
        cx, cy, cw = c[:, 0], c[:, 1], c[:, 2]
        wake = p['wake']*self.wake_scale
        walk = (cx >= wake) | (cy.abs() >= p['lateral_wake']*self.wake_scale)
        self.walking = t.where(walk, self.walking + dt, t.zeros_like(self.walking))
        moving = (self.walking >= p['start_delay']).float()
        forward = t.clamp(p['forward_a'] + p['forward_b']*cx, min=0.)*(cx >= wake).float()
        lateral = p['lateral_gain']*cy*(cy.abs() >= p['lateral_wake']*self.wake_scale).float()
        left, right = p['yaw_left'], p['yaw_right']
        turn = p['yaw_drift'] + t.where(cw >= 0, left[0]*cw + left[1]*cw*cw.abs(), right[0]*cw + right[1]*cw*cw.abs())
        target = t.stack([forward, lateral, turn], dim=1)*(moving*self.gain)[:, None]
        rate = self._rate
        self.v += (target - self.v)*rate
        cos, sin = t.cos(self.yaw), t.sin(self.yaw)
        vx_w = cos*self.v[:, 0] - sin*self.v[:, 1] + self.pushes[:, 0]
        vy_w = sin*self.v[:, 0] + cos*self.v[:, 1] + self.pushes[:, 1]
        self.pushes *= math.exp(-dt/0.3)  # a push fades within a few tenths of a second
        self.x += vx_w*dt
        self.y += vy_w*dt
        self.yaw = t.atan2(t.sin(self.yaw + self.v[:, 2]*dt), t.cos(self.yaw + self.v[:, 2]*dt))
        self.head += (self.intents.head_ema - self.head)*min(1., dt/p['tau_head'])
        self.ticks += 1

    def state(self):
        t = self.torch
        home = control.home(t, self.device)
        joints = home.expand(self.count, 15).clone()
        joints[:, self._head_ix] += self.head
        joints[:, control.MOUTH] = control.mouth_target(t, self.intents.mouth)
        cos, sin = t.cos(self.yaw), t.sin(self.yaw)
        zero = t.zeros_like(self.x)
        return dict(xy=t.stack([self.x, self.y], 1), x=self.x, y=self.y, z=zero + 0.115, yaw=self.yaw,
                    quat=t.stack([t.cos(self.yaw/2), zero, zero, t.sin(self.yaw/2)], 1),
                    vx=self.v[:, 0] + cos*self.pushes[:, 0] + sin*self.pushes[:, 1],
                    vy=self.v[:, 1] - sin*self.pushes[:, 0] + cos*self.pushes[:, 1],
                    wz=self.v[:, 2], gyro=t.stack([zero, zero, self.v[:, 2]], 1),
                    gravity=t.stack([zero, zero, zero - 1.], 1), joint_pos=joints,
                    joint_vel=t.zeros_like(joints), applied=self.intents.twist_ema,
                    fallen=t.zeros(self.count, dtype=t.bool, device=self.device))

    def push(self, dv):
        self.pushes += dv.to(self.device)

    def configure(self, wake_scale=None, gain=None):
        if wake_scale is not None:
            self.wake_scale = wake_scale.to(self.device)
        if gain is not None:
            self.gain = gain.to(self.device)

    def close(self):
        pass


def describe(device):
    if str(device).startswith('cuda'):
        import torch
        return dict(physics='surrogate (torch, GPU)', policy='none (fitted response)', gpu=torch.cuda.get_device_name(0))
    return dict(physics='surrogate (torch, CPU)', policy='none (fitted response)', gpu=None)
