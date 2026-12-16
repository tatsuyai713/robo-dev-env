"""The `mujoco` engine: many Microducks in MuJoCo with the stock walk policy in the loop.

Same body as the robotd SIM (the upstream scene_backlash.xml, 5 ms physics step, position
actuators, 4 physics steps per 20 ms robotd tick) and the same control step (control.py). On an
NVIDIA GPU all ducks run in one MuJoCo Warp batch (mujoco_warp) and the walk policy is a PyTorch
module on the same GPU, so a tick never leaves the GPU. Without a GPU the same code runs on the CPU
with the MuJoCo C library, one MjData per duck stepped by a thread pool.

Differences to the robotd SIM, on purpose (each one measured in docs/MD/Technical/Environment/06):
  * the ducks start standing at the home pose (robotd SIM starts seated and rises with sitstand),
  * the robot collides with the floor only (no self-collision), which keeps the GPU contact budget small,
  * odometry is the true pose (robotd's leg odometry drifts a little; randomize odometry noise if needed),
  * fall handling is not robotd's: a fallen duck is reported in envs.fallen and keeps lying there.
"""
import math
import os
from pathlib import Path

import numpy as np

import control

HERE = Path(__file__).resolve().parent
DEV = Path('/robo-dev-env/dev-env') if Path('/robo-dev-env/dev-env').is_dir() else HERE.parents[3]/'dev-env'
SCENE = DEV/'vendor/microduck_rl/src/mjlab_microduck/robot/microduck/scene_backlash.xml'
POLICY = DEV/'vendor/microduck-policies/velstand.onnx'
TIMESTEP = 0.005      # body_server.TIMESTEP
SUBSTEPS = 4          # physics steps per robotd tick
HOME_Z = 0.125        # body_server.HOME_TRUNK_Z
FALLEN_TILT = 0.5     # gravity z in the trunk frame above -0.5: tilted more than 60 degrees
FALLEN_Z = 0.07       # m trunk height
SETTLE_TICKS = 50     # 1 s with zero command after placement, so the policy has its balance


def load_model():
    import mujoco
    model = mujoco.MjModel.from_xml_path(str(SCENE))
    model.opt.timestep = TIMESTEP
    floor = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, 'floor')
    for geom in range(model.ngeom):
        if geom == floor or not (model.geom_contype[geom] or model.geom_conaffinity[geom]):
            continue
        # robot geoms collide with the floor (contype 1 & floor conaffinity 1) but not with each other
        model.geom_contype[geom], model.geom_conaffinity[geom] = 1, 0
    model.geom_contype[floor], model.geom_conaffinity[floor] = 1, 1
    return model


class Indices:
    def __init__(self, model):
        import mujoco
        actuators = [mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, name) for name in control.JOINTS]
        if min(actuators) < 0:
            raise ValueError(f'{SCENE}: 関節名が robotd と一致しません')
        joints = model.actuator_trnid[actuators, 0]
        self.actuators = np.array(actuators)
        self.qpos = model.jnt_qposadr[joints]
        self.qvel = model.jnt_dofadr[joints]
        free = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, 'trunk_base_freejoint')
        self.trunk = int(model.jnt_qposadr[free])
        self.trunk_dof = int(model.jnt_dofadr[free])


def quat_yaw(torch, yaw):
    return torch.stack([torch.cos(yaw/2), torch.zeros_like(yaw), torch.zeros_like(yaw), torch.sin(yaw/2)], dim=1)


def gravity_in_trunk(torch, q):
    """-R^T z for quaternions (w, x, y, z): what robotd's IMU reports (body_server.gravity_in_trunk)."""
    w, x, y, z = q.unbind(1)
    return -torch.stack([2*(x*z - w*y), 2*(y*z + w*x), 1 - 2*(x*x + y*y)], dim=1)


