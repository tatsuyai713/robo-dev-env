"""Parallel PhysX adapter for duck train. Import only inside a running Kit."""
import torch
import isaaclab.sim as sim
from isaaclab.scene import InteractiveScene, InteractiveSceneCfg

import control
import physics
from asset import asset_config, spawn_microduck


def describe(device):
    gpu = str(device).startswith('cuda')
    kind = 'GPU' if gpu else 'CPU'
    return dict(physics=f'Isaac Lab PhysX ({kind})', policy=f'torch ({kind})',
                gpu=torch.cuda.get_device_name(0) if gpu else None)


class World:
    """One SimulationContext per process. Evaluation reuses the first rows of the training scene."""

    def __init__(self, count, device, *, direct_joints=False, objects=(), scene_cfg=None):
        self.capacity = count
        self.sim = sim.SimulationContext(sim.SimulationCfg(dt=physics.TIMESTEP, device=str(device), render_interval=4))
        if scene_cfg is not None:
            from isaaclab.assets import AssetBaseCfg
            # USD ルートと関節ツリーのルートが異なるため、生成と Articulation の登録を分ける。
            # 複製と衝突フィルタは InteractiveScene が環境設定に従って一度だけ実行する。
            path = '{ENV_REGEX_NS}/Microduck'
            robot = asset_config(path)
            scene_cfg.duck_usd = AssetBaseCfg(prim_path=path, spawn=robot.spawn, init_state=robot.init_state)
            scene_cfg.duck = robot.replace(prim_path=path+'/trunk_base', spawn=None)
            self.scene = InteractiveScene(scene_cfg)
            self.robot = self.scene['duck']
            self.sim.reset()
            self.active = None
            return
        scene = InteractiveScene(InteractiveSceneCfg(num_envs=count, env_spacing=4., replicate_physics=True))
        cfg = asset_config('/World/envs/env_.*/Microduck')
        # 関節を直接制御する教材は asset_config の位置サーボを使います。
        if not direct_joints:
            # Same drive model as the legacy Isaac goal task.
            cfg.actuators['joints'] = cfg.actuators['joints'].replace(
                stiffness=1.1, damping=.053, armature=.0018, effort_limit_sim=.96,
                velocity_limit_sim=18., friction=.0048)
        self.robot = spawn_microduck(cfg)
        floor = sim.GroundPlaneCfg()
        floor.func('/World/Ground', floor)
        if objects:
            import joint_world
            joint_world.add_isaac(sim, objects)
        scene.clone_environments(copy_from_source=False)
        if device.type == 'cpu':
            scene.filter_collisions(global_prim_paths=['/World/Ground'])
        scene.articulations['duck'] = self.robot
        self.scene = scene
        self.sim.reset()
        self.active = None


class IsaacBodies:
    engine = 'isaac'
    state = physics.WalkBodies.state
    push = physics.WalkBodies.push

    def __init__(self, world, count, device):
        self.world, self.count, self.device, self.torch = world, count, device, torch
        if count > world.capacity:
            raise ValueError(f'Isaac の台数が足りません。--parallel {count} 以上を指定してください')
        self.robot = world.robot
        self.ix = torch.tensor([self.robot.joint_names.index(j) for j in control.JOINTS], device=device)
        self.policy = control.walk_policy(torch, physics.POLICY, device)
        self.intents = control.Intents(torch, count, device)
        self.pushes = torch.zeros(count, 2, device=device)
        self.last_action = torch.zeros(count, 14, device=device)
        self.targets = self.robot.data.default_joint_pos.clone()

    def place(self, x, y, yaw):
        self.world.active = self
        r, n = self.robot, self.count
        root = r.data.default_root_state.clone()
        root[:n, 2] = physics.HOME_Z
        root[:n, 3:7] = physics.quat_yaw(torch, yaw)
        self.offset = self.world.scene.env_origins[:n].clone()
        self.offset[:, 0] -= x
        self.offset[:, 1] -= y
        root[:, :3] += self.world.scene.env_origins
        r.reset()
        self.targets[:n, self.ix] = control.home(torch, self.device)
        r.write_root_state_to_sim(root)
        r.write_joint_state_to_sim(self.targets, r.data.default_joint_vel)
        r.set_joint_position_target(self.targets)
        r.write_data_to_sim()
        self.world.sim.forward()
        r.update(physics.TIMESTEP)
        self.intents.reset()
        self.last_action.zero_()
        self.pushes.zero_()
        self._pushed = False
        self.previous = None
        self.ticks = 0
        for _ in range(physics.SETTLE_TICKS):
            self.tick()
        return self.state()

    def raw(self):
        if self.world.active is not self:
            raise ValueError('別の Isaac 環境を使った後は envs.reset() を呼んでください')
        d, n = self.robot.data, self.count
        return dict(pos=d.root_link_pos_w[:n] - self.offset, quat=d.root_link_quat_w[:n],
                    linvel=d.root_link_lin_vel_w[:n], gyro=d.root_ang_vel_b[:n],
                    gravity=d.projected_gravity_b[:n], joint_pos=d.joint_pos[:n, self.ix],
                    joint_vel=d.joint_vel[:n, self.ix])

    def tick(self):
        r, n = self.robot, self.count
        s = self.raw()
        self.intents.tick()
        obs = control.observation(torch, s['gyro'], s['gravity'], s['joint_pos'], s['joint_vel'],
                                  self.last_action, self.intents)
        self.last_action = control.walk_action(torch, self.policy, obs)
        self.previous = control.targets(torch, self.last_action, self.previous, self.intents.mouth)
        self.targets[:n, self.ix] = self.previous
        if self._pushed:
            velocity = r.data.root_vel_w.clone()
            velocity[:n, :2] += self.pushes
            r.write_root_velocity_to_sim(velocity)
            self.pushes.zero_()
            self._pushed = False
        r.set_joint_position_target(self.targets)
        for _ in range(physics.SUBSTEPS):
            r.write_data_to_sim()
            self.world.sim.step(render=False)
            r.update(physics.TIMESTEP)
        self.ticks += 1

    def close(self):
        pass  # Kit owns the shared simulation context
