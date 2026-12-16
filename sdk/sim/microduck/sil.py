"""Microduck CPU policy playback with ROS 2 and the MuJoCo viewer."""
import argparse
from robot.microduck.session import telemetry_session
from contextlib import contextmanager, nullcontext
import threading
from hashlib import file_digest
import json
from pathlib import Path
import time

import mujoco
import mujoco.viewer
import numpy as np
import rclpy
from builtin_interfaces.msg import Time
from geometry_msgs.msg import Point, Pose, PoseStamped, Transform, TransformStamped, Twist, Vector3
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import Imu, JointState
from tf2_msgs.msg import TFMessage
from std_msgs.msg import Header, String
from visualization_msgs.msg import MarkerArray

from robot.microduck.runtime import Microduck
from .controller import controller


from robot.microduck.visual import quaternion, link_transforms, visual_meshes


@contextmanager
def passive_viewer(robot):
    # MuJoCo returns before the daemon GL thread has finished releasing X11.
    before = set(threading.enumerate())
    viewer = mujoco.viewer.launch_passive(robot.model, robot.data)
    threads = set(threading.enumerate()) - before
    try:
        yield viewer
    finally:
        viewer.close()
        for thread in threads:
            thread.join(timeout=5)


def run(args, node, control=None, digest=None):
    robot = Microduck(args.source, args.policy, tuple(args.twist))
    node.create_subscription(
        Twist, "microduck/sdk/cmd_vel",
        lambda msg: robot.set_twist((msg.linear.x, msg.linear.y, msg.angular.z)), 1,
    )
    publishers = {
        "imu": node.create_publisher(Imu, "microduck/imu", 10),
        "tf": node.create_publisher(TFMessage, "tf", 10),
        "clock": node.create_publisher(Clock, "microduck/clock", 10),
        "state": node.create_publisher(JointState, "microduck/joint_states", 10),
        "base": node.create_publisher(PoseStamped, "microduck/base_pose", 10),
        "mesh": node.create_publisher(MarkerArray, "microduck/model", 10),
        "policy": node.create_publisher(String, "microduck/policy_step", 10),
    }
    if args.wait_for_recorder:
        deadline = time.monotonic() + 20
        while not all(any(endpoint.node_name == "rosbag2_recorder"
                          for endpoint in node.get_subscriptions_info_by_topic(pub.topic_name))
                      for pub in publishers.values()):
            if time.monotonic() >= deadline:
                raise TimeoutError("MCAP recorder did not subscribe to Microduck telemetry")
            rclpy.spin_once(node, timeout_sec=0.1)
    if args.wait_for_viewer:
        deadline = time.monotonic() + 20
        while not any("foxglove" in ep.node_name for ep in
                      node.get_subscriptions_info_by_topic("microduck/imu")):
            if time.monotonic() >= deadline:
                node.get_logger().warning("Lichtblick did not subscribe to /sim/microduck/imu within 20s")
                break
            rclpy.spin_once(node, timeout_sec=0.1)
        else:
            print("Lichtblick subscribed to /sim/microduck/imu", flush=True)
    with args.policy.open("rb") as file:
        policy_hash = file_digest(file, "sha256").hexdigest()

    viewer = passive_viewer(robot) if args.gui else nullcontext()
    with viewer as window:
        if window:
            with window.lock():
                window.cam.lookat[:] = robot.data.xpos[robot.body]
                window.cam.distance = 0.65
                window.cam.elevation = -18
        next_tick = time.monotonic()
        completed = 0
        for tick in range(1, args.steps + 1):
            if window and not window.is_running():
                break
            rclpy.spin_once(node, timeout_sec=0)
            if window:
                with window.lock():
                    action = robot.step(control)
                window.sync()
            else:
                action = robot.step(control)

            seconds, nanos = divmod(tick * 20_000_000, 1_000_000_000)
            stamp = Time(sec=seconds, nanosec=nanos)
            header = Header(stamp=stamp, frame_id="world")
            position = robot.data.xpos[robot.body]
            q = robot.data.xquat[robot.body]
            imu_q = np.empty(4)
            mujoco.mju_mat2Quat(imu_q, robot.data.site("imu").xmat)
            def sensor(name):
                x, y, z = robot.data.sensor(name).data.tolist()
                return Vector3(x=x, y=y, z=z)
            publishers["imu"].publish(Imu(
                header=Header(stamp=stamp, frame_id="microduck_imu"),
                orientation=quaternion(imu_q), angular_velocity=sensor("imu_ang_vel"),
                linear_acceleration=sensor("imu_accel"),
            ))
            def frame(child, xyz, rotation):
                return TransformStamped(header=header, child_frame_id=child, transform=Transform(
                    translation=Vector3(x=float(xyz[0]), y=float(xyz[1]), z=float(xyz[2])),
                    rotation=quaternion(rotation)))
            publishers["tf"].publish(TFMessage(transforms=link_transforms(robot, stamp) + [
                frame("microduck_imu", robot.data.site("imu").xpos, imu_q),
            ]))
            publishers["clock"].publish(Clock(clock=stamp))
            publishers["state"].publish(JointState(
                header=header, name=robot.actuator_names,
                position=robot.data.qpos[robot.position_indices].tolist(),
                velocity=robot.data.qvel[robot.velocity_indices].tolist(),
                effort=robot.data.actuator_force.tolist(),
            ))
            publishers["base"].publish(PoseStamped(
                header=header, pose=Pose(
                    position=Point(x=float(position[0]), y=float(position[1]), z=float(position[2])),
                    orientation=quaternion(q),
                ),
            ))
            if tick == 1 or tick % 50 == 0:
                publishers["mesh"].publish(visual_meshes(robot, stamp, args.source))
            publishers["policy"].publish(String(data=json.dumps({
                "schema_version": 1, "step": tick, "sim_time_ns": tick * 20_000_000,
                "controller_sha256": digest, "policy_sha256": policy_hash, "command_body_twist": robot.twist,
                "policy_action": action.tolist(),
                "motor_targets_rad": robot.policy.bam_delay.command.tolist(),
            }, allow_nan=False)))
            completed = tick
            if not args.fast:
                next_tick += robot.period
                remaining = next_tick - time.monotonic()
                if remaining > 0:
                    time.sleep(remaining)
                else:
                    next_tick = time.monotonic()
        rclpy.spin_once(node, timeout_sec=0.25)
        print(f"Microduck: {completed} ticks, base position {robot.data.xpos[robot.body].tolist()}", flush=True)


