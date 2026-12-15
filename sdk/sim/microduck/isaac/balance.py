"""DirectRLEnv for learning Microduck balance in PhysX."""
import torch

import isaaclab.sim as sim_utils
from isaaclab.assets import ArticulationCfg
from isaaclab.envs import DirectRLEnv, DirectRLEnvCfg
from isaaclab.scene import InteractiveSceneCfg
from isaaclab.utils import configclass
from isaaclab_tasks.direct.cartpole.agents.rsl_rl_ppo_cfg import CartpolePPORunnerCfg

from asset import asset_config, spawn_microduck


@configclass
class BalanceCfg(DirectRLEnvCfg):
    decimation = 4
    episode_length_s = 6.0
    action_space = 15
    observation_space = 54
    state_space = 0
    sim: sim_utils.SimulationCfg = sim_utils.SimulationCfg(dt=0.005, render_interval=decimation)
    scene: InteractiveSceneCfg = InteractiveSceneCfg(num_envs=128, env_spacing=1.0, replicate_physics=True)
    robot: ArticulationCfg = asset_config("/World/envs/env_.*/Microduck")


@configclass
class BalancePPORunnerCfg(CartpolePPORunnerCfg):
    experiment_name = "microduck_isaac_balance"


class BalanceEnv(DirectRLEnv):
    def __init__(self, cfg, render_mode=None, **kwargs):
        super().__init__(cfg, render_mode, **kwargs)
        if self.robot.num_joints != self.cfg.action_space:
            raise RuntimeError(f"Expected 15 Microduck joints, found {self.robot.joint_names}")
        self.actions = torch.zeros_like(self.robot.data.default_joint_pos)

    def _setup_scene(self):
        self.robot = spawn_microduck(self.cfg.robot)
        ground = sim_utils.GroundPlaneCfg()
        ground.func("/World/Ground", ground)
        self.scene.clone_environments(copy_from_source=False)
        if self.device == "cpu":
            self.scene.filter_collisions(global_prim_paths=["/World/Ground"])
        self.scene.articulations["microduck"] = self.robot
        light = sim_utils.DomeLightCfg(intensity=2000.0)
        light.func("/World/Light", light)

    def _pre_physics_step(self, actions):
        self.actions.copy_(actions.clamp(-1.0, 1.0))

    def _apply_action(self):
        data = self.robot.data
        targets = data.default_joint_pos + 0.3 * self.actions
        limits = data.soft_joint_pos_limits
        self.robot.set_joint_position_target(targets.clamp(limits[..., 0], limits[..., 1]))

    def _get_observations(self):
        data = self.robot.data
        return {"policy": torch.cat((
            data.projected_gravity_b, data.root_lin_vel_b, data.root_ang_vel_b,
            data.joint_pos - data.default_joint_pos, data.joint_vel, self.actions,
        ), dim=-1)}

    def _get_rewards(self):
        data = self.robot.data
        height_error = data.root_link_pos_w[:, 2] - data.default_root_state[:, 2] - self.scene.env_origins[:, 2]
        return (
            data.projected_gravity_b[:, 2].square() * (data.projected_gravity_b[:, 2] < 0)
            + torch.exp(-300.0 * height_error.square())
            - 0.2 * data.root_lin_vel_b.square().sum(dim=-1)
            - 0.02 * data.root_ang_vel_b.square().sum(dim=-1)
            - 0.05 * self.actions.square().mean(dim=-1)
        )

    def _get_dones(self):
        height = self.robot.data.root_link_pos_w[:, 2] - self.scene.env_origins[:, 2]
        fallen = (height < 0.065) | (self.robot.data.projected_gravity_b[:, 2] > -0.45)
        return fallen, self.episode_length_buf >= self.max_episode_length - 1

    def _reset_idx(self, env_ids):
        if env_ids is None:
            env_ids = self.robot._ALL_INDICES
        super()._reset_idx(env_ids)
        data = self.robot.data
        root = data.default_root_state[env_ids].clone()
        root[:, :3] += self.scene.env_origins[env_ids]
        self.robot.write_root_pose_to_sim(root[:, :7], env_ids)
        self.robot.write_root_velocity_to_sim(root[:, 7:], env_ids)
        positions = data.default_joint_pos[env_ids].clone()
        positions += torch.empty_like(positions).uniform_(-0.025, 0.025)
        self.robot.write_joint_state_to_sim(positions, data.default_joint_vel[env_ids], env_ids=env_ids)
        self.actions[env_ids] = 0
