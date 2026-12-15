"""S1 goal-tracking physics engines. Return one mean episode return per policy."""
from contextlib import contextmanager
from pathlib import Path

import numpy as np


class Mujoco:
    engine = 'mujoco'

    def __init__(self):
        from s1_ros2.physics import Physics, mj
        self.model_name = f'S1 SIL s1.xml, MuJoCo {mj.__version__}'
        model = Path(__file__).resolve().parents[3]/'robot/s1/ros2/s1_ros2/models/s1.xml'
        self.sim = Physics(path=model)

    def reset(self):
        from s1_ros2.physics import mj
        from s1_ros2.simulation import Simulation
        mj.mj_resetData(self.sim.model, self.sim.data)
        Simulation.__init__(self.sim)
        return self.sim

    def score(self, candidates, scenarios):
        from train import rollout
        return np.array([np.mean([rollout(theta, task, simulator=self.reset)['score']
                                  for task in scenarios]) for theta in candidates])


@contextmanager
def make_engine(name):
    if name == 'mujoco':
        engine = Mujoco()
        try:
            yield engine
        finally:
            engine.sim.close()
    elif name == 'isaac':
        yield Isaac()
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


class Isaac:
    """PhysX translational S1 dynamics for the fixed-heading goal task.

    Wheels are reduced to four roller traction forces. No gravity or steering
    is needed for this task. The SDK's full wheel geometry runs in MuJoCo SIL.
    """
    engine = 'isaac'
    model_name = 'Isaac Lab PhysX, S1 planar rigid chassis with four roller forces'
    count = 24
    dt = .05
    mass = 3.18

    def __init__(self):
        import isaaclab.sim as sim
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
                                                          physx=physx, device="cpu"))
        for i in range(self.count):
            prims.create_prim(f"/World/S1_{i}", "Xform")
        cfg = RigidObjectCfg(
            prim_path="/World/S1_.*/Base",
            spawn=sim.CuboidCfg(
                size=(.32, .26, .094),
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
        self.origins = torch.tensor([[5.*(i%6), 5.*(i//6)] for i in range(self.count)], device=device)
        self.rollers = torch.tensor([[1., -1.], [1., 1.], [1., 1.], [1., -1.]], device=device)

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
