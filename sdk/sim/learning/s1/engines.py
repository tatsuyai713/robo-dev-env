"""S1 goal-tracking physics engines. Return one mean episode return per policy."""
from contextlib import contextmanager
import math
from pathlib import Path

import numpy as np


MARKER_PIXELS = 12  # a ball with fewer visible pixels of the 640x360 image counts as not seen


class Mujoco:
    engine = 'mujoco'

    def __init__(self, world=None):
        """world: a ball world of s1_ros2.scene (ball, ball-court, ...) for camera images. None is the plain arena."""
        from s1_ros2.physics import Physics, mj
        self.model_name = f'S1 SIL s1.xml, MuJoCo {mj.__version__}'
        model = Path(__file__).resolve().parents[3]/'robot/s1/ros2/s1_ros2/models/s1.xml'
        if world is None:
            self.sim = Physics(path=model)
        else:
            from s1_ros2 import scene
            # One static red ball, as `s1 sim --world NAME`. Environment settings of a SIM session do not apply.
            self.sim = Physics(path=model, world=world, objects=[scene.Ball()])

    def reset(self):
        from s1_ros2.physics import mj
        from s1_ros2.simulation import Simulation
        mj.mj_resetData(self.sim.model, self.sim.data)
        Simulation.__init__(self.sim)
        self.sim._move_objects()
        return self.sim

    def ball(self, x, y):
        """Put the ball on the floor at x, y (m, odom frame)."""
        from s1_ros2.physics import mj
        self.sim.ball.at = float(x), float(y)
        self.sim._move_objects()
        mj.mj_forward(self.sim.model, self.sim.data)

    def marker(self):
        """The ball as the camera sees it: (action, x, y, scale) of visualization_msgs/ImageMarker in the 640x360 image.

        action 0 (ADD) with the centre in pixels and the diameter of a circle of the visible area, or action 1 (REMOVE)
        and zeros when fewer than MARKER_PIXELS pixels of the ball are in view. From MuJoCo's segmentation render of
        the same pose, so the walls and the floor never count.
        """
        from s1_ros2 import yuy2
        from s1_ros2.physics import mj
        sim = self.sim
        mj.mj_forward(sim.model, sim.data)
        size = yuy2.SIZE[0]//2, yuy2.SIZE[1]//2
        if sim.renderer is None or (sim.renderer.width, sim.renderer.height) != size:
            sim.render(*size)  # makes the renderer
        sim.renderer.update_scene(sim.data, camera='rgb')
        sim.renderer.enable_segmentation_rendering()
        try:
            ids = sim.renderer.render()
        finally:
            sim.renderer.disable_segmentation_rendering()
        ball = mj.mj_name2id(sim.model, mj.mjtObj.mjOBJ_GEOM, 'ball')
        rows, columns = np.nonzero((ids[:, :, 1] == int(mj.mjtObj.mjOBJ_GEOM)) & (ids[:, :, 0] == ball))
        if len(rows) < MARKER_PIXELS:
            return 1., 0., 0., 0.
        return 0., float(columns.mean()), float(rows.mean()), float(2*math.sqrt(len(rows)/math.pi))

    def camera(self):
        """camera/image_yuy2 of the present pose: 360 rows of 1280 bytes (uint8)."""
        from s1_ros2 import yuy2
        from s1_ros2.physics import mj
        mj.mj_forward(self.sim.model, self.sim.data)  # after place(): the pose is only in qpos
        return yuy2.from_small_rgb(self.sim.render(yuy2.SIZE[0]//2, yuy2.SIZE[1]//2))

    def score(self, candidates, scenarios):
        from train import rollout
        return np.array([np.mean([rollout(theta, task, simulator=self.reset)['score']
                                  for task in scenarios]) for theta in candidates])


@contextmanager
def make_engine(name, count=None, device='cpu'):
    if name == 'mujoco':
        engine = Mujoco()
        try:
            yield engine
        finally:
            engine.sim.close()
    elif name == 'isaac':
        yield Isaac(count, device)
    else:
        raise ValueError(name)


def evaluate_batch(candidates, scenarios, step, dt=0.25):
    """Vectorized equivalent of train.rollout for fixed-heading planar chassis.

    The simulator owns position and velocity. The policy receives only the
    normalized relative goal in body coordinates, as it does on the robot.
    """
    from train import DURATION, OBS_SCALE, SPEED, TOLERANCE, Simulation
    n, batch = len(candidates), len(scenarios)
    weights = np.repeat(candidates, batch, axis=0)
    w1 = weights[:, :16].reshape(-1, 8, 2)
    w2 = weights[:, 16:].reshape(-1, 2, 8)
    tasks = np.tile(scenarios, (n, 1))
    c, s = np.cos(tasks[:, 2]), np.sin(tasks[:, 2])
    delta = tasks[:, 3:5] - tasks[:, :2]
    initial = distance = np.linalg.norm(delta, axis=1)
    score = np.zeros(len(weights))
    active = np.ones(len(weights), dtype=bool)
    for _ in range(round(DURATION/dt)):
        obs = np.stack([c*delta[:, 0]+s*delta[:, 1], -s*delta[:, 0]+c*delta[:, 1]], axis=1)
        obs /= np.maximum(distance[:, None], OBS_SCALE)
        velocity = SPEED*np.tanh(w2 @ np.tanh(w1 @ obs[:, :, None]))[:, :, 0]
        velocity[~active] = 0
        position = step(velocity)
        if not np.isfinite(position).all():
            raise ValueError("Non-finite positions in physics batch")
        delta = tasks[:, 3:5] - position
        previous, distance = distance, np.linalg.norm(delta, axis=1)
        contact = np.any(np.abs(position) >= Simulation.limit, axis=1)
        reached = distance <= TOLERANCE
        reward = (previous-distance)/initial - dt*(distance/initial + .05)/DURATION
        score += active * (reward + np.where(contact, -2., reached.astype(float)))
        active &= ~(contact | reached)
        if not active.any():
            break
    return score.reshape(n, batch).mean(axis=1)


class IsaacBody:
    """Chassis 0 of Isaac behind the pose, apply() and step() used by training.

    Same commands as the planar and MuJoCo simulators: body velocity (vx, vy, wz) or four wheel rates.
    """

    def __init__(self, isaac):
        from s1_ros2.simulation import Simulation
        self.isaac, self.limit = isaac, Simulation.limit
        self.x = self.y = self.yaw = self.elapsed = 0.
        self.contact = None
        self.target = (0., 0., 0.)

    def place(self, x, y, yaw):
        import torch
        isaac = self.isaac
        state = torch.zeros_like(isaac.robot.data.default_root_state)
        state[:, :2] = isaac.origins
        state[:, 2] = .08
        state[:, 3] = 1.
        state[0, 0] += x
        state[0, 1] += y
        state[0, 3], state[0, 6] = math.cos(yaw/2), math.sin(yaw/2)
        isaac.robot.write_root_state_to_sim(state)
        isaac.robot.reset()
        self.x, self.y, self.yaw = float(x), float(y), float(yaw)
        self.target = (0., 0., 0.)

    def apply(self, op, **fields):
        from s1_ros2 import simulation
        if op == 'stop':
            self.target = (0., 0., 0.)
        elif op == 'drive':
            self.target = tuple(float(fields[k]) for k in ('vx', 'vy', 'wz'))
        elif op == 'wheels':  # same mecanum geometry as the planar simulator
            fl, fr, rl, rr = simulation._rates(fields['rad_s'])
            r, k = simulation._WHEEL_RADIUS, simulation._K
            self.target = (r*(fl+fr+rl+rr)/4, r*(-fl+fr+rl-rr)/4, r*(-fl+fr-rl+rr)/(4*k))
        else:
            raise ValueError(f'Isaac の学習で使えない指令です: {op}')

    def step(self, dt):
        import torch
        isaac, data = self.isaac, self.isaac.robot.data
        forces = torch.zeros((isaac.count, 1, 3), device=isaac.origins.device)
        torque = torch.zeros_like(forces)
        target = torch.tensor([self.target[:2]], dtype=forces.dtype, device=forces.device)
        steps = round(dt/isaac.dt)
        if steps < 1 or abs(steps*isaac.dt - dt) > 1e-9:
            raise ValueError(f'Isaac の step(dt) の dt は、物理計算の刻み {isaac.dt} 秒の倍数にしてください（dt={dt}）')
        for _ in range(steps):
            # Same servo and traction limit as Isaac.score. Forces are in the body frame.
            slip = (target-data.root_lin_vel_b[:1, :2]) @ isaac.rollers.T
            traction = (isaac.mass / .4 * slip).clamp(-4., 4.)
            forces[:1, 0, :2] = traction @ isaac.rollers
            # Yaw: the same 100 ms response, limited to what four wheels at 4 N can turn.
            error = self.target[2] - float(data.root_ang_vel_b[0, 2])
            torque[0, 0, 2] = max(-isaac.turn, min(isaac.turn, isaac.inertia/.1*error))
            isaac.robot.set_external_force_and_torque(forces, torque)
            isaac.robot.write_data_to_sim()
            isaac.sim.step(render=False)
            isaac.robot.update(isaac.dt)
            # The wall square of the planar simulator: put back on the wall, stopped, command cleared.
            position = data.root_pos_w[0, :2]-isaac.origins[0]
            if bool((position.abs() > self.limit).any()):
                state = data.root_state_w[:1].clone()
                state[0, :2] = position.clamp(-self.limit, self.limit) + isaac.origins[0]
                state[0, 7:] = 0.
                isaac.robot.write_root_state_to_sim(state, env_ids=torch.tensor([0], device=forces.device))
                self.target = (0., 0., 0.)
                target = target*0
        self.x, self.y = (float(v) for v in (data.root_pos_w[0, :2]-isaac.origins[0]).cpu())
        w, qx, qy, qz = (float(v) for v in data.root_quat_w[0].cpu())
        self.yaw = math.atan2(2*(w*qz + qx*qy), 1 - 2*(qy*qy + qz*qz))
        if not all(math.isfinite(v) for v in (self.x, self.y, self.yaw)):
            raise ValueError('Non-finite pose in physics')
        self.elapsed += dt
        self.contact = dict(source='simulation') if max(abs(self.x), abs(self.y)) >= self.limit - 1e-3 else None
        vx, vy = (float(v) for v in data.root_lin_vel_b[0, :2].cpu())
        wz = float(data.root_ang_vel_b[0, 2])
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        return dict(velocity_raw=[c*vx-s*vy, -(s*vx+c*vy), 0., vx, -vy, 0.],
                    imu=dict(accel_raw=[0., 0., -1.], gyro_raw=[0., 0., -wz]))


class Isaac:
    """PhysX planar S1 dynamics: a rigid chassis moved by wheel traction, without gravity.

    Wheels are reduced to four roller traction forces and one yaw torque.
    The SDK's full wheel geometry runs in MuJoCo SIL.
    """
    engine = 'isaac'
    model_name = 'Isaac Lab PhysX, S1 planar rigid chassis with four roller forces'
    count = 24
    dt = .05
    mass = 3.18
    size = (.32, .26, .094)
    inertia = mass*(size[0]**2 + size[1]**2)/12  # about the vertical axis
    turn = 4*4.*.20                               # N m: four wheels at 4 N, 0.20 m from the centre

    def __init__(self, count=None, device='cpu'):
        import isaaclab.sim as sim
        self.count = count or self.count  # number of chassis in the scene
        import isaacsim.core.utils.prims as prims
        from isaaclab.assets import RigidObject, RigidObjectCfg
        import torch
        # The Isaac Lab defaults reserve 8M contact pairs (~640 MiB) for
        # massive parallel RL. Our 24 separate planar bodies never touch.
        physx = sim.PhysxCfg(gpu_max_rigid_contact_count=2**14,
                             gpu_max_rigid_patch_count=2**12,
                             gpu_found_lost_pairs_capacity=2**14,
                             gpu_found_lost_aggregate_pairs_capacity=2**14,
                             gpu_total_aggregate_pairs_capacity=2**14)
        self.sim = sim.SimulationContext(sim.SimulationCfg(dt=self.dt, render_interval=5,
                                                          physx=physx, device=device))
        # 5 m apart on a square grid, so that the chassis never touch each other and stay near the origin
        # (float32 poses: 4096 chassis span 320 m, where a float32 step is 0.03 mm).
        columns = math.ceil(math.sqrt(self.count))
        grid = [(5.*(i % columns), 5.*(i // columns)) for i in range(self.count)]
        for i, (x, y) in enumerate(grid):
            prims.create_prim(f"/World/S1_{i}", "Xform", translation=(x, y, .08))
        cfg = RigidObjectCfg(
            prim_path="/World/S1_.*/Base",
            spawn=sim.CuboidCfg(
                size=self.size,
                rigid_props=sim.RigidBodyPropertiesCfg(disable_gravity=True, linear_damping=0.),
                collision_props=sim.CollisionPropertiesCfg(),
                mass_props=sim.MassPropertiesCfg(mass=self.mass),
            ),
        )
        self.robot = RigidObject(cfg=cfg)
        self.sim.reset()
        if self.robot.num_instances != self.count:
            raise RuntimeError('Wrong number of S1 chassis in PhysX')
        device = self.sim.device
        self.origins = torch.tensor(grid, device=device)
        self.rollers = torch.tensor([[1., -1.], [1., 1.], [1., 1.], [1., -1.]], device=device)

    def reset(self):
        """One chassis with the Simulation interface, for projects that run their own episodes."""
        return IsaacBody(self)

    def score(self, candidates, scenarios):
        import torch
        data = self.robot.data
        tasks = np.tile(scenarios, (len(candidates), 1))
        n = len(tasks)
        if n > self.count:
            raise ValueError('More trials than available PhysX chassis')
        state = torch.zeros_like(data.default_root_state)
        state[:, :2] = self.origins
        state[:, 2] = .08
        state[:, 3] = 1.
        start = torch.as_tensor(tasks, dtype=state.dtype, device=state.device)
        state[:n, :2] += start[:, :2]
        state[:n, 3] = torch.cos(start[:, 2] / 2)
        state[:n, 6] = torch.sin(start[:, 2] / 2)
        self.robot.write_root_state_to_sim(state)
        self.robot.reset()
        forces = torch.zeros((self.count, 1, 3), device=state.device)
        torque = torch.zeros_like(forces)

        def advance(command):
            target = torch.as_tensor(command, dtype=state.dtype, device=state.device)
            for _ in range(5):
                # Servo response time 100 ms; bound traction at 4 N per wheel.
                slip = (target-data.root_lin_vel_b[:n, :2]) @ self.rollers.T
                traction = (self.mass / .4 * slip).clamp(-4., 4.)
                forces[:n, 0, :2] = traction @ self.rollers
                self.robot.set_external_force_and_torque(forces, torque)
                self.robot.write_data_to_sim()
                self.sim.step(render=False)
                self.robot.update(self.dt)
            return (data.root_pos_w[:n, :2]-self.origins[:n]).cpu().numpy()

        return evaluate_batch(candidates, scenarios, advance, self.dt*5)
