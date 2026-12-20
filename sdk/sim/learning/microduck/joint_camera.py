"""Pinhole replay camera on the Microduck's head. No display or RTX context required."""
import math

import numpy as np

import control

# 制御周期の終了時に撮影するため、最初の画像の時刻は 1 フレーム分進んでいます。
TICKS_PER_FRAME = 5
CAPTURE_HZ = 1 / (TICKS_PER_FRAME * control.TICK)

WIDTH, HEIGHT = 160, 90
# Undistorted pinhole approximation of the alpha camera's 62 degree horizontal FOV.
FOCAL = .5 * WIDTH / math.tan(math.radians(31))
# Native kinematics/src/head.rs SITE_TO_CV2, converted from right/down/forward
# to the USD convention (right, up, backwards). Columns are camera axes.
SITE_TO_CAMERA = np.array([[0., 0., -1.], [-1., 0., 0.], [0., 1., 0.]])


class Capture:
    def __init__(self):
        self.frames = []
        self.poses = []

    def sample(self, tick, state):
        if (tick + 1) % TICKS_PER_FRAME:
            return
        position, rotation = self.pose(state)
        self.frames.append(self.render(position, rotation))
        self.poses.append((position.copy(), rotation.copy()))

    def save(self, path):
        positions, rotations = zip(*self.poses)
        np.savez_compressed(path, rgb=self.frames, time_s=np.arange(1, len(self.frames)+1) / CAPTURE_HZ,
                            position_m=positions, rotation=rotations, focal_px=FOCAL)


class MujocoCamera(Capture):
    def __init__(self, model):
        super().__init__()
        import mujoco as mj
        self.m, self.d = model, mj.MjData(model)
        self.site = model.site('head_camera').id
        x, y = np.meshgrid(np.arange(WIDTH) + .5 - WIDTH/2, HEIGHT/2 - np.arange(HEIGHT) - .5)
        rays = np.stack((x, y, np.full_like(x, -FOCAL)), axis=-1).reshape(-1, 3)
        self.rays = rays / np.linalg.norm(rays, axis=1, keepdims=True)
        from joint_world import MujocoColors
        self.colors = MujocoColors(model)

    def pose(self, state):
        import mujoco as mj
        self.d.qpos[:] = state[1:1+self.m.nq]
        mj.mj_forward(self.m, self.d)
        return self.d.site_xpos[self.site], self.d.site_xmat[self.site].reshape(3, 3) @ SITE_TO_CAMERA

    def render(self, position, rotation):
        import mujoco as mj
        rays = self.rays @ rotation.T
        n = len(rays)
        geom, distance, normal = np.empty(n, np.int32), np.empty(n), np.empty_like(rays)
        # Cast into the actual fixed and moving visual geometry. Hide collision
        # proxies (group 3) and the camera housing around the optical centre.
        mj.mj_multiRay(self.m, self.d, position, rays.ravel(), np.array([1, 1, 1, 0, 0, 0], np.uint8),
                       True, int(self.m.site_bodyid[self.site]), geom, distance, normal.ravel(), n, 20.)
        rgb = self.colors.lookup(geom, position, distance, rays)
        visible = geom >= 0
        rgb[visible] *= .8 + .2 * np.abs((normal[visible] * rays[visible]).sum(axis=1, keepdims=True))
        return np.clip(rgb + .5, 0, 255).astype(np.uint8).reshape(HEIGHT, WIDTH, 3)


class IsaacCamera(Capture):
    def __init__(self, robot, mesh):
        super().__init__()
        import omni.usd
        from pxr import UsdGeom
        from isaac_camera import MeshRenderer
        self.link = robot.body_names.index('bottom_head_shell')
        camera = UsdGeom.Camera.Define(omni.usd.get_context().get_stage(), '/World/MicroduckHeadCamera')
        camera.CreateFocalLengthAttr(FOCAL)
        camera.CreateHorizontalApertureAttr(float(WIDTH))
        camera.CreateVerticalApertureAttr(float(HEIGHT))
        camera.CreateClippingRangeAttr((.003, 20.))
        self.transform = camera.AddTransformOp()
        self.renderer = MeshRenderer(camera)
        self.mesh = mesh

    def pose(self, data):
        from isaaclab.utils.math import matrix_from_quat
        xyz = data.body_link_pos_w[0, self.link].cpu().numpy()
        link = matrix_from_quat(data.body_link_quat_w[0, self.link]).cpu().numpy()
        # robot_walk.xml head_camera site relative to bottom_head_shell, then SITE_TO_CAMERA.
        return xyz + link @ [0., -.0156, -.0584], link @ np.diag([-1., -1., 1.])

    def render(self, position, rotation):
        from pxr import Gf
        transform = np.eye(4)
        transform[:3, :3] = rotation.T
        transform[3, :3] = position
        self.transform.Set(Gf.Matrix4d(*transform.ravel().tolist()))
        raw = self.renderer.render(WIDTH, HEIGHT, *self.mesh)
        return np.frombuffer(raw, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)


def lab_camera_cfg():
    """Isaac Lab のレンダー製品を使い、USD の地形や追加した物体も同時に撮影する。"""
    from isaaclab.sensors import CameraCfg
    from isaaclab.sim import PinholeCameraCfg
    return CameraCfg(prim_path='{ENV_REGEX_NS}/HeadCapture', width=WIDTH, height=HEIGHT,
                     data_types=['rgb'], spawn=PinholeCameraCfg(focal_length=FOCAL*.1,
                     horizontal_aperture=WIDTH*.1, clipping_range=(.04, 20.)))


class LabCamera(Capture):
    pose = IsaacCamera.pose

    def __init__(self, world):
        super().__init__()
        self.link = world.robot.body_names.index('bottom_head_shell')
        self.camera = world.scene['head_capture']
        self.sim = world.sim

    def render(self, position, rotation):
        import torch
        from isaaclab.utils.math import quat_from_matrix
        # 光軸を USD の -Z に合わせる。描画だけを更新し、物理時刻は進めない。
        xyz = torch.as_tensor(position[None], device=self.sim.device, dtype=torch.float32)
        matrix = torch.as_tensor(rotation[None], device=self.sim.device, dtype=torch.float32)
        self.camera.set_world_poses(xyz, quat_from_matrix(matrix), convention='opengl')
        # RTX の描画キューを同じカメラ姿勢で満たし、前時刻の画像の混入を防ぐ。
        for _ in range(3):
            self.sim.render()
        self.camera.update(1/CAPTURE_HZ, force_recompute=True)
        return self.camera.data.output['rgb'][0, :, :, :3].cpu().numpy().copy()
