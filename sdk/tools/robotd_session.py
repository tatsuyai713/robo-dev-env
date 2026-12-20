"""Supervise one robotd observation session and finalize its MCAP on exit."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from robot.microduck.session import telemetry_session
from contextlib import contextmanager, nullcontext
from datetime import datetime
import signal
import sys
import time

import rclpy
import rclpy.parameter
from rclpy.signals import SignalHandlerOptions

from robot.microduck.bridge import Bridge, COMMANDS, DUCK_BRIDGE, Model
from robot.package_graph import PackageGraph
from sim.microduck.robotd import process, simulator, ground_truth
from geometry_msgs.msg import Point, Pose, PoseStamped, Twist, Vector3
from std_msgs.msg import Header
from rosgraph_msgs.msg import Clock
from robot.microduck.visual import quaternion


@contextmanager
def deployed(program):
    """Run an isolated copy. Neither a build nor a deployed service can replace it."""
    if program is None:
        yield None
        return
    with TemporaryDirectory(prefix='duck-run-') as tmp:
        app = Path(tmp)/program.name
        shutil.copyfile(program,app)
        app.chmod(0o700)
        yield app


def project_node(executable):
    """DUCK_PROJECT_NODE of an io.yaml app (simapp_NAME): app_NAME, the node name the robot's unit gives it
    (duck-node-unit), so logs and diagnostics name the project instead of the template's default duck_app."""
    name = Path(executable).name if executable else ''
    if not name.startswith('simapp_'):
        return {}
    return {'DUCK_PROJECT_NODE': 'app_' + name[len('simapp_'):].replace('-', '_')}


def quiet_zenoh(args):
    """RUST_LOG for the LWRCL processes of a SIM (duck_bridge and the app), as s1 sim sets it: Zenoh's
    shared-memory watchdog warns at every start that it cannot raise its thread priority without root.
    That is harmless on a PC; other warnings and errors stay visible. An explicit RUST_LOG is kept."""
    if args.hardware:
        return {}
    return {'RUST_LOG': os.environ.get('RUST_LOG') or 'warn,zenoh_shm::watchdog=error'}


BRIDGE = Path("artifacts/bin/yocto/x86_64/duck_bridge")


def first_frame(node, relay, timeout=15):
    """Block until duck_bridge publishes robot.state, so no robotd frame precedes the recording."""
    from std_msgs.msg import String
    got = []
    sub = node.create_subscription(String, "microduck/robot_state", lambda _: got.append(1), 10)
    try:
        deadline = time.monotonic() + timeout
        while not got:
            if relay.poll() is not None:
                raise RuntimeError(f"duck_bridge exited with {relay.returncode}")
            if time.monotonic() > deadline:
                raise RuntimeError("duck_bridge did not relay robotd within 15 s")
            rclpy.spin_once(node, timeout_sec=.02)
    finally:
        node.destroy_subscription(sub)


def uses_bridge(args):
    return args.backend == "robotd" or (args.backend == "isaac" and bool(project_node(args.program)))


@contextmanager
def backend(args, folder, before_enable=None):
    if args.backend == "isaac" and uses_bridge(args):
        from sim.microduck.isaac_bridge import isaac_bridge
        with isaac_bridge(folder, os.environ["ROBOT_ISAAC_SOCKET"]) as session:
            yield session
        return
    if args.backend in ("mujoco", "isaac"):
        from sim.microduck.direct import direct
        endpoint = os.environ["ROBOT_ISAAC_SOCKET"] if args.backend == "isaac" else None
        with direct(args.vx or 0., endpoint, lockstep=args.program.name == "goal_policy") as session:
            yield session
        return
    session = nullcontext(("/run/duck/robotd.sock", None)) if args.hardware else simulator(folder, before_enable)
    truth = nullcontext() if args.hardware else ground_truth()
    with session as (path, command), truth as read_body:
        yield path, command, read_body, None, "robotd"