class WalkBodies:
    """count Microducks under robotd's control step. All state is torch tensors on self.device."""

    engine = 'mujoco'

    def __init__(self, count, device='cpu', threads=None):
        import torch
        self.torch, self.count = torch, count
        self.gpu = str(device).startswith('cuda')
        self.device = torch.device(device)
        self.model = load_model()
        self.index = Indices(self.model)
        self.policy = control.walk_policy(torch, POLICY, self.device)
        self.intents = control.Intents(torch, count, self.device)
        self.ticks = 0
        if self.gpu:
            self._init_gpu()
        else:
            self._init_cpu(threads)
        self.last_action = torch.zeros(count, 14, device=self.device)
        self.previous = None
        self.pushes = torch.zeros(count, 2, device=self.device)

    # ---------------------------------------------------------------- backends
    def _init_gpu(self):
        import mujoco
        import warp as wp
        import mujoco_warp as mjw
        wp.config.quiet = True
        wp.init()
        data = mujoco.MjData(self.model)
        self.mjw, self.wp = mjw, wp
        self.wmodel = mjw.put_model(self.model)
        # A duck on flat floor has a handful of foot contacts; 24 per world leaves room for a fall.
        self.wdata = mjw.put_data(self.model, data, nworld=self.count, nconmax=24, njmax=128)
        t = self.torch
        self.qpos = wp.to_torch(self.wdata.qpos)
        self.qvel = wp.to_torch(self.wdata.qvel)
        self.ctrl = wp.to_torch(self.wdata.ctrl)
        self.warm = wp.to_torch(self.wdata.qacc_warmstart)
        self._graph = None
        self.threads = 0

        def physics():
            if self._graph is None:
                for _ in range(SUBSTEPS):  # first call compiles the kernels outside the capture
                    mjw.step(self.wmodel, self.wdata)
                with wp.ScopedCapture() as capture:
                    for _ in range(SUBSTEPS):
                        mjw.step(self.wmodel, self.wdata)
                self._graph = capture.graph
            else:
                wp.capture_launch(self._graph)
        self._physics = physics
        del t

    def _init_cpu(self, threads):
        import mujoco
        from concurrent.futures import ThreadPoolExecutor
        self.mujoco = mujoco
        self.datas = [mujoco.MjData(self.model) for _ in range(self.count)]
        self.threads = threads or max(1, min(self.count, os.cpu_count() or 1))
        self.pool = ThreadPoolExecutor(self.threads) if self.threads > 1 else None
        chunks = np.array_split(np.arange(self.count), self.threads)
        self._chunks = [c for c in chunks if len(c)]
        t = self.torch
        self.qpos = t.zeros(self.count, self.model.nq, dtype=t.float64)
        self.qvel = t.zeros(self.count, self.model.nv, dtype=t.float64)
        self.ctrl = t.zeros(self.count, self.model.nu, dtype=t.float64)

        def run(rows):
            model, step = self.model, mujoco.mj_step
            ctrl, qpos, qvel = self.ctrl.numpy(), self.qpos.numpy(), self.qvel.numpy()
            for i in rows:
                d = self.datas[i]
                d.ctrl[:] = ctrl[i]
                for _ in range(SUBSTEPS):
                    step(model, d)
                qpos[i] = d.qpos
                qvel[i] = d.qvel

        def physics():
            if self.pool:
                list(self.pool.map(run, self._chunks))
            else:
                run(range(self.count))
        self._physics = physics

    def _write_state(self, qpos, qvel):
        if self.gpu:
            self.qpos.copy_(qpos.to(self.qpos.dtype))
            self.qvel.copy_(qvel.to(self.qvel.dtype))
            self.warm.zero_()
        else:
            self.qpos.copy_(qpos.cpu().double())
            self.qvel.copy_(qvel.cpu().double())
            for i, d in enumerate(self.datas):
                self.mujoco.mj_resetData(self.model, d)
                d.qpos[:] = self.qpos[i].numpy()
                d.qvel[:] = 0.
                self.mujoco.mj_forward(self.model, d)

    # ---------------------------------------------------------------- API
    def place(self, x, y, yaw, settle=SETTLE_TICKS):
        """All ducks standing at home pose at (x, y, yaw), then settle ticks with zero command."""
        t, ix = self.torch, self.index
        qpos = t.zeros(self.count, self.model.nq, device=self.device)
        qpos[:, ix.trunk] = x
        qpos[:, ix.trunk + 1] = y
        qpos[:, ix.trunk + 2] = HOME_Z
        qpos[:, ix.trunk + 3:ix.trunk + 7] = quat_yaw(t, yaw)
        qpos[:, list(ix.qpos)] = control.home(t, self.device)
        # passive backlash joints start at 0 (zeros above)
        qvel = t.zeros(self.count, self.model.nv, device=self.device)
        self._write_state(qpos, qvel)
        self.ctrl[:, list(ix.actuators)] = control.home(t, self.device).to(self.ctrl.dtype).to(self.ctrl.device)
        self.intents.reset()
        self.last_action.zero_()
        self.previous = None
        self.ticks = 0
        for _ in range(settle):
            self.tick()
        self.start_xy = self.state()['xy'].clone()
        return self.state()

    def tick(self):
        """One robotd tick: sensors -> observation -> walk policy -> targets -> 4 physics steps."""
        t = self.torch
        s = self.raw()
        self.intents.tick()
        obs = control.observation(t, s['gyro'], s['gravity'], s['joint_pos'], s['joint_vel'],
                                  self.last_action, self.intents)
        with t.no_grad():
            action = self.policy(obs)
        action = t.nan_to_num(action)
        self.last_action = action
        target = control.targets(t, action, self.previous, self.intents.mouth)
        self.previous = target
        self.ctrl[:, list(self.index.actuators)] = target.to(self.ctrl.dtype).to(self.ctrl.device)
        if bool((self.pushes != 0).any()):
            ix = self.index
            self.qvel[:, ix.trunk_dof:ix.trunk_dof + 2] += self.pushes.to(self.qvel.dtype).to(self.qvel.device)
            if not self.gpu:
                for i in t.nonzero(self.pushes.abs().sum(1) > 0).flatten().tolist():
                    self.datas[i].qvel[:2] += self.pushes[i].cpu().numpy()
            self.pushes.zero_()
        self._physics()
        self.ticks += 1

    def raw(self):
        t, ix = self.torch, self.index
        qpos = self.qpos.to(self.device, t.float32)
        qvel = self.qvel.to(self.device, t.float32)
        quat = qpos[:, ix.trunk + 3:ix.trunk + 7]
        return dict(pos=qpos[:, ix.trunk:ix.trunk + 3], quat=quat, linvel=qvel[:, ix.trunk_dof:ix.trunk_dof + 3],
                    gyro=qvel[:, ix.trunk_dof + 3:ix.trunk_dof + 6], gravity=gravity_in_trunk(t, quat),
                    joint_pos=qpos[:, list(ix.qpos)], joint_vel=qvel[:, list(ix.qvel)])

    def state(self):
        """Pose (true), body-frame velocity, IMU, joints and the intents robotd applies."""
        t = self.torch
        s = self.raw()
        w, x, y, z = s['quat'].unbind(1)
        yaw = t.atan2(2*(w*z + x*y), 1 - 2*(y*y + z*z))
        c, si = t.cos(yaw), t.sin(yaw)
        vx = c*s['linvel'][:, 0] + si*s['linvel'][:, 1]
        vy = -si*s['linvel'][:, 0] + c*s['linvel'][:, 1]
        fallen = (s['gravity'][:, 2] > -FALLEN_TILT) | (s['pos'][:, 2] < FALLEN_Z)
        return dict(xy=s['pos'][:, :2], x=s['pos'][:, 0], y=s['pos'][:, 1], z=s['pos'][:, 2], yaw=yaw, quat=s['quat'],
                    vx=vx, vy=vy, wz=s['gyro'][:, 2], gyro=s['gyro'], gravity=s['gravity'],
                    joint_pos=s['joint_pos'], joint_vel=s['joint_vel'], applied=self.intents.twist_ema,
                    fallen=fallen)

    def push(self, dv):
        """Add a horizontal velocity (count, 2) m/s, world frame, to the trunks at the next tick."""
        self.pushes += dv.to(self.device)

    def close(self):
        if not self.gpu and self.pool:
            self.pool.shutdown()


def describe(device):
    """Where this engine computes, for the manifest."""
    if str(device).startswith('cuda'):
        import torch
        return dict(physics='mujoco_warp (GPU)', policy='torch (GPU)', gpu=torch.cuda.get_device_name(0))
    return dict(physics='mujoco (CPU threads)', policy='torch (CPU)', gpu=None)
