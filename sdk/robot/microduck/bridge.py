"""Microduck ROS output.

With duck_bridge, Python publishes only the mesh markers. Direct applications
also need state and TF. Isaac sends link poses from PhysX so neither path
requires loading MuJoCo when running Isaac.
"""
from pathlib import Path
import json
import math
import time

from geometry_msgs.msg import Point, Pose, PoseStamped, Vector3
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import Imu, JointState
from std_msgs.msg import Header, String
from tf2_msgs.msg import TFMessage
from visualization_msgs.msg import MarkerArray

from .robotd import JOINTS
from .visual import asset_markers, isaac_transforms, link_transforms, quaternion, visual_meshes

SOURCE = Path("/robo-dev-env/dev-env/vendor/microduck_rl")
SCENE = SOURCE / "src/mjlab_microduck/robot/microduck/scene_backlash.xml"
# Topics of duck_bridge, relative to the node namespace (/sim in SIM).
DUCK_BRIDGE = (
    "tf", "microduck/joint_states", "microduck/joint_targets", "microduck/imu", "microduck/odom",
    "microduck/base_pose", "microduck/cmd_vel_applied", "microduck/status", "microduck/battery",
    "microduck/robot_state", "microduck/clock",
)
COMMANDS = ("microduck/cmd_vel", "microduck/cmd_head", "microduck/cmd_mouth", "microduck/cmd_skill",
            "microduck/cmd_enable")


class Model:
    """Mesh markers of the Microduck MJCF, once a second, framed by duck_bridge's /tf."""

    def __init__(self, node, *, isaac=False):
        self.node = node
        self.pub = {"/microduck/model": node.create_publisher(MarkerArray, "microduck/model", 10)}
        self.isaac = isaac
        if not isaac:
            import mujoco
            self.model = mujoco.MjModel.from_xml_path(str(SCENE))
            self.data = mujoco.MjData(self.model)
        self.last_mesh = 0

    def publish_model(self, stamp):
        if time.monotonic() - self.last_mesh >= 1:
            markers = asset_markers(SCENE.parent, stamp) if self.isaac else visual_meshes(self, stamp, SOURCE)
            self.pub["/microduck/model"].publish(markers)
            self.last_mesh = time.monotonic()


class Bridge(Model):
    """Full state from the direct MuJoCo/Isaac backends (no robotd, no duck_bridge)."""
    TOPICS = {
        "/tf": TFMessage, "/microduck/imu": Imu, "/microduck/clock": Clock,
        "/microduck/joint_states": JointState, "/microduck/base_pose": PoseStamped,
        "/microduck/robot_state": String,
    }

    def __init__(self, node, *, isaac=False):
        super().__init__(node, isaac=isaac)
        self.pub.update({key: node.create_publisher(kind, key.lstrip("/"), 10) for key, kind in self.TOPICS.items()})
        if not isaac:
            self.indices = [self.model.joint(name).qposadr.item() for name in JOINTS]

    def publish(self, state):
        # Host receipt time aligns live TF with the recorder. Preserve t_ns in raw JSON.
        stamp = self.node.get_clock().now().to_msg()
        header = Header(stamp=stamp, frame_id="world")
        self.pub["/microduck/robot_state"].publish(String(data=json.dumps(state)))
        self.pub["/microduck/clock"].publish(Clock(clock=stamp))
        self.pub["/microduck/joint_states"].publish(JointState(
            header=header, name=JOINTS, position=list(map(float, state["joints"])),
            velocity=list(map(float, state.get("velocities", [])))))
        # Older robotd versions omit odometry. Match the IPC default for display only.
        odom = state.get("odom", {"position": [0., 0., 0.], "yaw": 0.})
        xyz = list(map(float, odom["position"]))
        yaw = odom["yaw"] / 2
        q = [math.cos(yaw), 0., 0., math.sin(yaw)]
        imu = state.get("imu")
        if imu and sum(v*v for v in imu["quat"]) > 1e-8:
            q = imu["quat"]
            x, y, z = map(float, imu["gyro"])
            msg = Imu(header=Header(stamp=stamp, frame_id="trunk_base"),
                      orientation=quaternion(q), angular_velocity=Vector3(x=x, y=y, z=z))
            msg.linear_acceleration_covariance[0] = -1.
            self.pub["/microduck/imu"].publish(msg)
        if self.isaac:
            transforms = isaac_transforms(state["links"], stamp)
        else:
            import mujoco
            self.data.qpos[:3] = xyz
            self.data.qpos[3:7] = q
            self.data.qpos[self.indices] = state["joints"]
            mujoco.mj_forward(self.model, self.data)
            transforms = link_transforms(self, stamp)
        self.pub["/tf"].publish(TFMessage(transforms=transforms))
        if "odom" in state:
            position = Point(x=xyz[0], y=xyz[1], z=xyz[2])
            self.pub["/microduck/base_pose"].publish(PoseStamped(
                header=header, pose=Pose(position=position, orientation=quaternion(q))))
        self.publish_model(stamp)
        return stamp
