"""Run the compiled S1 policy against MuJoCo on an isolated ROS 2 Zenoh router."""
import argparse
from contextlib import contextmanager
import sys
import json
import math
import os
from pathlib import Path
import subprocess
import time

import rclpy
from geometry_msgs.msg import Point, Twist, Vector3
from std_msgs.msg import Float32
from train import SPEED, TOLERANCE
from s1_ros2.bridge import Driver
from s1_ros2.model import description
from ament_index_python.packages import get_package_share_directory


# One SIM step per 20 ms of wall time: odom, imu, joint_states and the clock at 50 Hz and the camera at up to
# 30 Hz, as on the robot (s1_telemetry, about 50 Hz) and in the other SIM modes (s1 sim of other apps,
# s1 project start --sim, s1 demo). The test budget and the stop check below are in seconds, not steps.
DT = .02
STEPS = round(18/DT)          # 18 s of SIM time to reach the goal and stop
STOPPED = round(.15/DT)       # zero commands at the goal for 150 ms


class World:
    def __init__(self, node, goal, limit=SPEED):
        self.node = node
        self.limit = limit
        self.goal = goal
        self.sim = node.robot
        self.last = None
        self.received = 0
        self.heard = None  # time.monotonic() of the last command
        self.max_axis = 0.
        self.target = node.create_publisher(Point, 'rl/goal', 10)
        self.distance = node.create_publisher(Float32, 'rl/distance', 10)
        self.sub = node.create_subscription(Twist, 'rl/cmd_vel', self.command, 10)
    def command(self, msg):
        linear, angular = msg.linear, msg.angular
        if (not math.isfinite(linear.x) or not math.isfinite(linear.y) or
                linear.z != 0 or angular != Vector3()):
            raise ValueError('Invalid planar velocity')
        self.max_axis = max(self.max_axis, abs(linear.x), abs(linear.y))
        if self.max_axis > self.limit + 1e-6:
            raise ValueError('Policy exceeded axis speed limit')
        self.last = (linear.x, linear.y)
        self.received += 1
        self.heard = time.monotonic()

    def step(self, publish_odom):
        vx, vy = self.last or (0., 0.)
        self.sim.apply('drive', vx=vx, vy=vy, wz=0.)
        self.node.sim_step(time.monotonic(), dt=DT, publish_odom=publish_odom)
        if self.sim.contact:
            raise RuntimeError('Simulation wall contact')
        self.target.publish(self.goal)
        distance = math.hypot(self.goal.x-self.sim.x, self.goal.y-self.sim.y)
        self.distance.publish(Float32(data=distance))
        return distance


@contextmanager
def launch_policy(args):
    if args.temporary:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'tools'))
        import s1_once
        with s1_once.launch(args.binary, None, node=args.node) as app:
            try:
                yield app
            finally:
                output = app.log()
                (args.report.parent/'app.log').write_text(output)
                print(output, flush=True)
        return
    app = subprocess.Popen([str(args.binary.resolve())], env=dict(os.environ, S1_SIMULATION="1", S1_NAMESPACE="/sim"))
    try:
        yield app
    finally:
        if app.poll() is None:
            app.terminate()
            try:
                app.wait(timeout=2.)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()