@contextmanager
def duck_bridge(args, path, namespace):
    """The same C++ bridge as on the robot. Managed SIMs run it as a service."""
    if not uses_bridge(args) or args.managed:
        yield None
        return
    if not BRIDGE.is_file():
        raise RuntimeError("Missing duck_bridge. Run sdk/build sdk/robot/microduck/bridge --target sil")
    # A SIM frame publishes nine topics back to back without batching. Reserve
    # queue slots for the whole burst without blocking the bridge on a slow reader.
    env = {}
    queue = "transport/link/tx/queue/size/data"
    current = os.environ.get("ZENOH_CONFIG_OVERRIDE", "")
    if not args.hardware and queue + "=" not in current:
        env["ZENOH_CONFIG_OVERRIDE"] = ";".join(filter(None, [current, queue + "=16"]))
    # A physical robot forwarded over SSH stays read-only, as robotd-live always was.
    with process([str(BRIDGE), *(["--observe"] if args.hardware else [])], MICRODUCK_SOCKET=path,
                 DUCK_NAMESPACE=namespace, **env, **quiet_zenoh(args),
                 LD_LIBRARY_PATH="/tools/native:" + os.environ.get("LD_LIBRARY_PATH", "")) as proc:
        yield proc


def recording_regex(namespace, hardware=False):
    """Topics recorded besides the list (ros2 bag record --regex adds them to --topics), as s1 sim does.

    SIM: every topic under /sim, so the topics an app creates itself (/sim/local/..., any other name, and io.yaml
    topics renamed on the right-hand side) are in the MCAP too. The S1 SIM's camera images are left out (large;
    they only appear when an S1 SIM runs at the same time). Robot: the inter-node topics [/NAMESPACE]/local/..."""
    prefix = re.escape(namespace.rstrip("/"))
    return "^(/[^/]+)?/local/" if hardware else f"^{prefix}/(?!camera/)"