@telemetry_session()
def main():
    root = Path("/robo-dev-env/dev-env") if Path("/robo-dev-env/dev-env/vendor").is_dir() else Path(__file__).resolve().parents[3]
    if (root / "dev-env").is_dir():
        root = root / "dev-env"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=root / "vendor/microduck_rl")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--policy", type=Path)
    selection.add_argument("--worker", type=Path)
    parser.add_argument("--twist", type=float, nargs=3, default=(0.0, 0.0, 0.0),
                        metavar=("VX", "VY", "YAW_RATE"))
    parser.add_argument("--steps", type=int, default=1500)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--wait-for-recorder", action="store_true")
    parser.add_argument("--wait-for-viewer", action="store_true")
    args = parser.parse_args()
    if args.steps < 1 or not np.isfinite(args.twist).all():
        parser.error("steps must be positive and twist must be finite")
    if not args.policy and not args.worker:
        args.worker = root / "artifacts/bin/microduck/walk"
    if args.worker and not args.worker.is_file():
        parser.error("Build the selected program first with /sdk/build microduck or /sdk/build defaults")
    if not (args.source / "scripts/infer_policy.py").is_file() or (args.policy and not args.policy.is_file()):
        parser.error("Run ./scripts/setup-microduck to download the official model and policy")
    rclpy.init()
    node = rclpy.create_node("microduck_sil", namespace="/sim")
    try:
        if args.worker:
            with controller(args.worker) as (args.policy, digest, control):
                print(f"Controller: {args.worker} ({digest})", flush=True)
                run(args, node, control, digest)
        else:
            run(args, node)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
