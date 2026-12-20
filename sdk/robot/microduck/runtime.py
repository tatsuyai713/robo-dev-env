"""Adapter for the pinned Pollen Robotics MuJoCo policy runtime."""
from pathlib import Path
import runpy
import sys

import mujoco
import numpy as np

from .nodes.policy import Policy
from .robotd import JOINTS


class Microduck:
    period = 0.02

    def __init__(self, source: Path, checkpoint: Path, twist: tuple[float, float, float]):
        sys.path.insert(0, str((source / "src").resolve()))
        upstream = runpy.run_path(str(source / "scripts/infer_policy.py"))
        scene = source / "src/mjlab_microduck/robot/microduck/scene_walk_backlash.xml"
        motor = upstream["load_bam_model"](upstream["BAM_KP_FW"], 7.4, upstream["BAM_MAX_CURRENT"])
        self.model, self.data, self.motor, _ = upstream["load_mujoco_with_bam"](
            str(scene), motor, 0.005, 0.1, upstream["BAM_VIN_MIN"],
            per_joint_motors=upstream["BAM_PER_JOINT_MOTORS"],
        )
        # 上流のライブラリは物理モデルとセンサー、モーターの遅延にだけ使う。
        self.actor = Policy(checkpoint)
        self.policy = upstream["PolicyInference"](
            self.model, self.data, walking_onnx_path=str(checkpoint),
            bam_ctrl=self.motor, use_projected_gravity=True, new_cmd_obs=True,
        )
        self.twist = (0.0, 0.0, 0.0)
        self.set_twist(twist)
        self.body = self.model.body("trunk_base").id
        self.actuator_names = [self.model.actuator(i).name for i in range(self.model.nu)]
        self.order = [JOINTS.index(name) for name in self.actuator_names]
        self.canonical = np.argsort(self.order)
        self.home = np.zeros(len(JOINTS), dtype=np.float32)
        self.home[self.actor.idx] = self.policy.default_pose
        joints = self.model.actuator_trnid[:, 0]
        self.position_indices = self.model.jnt_qposadr[joints]
        self.velocity_indices = self.model.jnt_dofadr[joints]
        self.policy.bam_delay = upstream["BamCommandDelay"](
            upstream["BAM_DELAY_MIN_LAG"], upstream["BAM_DELAY_MAX_LAG"], seed=42
        )
        self.data.qpos[self.model.joint("trunk_base_freejoint").qposadr.item() + 2] = 0.125
        self.data.qpos[self.policy.joint_qpos_indices] = self.policy.default_pose
        self.policy.set_mouth(upstream["MOUTH_CLOSED"])
        self.data.qpos[self.model.joint("mouth").qposadr.item()] = self.policy.mouth_cmd
        self.motor.reset(self.data.qpos)
        self.policy.bam_delay.reset(self.policy.full_targets(self.policy.default_pose))
        self.policy.set_position_targets(self.policy.default_pose)
        mujoco.mj_forward(self.model, self.data)

    def set_twist(self, twist):
        if not np.isfinite(twist).all():
            return
        limits = [self.policy.vel_max_x, self.policy.vel_max_y, self.policy.vel_max_ang]
        command = tuple(np.clip(twist, -np.array(limits), limits).tolist())
        if command != self.twist:
            self.policy.set_vel_cmd(*command)
            self.twist = command

    def step(self, controller=None):
        # SDK の実機用ノードと同じ順序で観測を渡し、返された絶対角をそのまま使う。
        sample = dict(names=JOINTS, home=self.home, command=self.twist,
                      joints=self.data.qpos[self.position_indices][self.canonical].astype(np.float32),
                      velocities=self.data.qvel[self.velocity_indices][self.canonical],
                      imu=dict(quat=self.data.xquat[self.body], gyro=self.policy.get_base_ang_vel(),
                               gravity=self.policy.get_projected_gravity()))
        result = self.actor.step(sample, controller)
        self.policy.bam_delay.command = np.asarray(result['targets'])[self.order]
        for _ in range(round(self.period / self.model.opt.timestep)):
            self.policy.bam_delay.apply(self.motor)
            self.motor.update()
            mujoco.mj_step(self.model, self.data)
        mujoco.mj_forward(self.model, self.data)
        if not np.isfinite(self.data.qpos).all():
            raise RuntimeError("Microduck simulation state is non-finite")
        return np.asarray(result["action"], dtype=np.float32)