def run(node, args, graph):
    robotd = uses_bridge(args)
    goal = None
    if args.monitor:
        # 記録や実機と同じ duck_bridge の最新標本だけを見る。制御周期は待たせない。
        from std_msgs.msg import String
        from collections import deque
        latest = deque(maxlen=1)
        node.create_subscription(String, "microduck/robot_state",
                                 lambda msg: latest.append(msg.data), 1)
    # With robotd every state topic comes from duck_bridge; Python adds the mesh.
    bridge = (Model if robotd else Bridge)(node, isaac=args.backend == "isaac")
    if not args.hardware:
        bridge.pub["clock"] = node.create_publisher(Clock, "clock", 1)
        topic = "microduck/ground_truth"
        bridge.pub[topic] = node.create_publisher(PoseStamped, topic, 10)
    # Only the demo (no app, or --vx) drives. A publisher that never sends would still count as a second
    # source at duck_bridge, which warns about every second publisher on microduck/cmd_vel.
    drives = robotd and not args.hardware and not args.managed and (not args.program or args.vx is not None)
    cmd_vel = node.create_publisher(Twist, "microduck/cmd_vel", 10) if drives else None
    mode = "hardware" if args.hardware else "sil"
    folder = Path("/robo-dev-env/workspace/microduck/results/recordings")
    folder.mkdir(parents=True, exist_ok=True)
    bag = f"{folder}/{args.backend}-{mode}-{datetime.now():%Y%m%d-%H%M%S-%f}"
    extras = ["/diagnostics", "/microduck/sdk/state", "/microduck/sdk/policy", "/microduck/sdk/cmd_vel"]
    topics = [pub.topic_name for pub in bridge.pub.values()]
    extras = [node.resolve_topic_name(topic.lstrip("/")) for topic in extras]
    if robotd:
        extras += [node.resolve_topic_name(t) for t in (*DUCK_BRIDGE, *COMMANDS)]
    runtime = TemporaryDirectory(prefix="duck-")
    path = "/run/duck/robotd.sock" if args.hardware else runtime.name + "/robotd.sock"
    with runtime, duck_bridge(args, path, node.get_namespace()) as relay:
        if relay:
            # Its publishers exist before robotd does: the recorder must hear the first frame.
            topics += [node.resolve_topic_name(t) for t in DUCK_BRIDGE if t != "microduck/battery"]
        with process(["ros2", "bag", "record", "-s", "mcap", "--storage-config-file",
                      "config/mcap.yaml", "--output", bag, "--disable-keyboard-controls",
                      "--topics", *dict.fromkeys([*topics, *extras]),
                      "--regex", recording_regex(node.get_namespace(), args.hardware)]) as recorder:
            deadline = time.monotonic() + 25
            while not all(any(info.node_name.startswith("rosbag2_recorder")
                              for info in node.get_subscriptions_info_by_topic(name))
                          for name in topics):
                if recorder.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("MCAP recorder did not subscribe to all topics")
                if relay and relay.poll() is not None:
                    raise RuntimeError(f"duck_bridge exited with {relay.returncode}")
                time.sleep(.1)
            if args.wait_for_viewer:
                deadline = time.monotonic() + 25
                while not any("foxglove" in info.node_name for info in
                              node.get_subscriptions_info_by_topic("microduck/imu")):
                    if time.monotonic() > deadline:
                        node.get_logger().warning("Viewer not subscribed yet. Continuing with MCAP recording.")
                        break
                    time.sleep(.1)
            with deployed(args.program) as executable, \
                    backend(args, runtime.name, relay and (lambda _: first_frame(node, relay))) \
                    as (path, command, read_body, frames, protocol), \
                    (process([str(executable)], MICRODUCK_SOCKET=path, MICRODUCK_BACKEND=protocol,
                             **({"DUCK_FRAME_CLOCK": "1"} if protocol == "jsonl" else {}),
                             DUCK_NAMESPACE=node.get_namespace(),
                             **project_node(executable), **quiet_zenoh(args),
                             LD_LIBRARY_PATH="/tools/native:" + os.environ.get("LD_LIBRARY_PATH", ""))
                     if args.program else nullcontext()) as app:
                print(f"Connected to {path}. Recording {bag}", flush=True)
                if args.managed:
                    state = Path('artifacts/duck-sim-services')
                    (state/'socket.tmp').write_text(str(path))
                    # The bridge is a service of the managed SIM: duck bridge stop --sim can stop it.
                    # Boot it before publishing the socket file, which is what duck commands wait for.
                    sys.path.insert(0, str(Path(__file__).resolve().parent))
                    import duck_bridge as managed_bridge
                    try:
                        managed_bridge.sim_service("boot", socket=str(path))
                    except (OSError, ValueError, RuntimeError) as exc:
                        node.get_logger().error(f"duck_bridge did not start in the managed SIM: {exc}")
                    (state/'socket.tmp').replace(state/'socket')
                start = time.monotonic()
                goal = GoalTrial(node, args.goal, bag, args.until_reached) if args.goal else None
                # robotd paces the direct backends' frames. With robotd, this loop
                # only adds SIM time, ground truth and the mesh at robotd's 50 Hz.
                ticks = iter(frames) if frames is not None else paced(0.02)
                # Ctrl-C (or docker stop) ends the run like --steps does: the MCAP is finished and its path printed.
                stopped = []
                handlers = {sig: signal.signal(sig, lambda *_: stopped.append(1)) for sig in (signal.SIGINT, signal.SIGTERM)}
                for tick, state in enumerate(ticks, 1):
                    if stopped:
                        break
                    if recorder.poll() is not None:
                        raise RuntimeError("MCAP recorder exited")
                    if relay and relay.poll() is not None:
                        raise RuntimeError(f"duck_bridge exited with {relay.returncode}")
                    graph.received()
                    if robotd:
                        stamp = node.get_clock().now().to_msg()
                        bridge.publish_model(stamp)
                    else:
                        stamp = bridge.publish(state)
                    if read_body:
                        body = read_body()
                        # robotd t_ns is a host timestamp. Use the engine's world time.
                        ns = round(body["sim_time"]*1e9) if protocol == "robotd" else state["t_ns"]
                        bridge.pub["clock"].publish(Clock(clock=rclpy.time.Time(nanoseconds=ns).to_msg()))
                        x, y, z = body["trunk"]
                        if args.monitor:
                            rclpy.spin_once(node, timeout_sec=0.)
                            if tick % 50 == 0 or tick == args.steps:
                                sample = json.loads(latest.pop()) if latest else {}
                                move = sample.get("move", {}).get("applied")
                                speed = f"{move[0]:+.3f}" if move else "?"
                                fallen = sample.get("safety", {}).get("fallen")
                                flag = {True: 'あり', False: 'なし'}.get(fallen, '?')
                                print(f"[SIM {tick/50:5.1f}s] {sample.get('policy', '?')} "
                                      f"指令={speed} m/s  位置=({x:+.3f}, {y:+.3f}) m  高さ={z:.3f} m  "
                                      f"転倒={flag}", flush=True)
                        if goal:
                            goal.sample(body, tick)
                        bridge.pub[topic].publish(PoseStamped(
                            header=Header(stamp=stamp, frame_id="world"),
                            pose=Pose(position=Point(x=x, y=y, z=z),
                                      orientation=quaternion(body["imu"]["quat"]))))
                    if app and app.poll() is not None:
                        if app.returncode:
                            raise RuntimeError(f"Application exited with {app.returncode}")
                        break
                    if cmd_vel and command and tick % 5 == 0:
                        vx = (args.vx or 0.) if time.monotonic() - start >= 7 else 0.
                        # The demo drives through duck_bridge, like any ROS node would.
                        cmd_vel.publish(Twist(linear=Vector3(x=vx)))
                    if tick == args.steps or (goal and goal.done):
                        break
                else:
                    if app and app.wait(timeout=3):
                        raise RuntimeError(f"Application exited with {app.returncode}")
                for sig, handler in handlers.items():
                    signal.signal(sig, handler)
                if goal and not stopped:
                    goal.finish()
            time.sleep(.3)
    if recorder.returncode:
        raise RuntimeError(f"Recorder failed with {recorder.returncode}")
    print("MCAP", next(Path(bag).glob("*.mcap")), flush=True)
    if goal and goal.result is not None and not goal.result:
        # The recording is complete; the goal test itself failed (duck sim APP --x X --y Y).
        raise SystemExit(f"目標の試験は不合格です（終了時に目標から {GoalTrial.ARRIVED:g} m 以内にいないか、転倒）。"
                         f"詳細: {bag}.goal.json")


