"""PhysX Microduck gait adapter. Import only after launching the Isaac app."""
import numpy as np
import torch
from robot.microduck.nodes.policy import Policy
from robot.microduck.robotd import JOINTS

import isaaclab.sim as sim_utils
from asset import asset_config, spawn_microduck


class IsaacWalk:
    def __init__(self, model, device, pose):
        self.pose = pose
        self.dt = .005
        cfg = sim_utils.SimulationCfg(dt=self.dt, render_interval=4, device=device)
        self.sim = sim_utils.SimulationContext(cfg)
        ground = sim_utils.GroundPlaneCfg()
        ground.func("/World/Ground", ground)
        cfg = asset_config("/World/Microduck")
        # Use a torque-limited servo, rather than the stiff USD viewer drives.
        # The armature and effective viscous damping are the Microduck MJCF
        # estimates. The PhysX implicit drive uses 2x the nominal MJCF gain.
        cfg.actuators["joints"] = cfg.actuators["joints"].replace(
            stiffness=1.1, damping=.053, armature=.0018, effort_limit_sim=.96,
            velocity_limit_sim=18., friction=.0048)
        self.r = spawn_microduck(cfg)
        self.sim.reset()
        if set(self.r.joint_names) != set(JOINTS):
            raise ValueError(f"Unexpected USD joints: {self.r.joint_names}")
        self.joints = [self.r.joint_names.index(name) for name in JOINTS]
        self.rest = self.r.data.default_joint_pos.clone()
        self.rest[:, self.r.joint_names.index("mouth")] = -.08726646
        self.policy = Policy(model)
        self.home = self.rest[0, self.joints].cpu().numpy().copy()
        self.home[9] = 0.

    def state(self):
        data = self.r.data
        return self.pose(data.root_link_pos_w[0].tolist(), data.root_link_quat_w[0].tolist())

    def reset(self):
        self.policy.reset()
        self.rng = np.random.default_rng(42)
        self.history = [self.rest] * 7
        self.r.reset()
        data = self.r.data
        root = data.default_root_state.clone()
        root[:, 2] = .125
        self.r.write_root_pose_to_sim(root[:, :7])
        self.r.write_root_velocity_to_sim(root[:, 7:])
        self.r.write_joint_state_to_sim(self.rest, data.default_joint_vel)
        self.r.set_joint_position_target(self.rest)
        self.r.write_data_to_sim()
        self.sim.forward()
        self.r.update(self.dt)
        return self.state()

    def step(self, velocity):
        data = self.r.data
        # USD の走査順から実機の関節順に変換する。推論と関節目標の生成は実機と共通。
        command = np.zeros(3)
        command[:2] = np.round(np.asarray(velocity[:2], dtype=np.float64), 3)
        if len(velocity) > 2:
            command[2] = velocity[2]
        sample = dict(names=JOINTS, home=self.home, command=command,
                      joints=data.joint_pos[0, self.joints].cpu().numpy(),
                      velocities=data.joint_vel[0, self.joints].cpu().numpy(),
                      imu=dict(gyro=data.root_ang_vel_b[0].cpu().numpy(),
                               gravity=data.projected_gravity_b[0].cpu().numpy(),
                               quat=data.root_link_quat_w[0].cpu().numpy()))
        result = self.policy.step(sample)
        target = self.rest.clone()
        target[:, self.joints] = torch.as_tensor(result['targets'], device=target.device, dtype=target.dtype)
        lo, hi = data.soft_joint_pos_limits.unbind(-1)
        target = target.clamp(lo, hi)
        # Match the 15–30 ms actuator delay used by the frozen gait policy.
        for _ in range(4):
            self.history = self.history[1:] + [target]
            self.r.set_joint_position_target(self.history[-1-int(self.rng.integers(3,7))])
            self.r.write_data_to_sim()
            self.sim.step(render=False)
            self.r.update(self.dt)
        return self.state()
