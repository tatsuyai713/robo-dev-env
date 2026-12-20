"""S1 desktop SIL inside Isaac Sim. Import after AppLauncher has started Kit."""
import math

import numpy as np
import torch
from isaaclab import sim
from isaaclab.assets import RigidObject, RigidObjectCfg
from isaaclab.sensors import ContactSensor, ContactSensorCfg
from pxr import Gf, UsdGeom, UsdPhysics


# FL, FR, RL, RR. Body x forward, y left, yaw CCW. Last column is the
# moment arm of each mecanum roller (half length + half track), in metres.
_ROLLERS = np.array([[1, -1, -.2], [1, 1, .2], [1, 1, -.2], [1, -1, .2]])
_RADIUS = .05


class Chassis:
    """One persistent planar rigid body, bounded by four static PhysX colliders."""
    dt = .005

    size = (.32, .26, .094)

    def __init__(self, context, contact_ids):
        self.sim = context
        self.contact_ids = contact_ids
        self.body = RigidObject(RigidObjectCfg(
            prim_path="/World/S1",
            spawn=sim.CuboidCfg(
                size=self.size,
                rigid_props=sim.RigidBodyPropertiesCfg(disable_gravity=True, linear_damping=0., angular_damping=0.),
                collision_props=sim.CollisionPropertiesCfg(),
                mass_props=sim.MassPropertiesCfg(mass=3.18),
                activate_contact_sensors=True,
            ),
            init_state=RigidObjectCfg.InitialStateCfg(pos=(0., 0., .08)),
        ))
        # Constrain z, roll and pitch, leaving both planar axes and yaw free.
        # The constraint is solved together with the wall contacts, so no pose
        # or velocity is overwritten after a collision.
        joint = UsdPhysics.Joint.Define(self.sim.stage, "/World/Planar")
        joint.CreateBody1Rel().SetTargets(["/World/S1"])
        joint.CreateLocalPos0Attr().Set((0., 0., .08))
        for axis in ("transZ", "rotX", "rotY"):
            limit = UsdPhysics.LimitAPI.Apply(joint.GetPrim(), axis)
            limit.CreateLowAttr(1.)
            limit.CreateHighAttr(-1.)
        self.contacts = ContactSensor(ContactSensorCfg(prim_path="/World/S1"))
        self.force = torch.zeros((1, 1, 3))
        self.torque = torch.zeros_like(self.force)
        self.rates = np.zeros(4)
        self.angles = np.zeros(4)
        self.gimbal = np.zeros(2)
        self.pose = [0., 0., 0.]

    def step(self, dt, rates, gimbal):
        n = round(dt/self.dt)
        if n not in (4, 10) or not math.isclose(dt, n*self.dt):
            raise ValueError("S1 Isaac SIM expects 20 or 50 Hz")
        target, head = np.asarray(rates, dtype=float), np.asarray(gimbal, dtype=float)
        if (target.shape != (4,) or head.shape != (2,) or not np.isfinite(target).all()
                or not np.isfinite(head).all()):
            raise ValueError("Invalid S1 motor command")
        previous = self.gimbal
        self.gimbal = np.clip(previous + head*dt, (-250., -20.), (250., 35.))
        walls = set()
        # Solve the hub inertia, velocity servo and viscous slip together
        # (backward Euler). Explicit coupling at 5 ms destabilises pure yaw.
        inertia, gain, stiffness = .002, .2, 80.
        effective = inertia/self.dt + gain
        slip_gain = stiffness/(1. + stiffness*_RADIUS**2/effective)
        data = self.body.data
        for _ in range(n):
            # Velocity servos with 0.002 kg m² armature and reaction torque
            # from each wheel's slip-limited traction. Wrench is body-local.
            twist = (*data.root_lin_vel_b[0, :2].tolist(), data.root_ang_vel_b[0, 2].item())
            unloaded = (inertia/self.dt*self.rates + gain*target)/effective
            traction = np.clip(slip_gain*(_RADIUS*unloaded - _ROLLERS @ twist), -4., 4.)
            self.rates = unloaded - _RADIUS*traction/effective
            self.angles += self.rates*self.dt
            fx, fy, moment = _ROLLERS.T @ traction
            self.force[0, 0, :2] = torch.tensor([fx, fy])
            self.torque[0, 0, 2] = float(moment)
            self.body.set_external_force_and_torque(self.force, self.torque)
            self.body.write_data_to_sim()
            self.sim.step(render=False)
            self.body.update(self.dt)
            self.contacts.update(self.dt)
            x, y = data.root_pos_w[0, :2].tolist()
            w, i, j, k = data.root_quat_w[0].tolist()
            yaw = math.atan2(2*(w*k+i*j), 1-2*(j*j+k*k))
            self.pose = [x, y, yaw]
            if self.contacts.data.net_forces_w[0, 0].any():
                # 各物理ステップで接触を記録し、制御周期の途中で離れても取りこぼさない。
                c, s = abs(math.cos(yaw)), abs(math.sin(yaw))
                length, width = self.size[:2]
                extent = ((length*c + width*s)/2, (length*s + width*c)/2)
                walls.update(self.contact_ids((x, y), extent))
        return dict(pose=self.pose, velocity=[*data.root_lin_vel_w[0, :2].tolist(), data.root_ang_vel_w[0, 2].item()],
                    angles=self.angles.tolist(), rates=self.rates.tolist(), gimbal=self.gimbal.tolist(),
                    gimbal_speed=((self.gimbal-previous)/dt).tolist(), walls=sorted(walls))


class MountedCamera:
    def __init__(self, stage):
        # ヘッドレス PhysX は Fabric に姿勢を保持する。USD の撮影用台座に同じ姿勢を転記し、
        # 物理ボディには触れずに車体→ジンバル→カメラの親子変換を組む。
        root = '/World/S1CameraMount'
        mount = UsdGeom.Xform.Define(stage, root)
        self.translation = mount.AddTranslateOp()
        self.rotation = mount.AddRotateZOp()
        gimbal = UsdGeom.Xform.Define(stage, root + '/Gimbal')
        gimbal.AddTranslateOp().Set((0., 0., .20555))
        self.pan = gimbal.AddRotateZOp()
        self.tilt = gimbal.AddRotateYOp()
        self.camera = UsdGeom.Camera.Define(stage, root + '/Gimbal/Camera')
        eye = Gf.Vec3d(.07453, .00034, .0295)
        axis = Gf.Vec3d(math.cos(.04161), 0., math.sin(.04161))
        view = Gf.Matrix4d().SetLookAt(eye, eye + axis, Gf.Vec3d(0., 0., 1.))
        self.camera.AddTransformOp().Set(view.GetInverse())
        self.camera.CreateClippingRangeAttr((.001, 10.))

    def update(self, pose, gimbal):
        x, y, yaw = pose
        self.translation.Set((x, y, 0.))
        self.rotation.Set(math.degrees(yaw))
        self.pan.Set(-gimbal[0])
        self.tilt.Set(-gimbal[1])