def run(node, args, report, app):
    world = World(node, Point(x=args.x, y=args.y), args.max_speed)
    try:
        start = time.monotonic()
        last_pose = 0.
        stopped = 0
        pause = None
        tick = start
        for _ in range(STEPS):
            if (status := app.poll()) is not None:
                raise RuntimeError(f'Policy exited early with status {status}')
            # Inject a real odometry dropout during motion. Keep advancing the
            # simulator and applying every command, including stale responses.
            distance = world.step(pause is None or report['stale_odom_zero'])
            if pause is None or report['stale_odom_zero']:
                last_pose = world.sim.elapsed
            # The robot's odometry comes at about 50 Hz whatever the app does: one 20 ms step per 20 ms of wall
            # time, with the last command that arrived meanwhile. An app may answer each odom at once (model.trigger,
            # decimated to its period, e.g. every 50 ms) or on its own timer; both see the odometry as on the robot.
            tick += DT
            while (left := tick - time.monotonic()) > 0:
                rclpy.spin_once(node, timeout_sec=left)
            tick = max(tick, time.monotonic() - DT)  # a late step does not make the next ones come in a burst
            if world.received == 0:
                if time.monotonic()-start < 2:
                    continue
                raise RuntimeError('Timed out waiting for /sim/rl/cmd_vel')
            if time.monotonic() - world.heard > .18:
                raise RuntimeError('Timed out waiting for /sim/rl/cmd_vel')
            zero = world.last == (0., 0.)
            if pause is None:
                if not zero:
                    pause = last_pose
            elif not report['stale_odom_zero']:
                gap = round(world.sim.elapsed-pause, 6)
                if gap >= .30 and not zero:
                    raise RuntimeError('Nonzero command after stale odometry')
                if zero and gap >= .20:
                    report.setdefault('first_stale_zero_s', round(gap, 4))
                    if gap >= .40:
                        report['stale_odom_zero'] = True
                continue
            elif distance <= TOLERANCE and zero:
                stopped += 1
                if stopped >= STOPPED:
                    report.update(success=True, reached=True, seconds=round(time.monotonic()-start, 3))
                    return
            else:
                stopped = 0
        raise RuntimeError('Goal not reached and stopped within SIL time budget')
    finally:
        report.update(commands=world.received, max_axis_m_s=world.max_axis,
                      x=world.sim.x, y=world.sim.y, sim_seconds=round(world.sim.elapsed, 3),
                      distance_m=math.hypot(args.x-world.sim.x, args.y-world.sim.y))


def attach_adapter(node, direction, topic, kind, wire):
    """Forward custom ROS types that the LWRCL image does not ship as JSON."""
    from rosidl_runtime_py.convert import message_to_ordereddict
    from rosidl_runtime_py.set_message import set_message_fields
    from rosidl_runtime_py.utilities import get_message
    from std_msgs.msg import String

    topic = topic.lstrip('/')
    message = get_message(kind)
    if direction == 'inputs':
        publisher = node.create_publisher(String, wire, 1)

        def encode(msg):
            publisher.publish(String(data=json.dumps(message_to_ordereddict(msg))))

        node.create_subscription(message, topic, encode, 1)
    else:
        publisher = node.create_publisher(message, topic, 1)

        def decode(msg):
            output = message()
            set_message_fields(output, json.loads(msg.data))
            publisher.publish(output)

        node.create_subscription(String, wire, decode, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('--temporary', action='store_true')
    parser.add_argument('--node', help='ROS node name of the temporary app (S1_PROJECT_NODE)')
    parser.add_argument('--adapters', type=json.loads, default={})
    parser.add_argument('--remap', action='append', default=[])
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--x', type=float, default=.2)
    parser.add_argument('--y', type=float, default=.1)
    parser.add_argument('--max-speed', type=float, default=SPEED)
    args = parser.parse_args()
    if not TOLERANCE < math.hypot(args.x, args.y) <= .85:
        parser.error('choose a goal more than 5 cm and at most 85 cm from the origin')
    if os.getenv('RMW_IMPLEMENTATION') != 'rmw_zenoh_cpp' or not os.getenv('ZENOH_CONNECT'):
        parser.error('set RMW_IMPLEMENTATION=rmw_zenoh_cpp and ZENOH_CONNECT')
    report = dict(goal=[args.x, args.y], success=False, reached=False, stale_odom_zero=False,
                  speed_limit_m_s=args.max_speed, tolerance_m=TOLERANCE, binary=str(args.binary))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        ros_args = ['--ros-args', '-r', '__ns:=/sim', '-r', '/tf:=tf', '-r', '/tf_static:=tf_static']
        for rule in args.remap:
            ros_args.extend(['-r', rule])
        rclpy.init(args=ros_args)
        root = Path(get_package_share_directory('robomaster_description'))
        node = Driver(sil_model=description(root/'urdf/robomaster_s1.urdf.xacro'), ros_args=ros_args)
        node.timer.cancel()  # run() steps the SIM itself, 50 Hz in real time (DT)
        try:
            for adapter in args.adapters.values():
                attach_adapter(node, *adapter)
            with launch_policy(args) as app:
                run(node, args, report, app)
        finally:
            node.close()
            if rclpy.ok():
                rclpy.shutdown()
    except Exception as error:
        report.update(success=False, error=str(error))
        raise
    finally:
        data = json.dumps(report, indent=2, allow_nan=False)
        args.report.write_text(data+'\n')
        print(data)


if __name__ == '__main__':
    main()