class GoalTrial:
    """duck sim --x X --y Y: publish the goal (odom frame) and judge the walk from the selected engine's ground truth.

    The goal is in the odom frame that duck_bridge publishes. In robotd SIM that frame starts at the world
    origin with yaw 0 (measured: odom and ground truth both read 0, 0, 0 before the first step), so the goal
    is also the world target. The report measures the distance with the simulator's ground truth, not with
    robotd's odometry (which reads about 10 % long while walking): an odometry error shows as a miss."""
    ARRIVED = 0.25   # m, same as the example's success radius
    FALLEN_Z = 0.07  # m, trunk height of a duck lying on the floor
    STANDING_Z = 0.095  # m, robotd SIM starts seated (about 0.06) and stands up first

    def __init__(self, node, goal, bag, hold=None):
        self.node, self.goal, self.bag = node, goal, bag
        self.hold = hold     # s: with --until-reached, end the trial once the duck has stayed within ARRIVED this long
        self.inside = None   # SIM time since which the duck is within ARRIVED
        self.done = False
        self.pub = node.create_publisher(Point, "microduck/goal", 10)
        self.start = None
        self.samples = []
        self.reached = None
        self.fell = None
        self.result = None  # success of finish(), None before the duck stood up

    def sample(self, body, tick):
        x, y, z = body["trunk"]
        w, qx, qy, qz = body["imu"]["quat"]
        yaw = math.atan2(2*(w*qz + qx*qy), 1 - 2*(qy*qy + qz*qz))
        t = body["sim_time"]
        if self.start is None and z < self.STANDING_Z:
            return  # still rising from the seated start
        if tick % 5 == 0:
            self.pub.publish(Point(x=float(self.goal[0]), y=float(self.goal[1])))
        if self.start is None:
            self.start = dict(t=t, x=x, y=y, yaw=yaw)
            self.target = (float(self.goal[0]), float(self.goal[1]))
        distance = math.hypot(self.target[0] - x, self.target[1] - y)
        if self.reached is None and distance <= self.ARRIVED:
            self.reached = t - self.start["t"]
        if self.fell is None and z < self.FALLEN_Z:
            self.fell = t - self.start["t"]
        self.inside = (self.inside if self.inside is not None else t) if distance <= self.ARRIVED else None
        if self.hold is not None and self.inside is not None and self.fell is None and t - self.inside >= self.hold:
            self.done = True  # reached and held for hold seconds: --until-reached ends the trial and judges it now
        if tick % 10 == 0:
            self.samples.append([round(t - self.start["t"], 3), round(x, 4), round(y, 4), round(yaw, 4), round(z, 4),
                                 round(distance, 4)])
        self.last = dict(t=t - self.start["t"], x=x, y=y, yaw=yaw, z=z, distance=distance)

    def finish(self):
        if self.start is None:
            return
        report = dict(goal=list(self.target), start=self.start, final=self.last, until_reached=self.hold,
                      ended_early=self.done,
                      final_distance=self.last["distance"], reached_seconds=self.reached, arrived_radius=self.ARRIVED,
                      fell_seconds=self.fell, fallen=self.fell is not None,
                      success=self.last["distance"] <= self.ARRIVED and self.fell is None,
                      trajectory_columns=["t", "x", "y", "yaw", "z", "distance"], trajectory=self.samples)
        self.result = report["success"]
        path = Path(self.bag + ".goal.json")
        temp = path.with_name(path.name + ".tmp")  # replaced atomically: never a truncated report
        temp.write_text(json.dumps(report, indent=1) + "\n")
        temp.replace(path)
        print("GOAL REPORT", path, json.dumps({k: report[k] for k in ("final_distance", "reached_seconds", "fallen",
                                                                       "success")}), flush=True)


