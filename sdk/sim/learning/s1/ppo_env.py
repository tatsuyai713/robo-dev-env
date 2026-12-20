"""Isaac Lab goal navigation with the planar S1 chassis used by engines.Isaac."""
import math

import torch
import isaaclab.sim as sim_utils
from isaaclab.assets import RigidObject, RigidObjectCfg
from isaaclab.envs import DirectRLEnv, DirectRLEnvCfg
from isaaclab.scene import InteractiveSceneCfg
from isaaclab.utils import configclass

from engines import Isaac
from ppo_task import configure_scene, terminations
from model import SCALE, SPEED, TOLERANCE


@configclass
class GoalCfg(DirectRLEnvCfg):
    decimation = 1
    episode_length_s = 6.
    action_space = 2
    observation_space = 2
    state_space = 0
    sim = sim_utils.SimulationCfg(
        dt=Isaac.dt,
        physx=sim_utils.PhysxCfg(gpu_max_rigid_contact_count=2**14, gpu_max_rigid_patch_count=2**12,
                           gpu_found_lost_pairs_capacity=2**14, gpu_found_lost_aggregate_pairs_capacity=2**14,
                           gpu_total_aggregate_pairs_capacity=2**14),
    )
    scene = InteractiveSceneCfg(num_envs=128, env_spacing=5., replicate_physics=True)
    robot = RigidObjectCfg(
        prim_path="/World/envs/env_.*/Base",
        init_state=RigidObjectCfg.InitialStateCfg(pos=(0., 0., .08)),
        spawn=sim_utils.CuboidCfg(
            size=Isaac.size,
            rigid_props=sim_utils.RigidBodyPropertiesCfg(disable_gravity=True, linear_damping=0.),
            collision_props=sim_utils.CollisionPropertiesCfg(),
            mass_props=sim_utils.MassPropertiesCfg(mass=Isaac.mass),
        ),
    )


class GoalEnv(DirectRLEnv):
    def __init__(self, run):
        self.task = run.task
        cfg = GoalCfg()
        cfg.episode_length_s = self.task.horizon * Isaac.dt
        configure_scene(cfg, self.task.scene_source, run.parallel, InteractiveSceneCfg)
        cfg.sim.device = run.isaac_device
        cfg.seed = run.seed
        self.ranges = run.randomization or {}
        if self.ranges.keys() - {'friction', 'mass', 'drive_force'}:
            raise ValueError("PPO randomize supports friction, mass and drive_force only")
        super().__init__(cfg)
        self.rollers = torch.tensor([[1., -1.], [1., 1.], [1., 1.], [1., -1.]], device=self.device)
        self.goal = torch.zeros(self.num_envs, 2, device=self.device)
        self.forces = torch.zeros(self.num_envs, 1, 3, device=self.device)
        self.torque = torch.zeros_like(self.forces)
        self.parameters = torch.ones(self.num_envs, 3, device=self.device)

    def _setup_scene(self):
        if self.task.scene_source is not None:
            # InteractiveScene が車体も含めて生成・複製済み。
            self.robot = self.scene.rigid_objects["chassis"]
            return
        self.robot = RigidObject(self.cfg.robot)
        self.scene.rigid_objects["chassis"] = self.robot
        self.scene.clone_environments(copy_from_source=False)
        if self.device == 'cpu':
            self.scene.filter_collisions(global_prim_paths=[])

    def _reset_idx(self, env_ids):
        super()._reset_idx(env_ids)
        yaw = torch.empty(len(env_ids), device=self.device).uniform_(-math.pi, math.pi)
        angle, radius = self.task.targets(len(env_ids), self.device)
        self.place(env_ids, yaw, angle, radius)
        for i, name in enumerate(('friction', 'mass', 'drive_force')):
            if name in self.ranges:
                self.parameters[env_ids, i] = torch.empty_like(yaw).uniform_(*self.ranges[name])

    def place(self, ids, yaw, angle, radius):
        self.goal[ids] = torch.stack((angle.cos(), angle.sin()), dim=1) * radius[:, None]
        state = self.robot.data.default_root_state[ids].clone()
        state[:, :3] += self.scene.env_origins[ids]
        state[:, 3] = (yaw / 2).cos()
        state[:, 6] = (yaw / 2).sin()
        self.robot.write_root_state_to_sim(state, env_ids=ids)

    def position(self):
        return self.robot.data.root_pos_w[:, :2] - self.scene.env_origins[:, :2]

    def _get_observations(self):
        dx, dy = (self.goal - self.position()).T
        w, _, _, z = self.robot.data.root_quat_w.T
        c, s = 1 - 2*z*z, 2*w*z
        self.distance = torch.sqrt(dx*dx + dy*dy)
        features = torch.stack((c*dx + s*dy, -s*dx + c*dy), dim=1)
        return {"policy": features / self.distance.clamp_min(SCALE)[:, None]}

    def _pre_physics_step(self, actions):
        self.command = SPEED * actions.tanh() * (self.distance > TOLERANCE)[:, None]

    def _apply_action(self):
        # Body frame, 100 ms velocity servo and 4 N traction limit per roller.
        friction, mass, drive = self.parameters.split(1, dim=1)
        slip = (self.command - self.robot.data.root_lin_vel_b[:, :2]) @ self.rollers.T
        traction = (Isaac.mass / .4 * friction * slip).clamp(-4 * drive, 4 * drive)
        self.forces[:, 0, :2] = (traction @ self.rollers) / mass
        self.robot.set_external_force_and_torque(self.forces, self.torque)

    def _get_dones(self):
        self.remaining = (self.goal - self.position()).norm(dim=1)
        self.reached = self.task.terminated(self.remaining, TOLERANCE)
        return terminations(self.reached, self.episode_length_buf, self.task.horizon)

    def _get_rewards(self):
        return self.task.reward(self.distance, self.remaining, self.reached, SPEED, self.step_dt)
