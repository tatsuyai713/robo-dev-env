"""The `mujoco` engine: many Microducks in MuJoCo with the stock walk policy in the loop.

Same body as the robotd SIM (the upstream scene_backlash.xml, 5 ms physics step, position
actuators, 4 physics steps per 20 ms robotd tick) and the same control step (control.py). On an
NVIDIA GPU all ducks run in one MuJoCo Warp batch (mujoco_warp) and the walk policy is a PyTorch
module on the same GPU, so a tick never leaves the GPU. Without a GPU the same code runs on the CPU
with the MuJoCo C library: mujoco.rollout advances all ducks in C threads (the GIL is released).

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
if HERE == Path('/robot-learning/microduck'):
    # The standalone Isaac session mounts just the SDK learning tree and the walk policy.
    POLICY = Path('/policies/velstand.onnx')
    SCENE = Path('/robot-microduck/src/mjlab_microduck/robot/microduck/scene_backlash.xml')
else:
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
        # Index tensors made once: indexing with a Python list copies it to the GPU and waits, every tick
        self._ix_act = torch.as_tensor(self.index.actuators, dtype=torch.long, device=self.ctrl.device)
        self._ix_qpos = torch.as_tensor(self.index.qpos, dtype=torch.long, device=self.device)
        self._ix_qvel = torch.as_tensor(self.index.qvel, dtype=torch.long, device=self.device)
        self._pushed = False  # push() was called since the last tick (a host flag: no GPU sync per tick)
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
        """All ducks in one (count, state size) array advanced by mujoco.rollout in C threads.

        A thread pool of Python loops over one MjData per duck was GIL-bound (64 ducks: 7.7 ms per tick,
        rollout 1.2 ms; docs/MD/Technical/Environment/06-learning.md). rollout starts every call from the
        given state with a zero solver warm start (the old loop kept each duck's qacc_warmstart), so the
        result differs from that loop at the 1e-16 level after one tick; it is deterministic.
        """
        import mujoco
        from mujoco import rollout
        self.mujoco = mujoco
        m = self.model
        self.threads = threads or max(1, min(self.count, os.cpu_count() or 1))
        self._rollout = rollout.Rollout(nthread=self.threads if self.threads > 1 else 0)
        self._datas = [mujoco.MjData(m) for _ in range(self.threads)]  # one per rollout thread
        self._spec = mujoco.mjtState.mjSTATE_FULLPHYSICS
        size = lambda spec: mujoco.mj_stateSize(m, spec)
        # FULLPHYSICS is time, qpos, qvel, act, ... in this order
        self._qpos = slice(size(mujoco.mjtState.mjSTATE_TIME), size(mujoco.mjtState.mjSTATE_TIME | mujoco.mjtState.mjSTATE_QPOS))
        self._qvel = slice(self._qpos.stop, self._qpos.stop + m.nv)
        reset = mujoco.MjData(m)
        self._initial = np.empty(size(self._spec))
        mujoco.mj_getState(m, reset, self._initial, self._spec)
        self._state = np.tile(self._initial, (self.count, 1))
        self._warm = np.zeros((self.count, m.nv))
        self._controls = np.empty((self.count, SUBSTEPS, m.nu))
        t = self.torch
        self.qpos = t.zeros(self.count, m.nq, dtype=t.float64)
        self.qvel = t.zeros(self.count, m.nv, dtype=t.float64)
        self.ctrl = t.zeros(self.count, m.nu, dtype=t.float64)

        def physics():
            self._controls[:] = self.ctrl.numpy()[:, None, :]
            states, _ = self._rollout.rollout(m, self._datas, self._state, self._controls, nstep=SUBSTEPS,
                                              initial_warmstart=self._warm)
            self._state = states[:, -1]
            self.qpos.numpy()[:] = self._state[:, self._qpos]
            self.qvel.numpy()[:] = self._state[:, self._qvel]
        self._physics = physics

    def _write_state(self, qpos, qvel):
        if self.gpu:
            self.qpos.copy_(qpos.to(self.qpos.dtype))
            self.qvel.copy_(qvel.to(self.qvel.dtype))
            self.warm.zero_()
        else:
            self.qpos.copy_(qpos.cpu().double())
            self.qvel.copy_(qvel.cpu().double())
            self._state = np.tile(self._initial, (self.count, 1))
            self._state[:, self._qpos] = self.qpos.numpy()
            self._state[:, self._qvel] = self.qvel.numpy()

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
        self.ctrl[:, self._ix_act] = control.home(t, self.device).to(self.ctrl.dtype).to(self.ctrl.device)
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
        action = control.walk_action(t, self.policy, obs)
        self.last_action = action
        target = control.targets(t, action, self.previous, self.intents.mouth)
        self.previous = target
        self.ctrl[:, self._ix_act] = target.to(self.ctrl.dtype).to(self.ctrl.device)
        if self._pushed:
            self._pushed = False
            ix = self.index
            self.qvel[:, ix.trunk_dof:ix.trunk_dof + 2] += self.pushes.to(self.qvel.dtype).to(self.qvel.device)
            if not self.gpu:  # the trunk's x, y velocity in the rollout state
                start = self._qvel.start + ix.trunk_dof
                self._state[:, start:start + 2] += self.pushes.cpu().numpy()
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
                    joint_pos=qpos[:, self._ix_qpos], joint_vel=qvel[:, self._ix_qvel])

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
        self._pushed = True

    def close(self):
        if not self.gpu:
            self._rollout.close()


def describe(device):
    """Where this engine computes, for the manifest."""
    if str(device).startswith('cuda'):
        import torch
        return dict(physics='mujoco_warp (GPU)', policy='torch (GPU)', gpu=torch.cuda.get_device_name(0))
    return dict(physics='mujoco.rollout (CPU threads)', policy='torch (CPU)', gpu=None)