def paced(period):
    deadline = time.monotonic()
    while True:
        yield None
        deadline = max(deadline + period, time.monotonic() - period)
        time.sleep(max(0., deadline - time.monotonic()))


@telemetry_session()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=0, help="0 streams until interrupted")
    parser.add_argument("--monitor", action="store_true", help="Print stock SIM telemetry once per second")
    parser.add_argument("--wait-for-viewer", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hardware", action="store_true")
    mode.add_argument("--vx", type=float)
    parser.add_argument("--backend", choices=["robotd", "mujoco", "isaac"], default="robotd")
    parser.add_argument("--program", help="x86_64 executable name from /sdk/build yocto")
    parser.add_argument('--managed', action='store_true')
    parser.add_argument("--goal", type=float, nargs=2, metavar=("X", "Y"),
                        help="publish microduck/goal (odom frame, m) and write a report from the ground truth")
    parser.add_argument("--until-reached", type=float, metavar="HOLD",
                        help="with --goal: end once the duck has stayed within the arrival radius for HOLD s")
    args = parser.parse_args()
    if args.monitor and (args.hardware or args.backend != 'robotd' or args.managed):
        parser.error('--monitor requires a foreground robotd SIM')
    if args.goal and (args.hardware or not uses_bridge(args) or args.managed):
        parser.error("--goal requires a simulator with duck_bridge")
    if args.until_reached is not None and (not args.goal or not 0 <= args.until_reached <= 600):
        parser.error("--until-reached HOLD (0-600 s) needs --goal")
    if args.managed and (args.hardware or args.program or args.backend!='robotd' or args.vx is not None):
        parser.error('--managed requires the robotd simulator without a foreground program')
    if args.backend in ("mujoco", "isaac") and not args.program:
        parser.error("Direct SIM requires --program NAME")
    if args.program is not None:
        if args.hardware or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", args.program):
            parser.error("Use --program NAME in robotd SIL only")
        args.program = Path("artifacts/bin/yocto/x86_64") / args.program
        if not args.program.is_file() or args.program.is_symlink():
            parser.error("Build the application with /sdk/build yocto first")
        with args.program.open("rb") as stream:
            header = stream.read(20)
            if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\x00":
                parser.error("SIL requires --arch x86_64")
            stream.seek(0)
            print(f"{args.program} SHA256={hashlib.file_digest(stream, 'sha256').hexdigest()}", flush=True)
    if args.steps < 0 or not -.2 <= (args.vx or 0.) <= .2:
        parser.error("steps must be nonnegative and vx in [-0.2, 0.2]")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    # The session's own node publishes from its loop and never spins: services it advertised would never answer
    # (ros2 param list /sim/microduck_robotd waited forever). It has no parameters, so it offers no services.
    node = rclpy.create_node("microduck_robotd", namespace="/" if args.hardware else "/sim",
                             start_parameter_services=False,
                             parameter_overrides=[rclpy.parameter.Parameter("start_type_description_service", value=False)])
    # The links of the app under test too (an io.yaml app is the node app_NAME, see project_node).
    app = project_node(args.program).get("DUCK_PROJECT_NODE")
    graph = PackageGraph(node, ("duck_node", "goal_policy", *([app] if app else [])), monitor_frames=True)
    try:
        run(node, args, graph)
    except KeyboardInterrupt:
        pass
    finally:
        if args.managed:
            for name in ('socket', 'socket.tmp'):
                (Path('artifacts/duck-sim-services')/name).unlink(missing_ok=True)
        graph.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
