"""PhysX Microduck gait adapter. Import only after launching the Isaac app."""
import numpy as np
import torch
from onnx.reference import ReferenceEvaluator

import isaaclab.sim as sim_utils
from asset import asset_config, spawn_microduck

# The frozen velstand network uses actuator order; the USD may enumerate
# joints in a different traversal order. Explicitly exclude the mouth.
JOINTS = ("left_hip_yaw left_hip_roll left_hip_pitch left_knee left_ankle "
          "neck_pitch head_pitch head_yaw head_roll "
          "right_hip_yaw right_hip_roll right_hip_pitch right_knee right_ankle").split()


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
        if set(self.r.joint_names) != set(JOINTS + ["mouth"]):
            raise ValueError(f"Unexpected USD joints: {self.r.joint_names}")
        self.joints = [self.r.joint_names.index(name) for name in JOINTS]
        self.rest = self.r.data.default_joint_pos.clone()
        self.rest[:, self.r.joint_names.index("mouth")] = -.08726646
        self.policy = ReferenceEvaluator(str(model))
        self.obs = np.zeros((1, 61), dtype=np.float32)
        if self.policy.input_names != ["obs"] or self.policy.output_names != ["actions"]:
            raise ValueError("Expected the Microduck velstand ONNX graph")

    def state(self):
        data = self.r.data
        return self.pose(data.root_link_pos_w[0].tolist(), data.root_link_quat_w[0].tolist())

    def reset(self):
        self.obs.fill(0.)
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
        self.obs[0, :34] = torch.cat((
            data.root_ang_vel_b[0], data.projected_gravity_b[0],
            (data.joint_pos - self.rest)[0, self.joints], data.joint_vel[0, self.joints],
        )).cpu().numpy()
        # 34:48 contains the previous action. The 13 command slots are body
        # twist, head offsets and pose offsets. Training uses zero yaw.
        # Keep Python and exported float32 C++ inference on the same
        # millimetre-per-second command grid before contact integration.
        self.obs[0, 48:50] = np.round(np.asarray(velocity[:2], dtype=np.float64), 3)
        self.obs[0, 50] = velocity[2] if len(velocity) > 2 else 0.
        action = self.policy.run(None, {"obs": self.obs})[0]
        if action.shape != (1, 14) or not np.isfinite(action).all():
            raise ValueError("Invalid walking policy output")
        self.obs[:, 34:48] = action
        target = self.rest.clone()
        target[:, self.joints] += torch.as_tensor(action, device=target.device)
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
