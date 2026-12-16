"""Supervise one robotd observation session and finalize its MCAP on exit."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from robot.microduck.session import telemetry_session
from contextlib import contextmanager, nullcontext
from datetime import datetime
import signal
import time

import rclpy
from rclpy.signals import SignalHandlerOptions

from robot.microduck.bridge import Bridge
from robot.package_graph import PackageGraph
from robot.microduck.robotd import states
from sim.microduck.robotd import process, simulator, ground_truth
from geometry_msgs.msg import Point, Pose, PoseStamped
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


@contextmanager
def backend(args):
    if args.backend in ("mujoco", "isaac"):
        from sim.microduck.direct import direct
        endpoint = os.environ["ROBOT_ISAAC_SOCKET"] if args.backend == "isaac" else None
        with direct(args.vx or 0., endpoint, lockstep=args.program.name == "goal_policy") as session:
            yield session
        return
    session = nullcontext(("/run/duck/robotd.sock", None)) if args.hardware else simulator()
    truth = nullcontext() if args.hardware else ground_truth()
    with session as (path, command), truth as read_body, states(path) as frames:
        yield path, command, read_body, frames, "robotd"


def run(node, args, graph):
    bridge = Bridge(node)
    if not args.hardware:
        bridge.pub["clock"] = node.create_publisher(Clock, "clock", 1)
        topic = "microduck/ground_truth"
        bridge.pub[topic] = node.create_publisher(PoseStamped, topic, 10)
    mode = "hardware" if args.hardware else "sil"
    folder = Path("/robo-dev-env/workspace/microduck/results/recordings")
    folder.mkdir(parents=True, exist_ok=True)
    bag = f"{folder}/{args.backend}-{mode}-{datetime.now():%Y%m%d-%H%M%S-%f}"
    extras = ["/diagnostics", "/microduck/sdk/state", "/microduck/sdk/policy", "/microduck/sdk/cmd_vel"]
    topics = [pub.topic_name for pub in bridge.pub.values()]
    extras = [node.resolve_topic_name(topic.lstrip("/")) for topic in extras]
    with process(["ros2", "bag", "record", "-s", "mcap", "--storage-config-file",
                  "config/mcap.yaml", "--output", bag, "--disable-keyboard-controls",
                  "--topics", *topics, *extras]) as recorder:
        deadline = time.monotonic() + 25
        while not all(any(info.node_name.startswith("rosbag2_recorder")
                          for info in node.get_subscriptions_info_by_topic(name))
                      for name in topics):
            if recorder.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("MCAP recorder did not subscribe to all topics")
            time.sleep(.1)
        if args.wait_for_viewer:
            deadline = time.monotonic() + 25
            while not any("foxglove" in info.node_name for info in
                          node.get_subscriptions_info_by_topic("microduck/imu")):
                if time.monotonic() > deadline:
                    node.get_logger().warning("Viewer not subscribed yet. Continuing with MCAP recording.")
                    break
                time.sleep(.1)
        with deployed(args.program) as executable, backend(args) as (path, command, read_body, frames, protocol), \
                (process([str(executable)], MICRODUCK_SOCKET=path, MICRODUCK_BACKEND=protocol,
                         **({"DUCK_FRAME_CLOCK": "1"} if protocol == "jsonl" else {}),
                         LD_LIBRARY_PATH="/tools/native:" + os.environ.get("LD_LIBRARY_PATH", ""))
                 if args.program else nullcontext()) as app:
            print(f"Connected to {path}. Recording {bag}", flush=True)
            if args.managed:
                state = Path('artifacts/duck-sim-services')
                (state/'socket.tmp').write_text(str(path))
                (state/'socket.tmp').replace(state/'socket')
            start = time.monotonic()
            for tick, state in enumerate(frames, 1):
                if recorder.poll() is not None:
                    raise RuntimeError("MCAP recorder exited")
                graph.received()
                stamp = bridge.publish(state)
                if read_body:
                    body = read_body()
                    # robotd t_ns is a host timestamp. Use MuJoCo's world time.
                    ns = round(body["sim_time"]*1e9) if protocol == "robotd" else state["t_ns"]
                    bridge.pub["clock"].publish(Clock(clock=rclpy.time.Time(nanoseconds=ns).to_msg()))
                    x, y, z = body["trunk"]
                    bridge.pub[topic].publish(PoseStamped(
                        header=Header(stamp=stamp, frame_id="world"),
                        pose=Pose(position=Point(x=x, y=y, z=z),
                                  orientation=quaternion(body["imu"]["quat"]))))
                if app and app.poll() is not None:
                    if app.returncode:
                        raise RuntimeError(f"Application exited with {app.returncode}")
                    break
                if command and not args.managed and (not app or args.vx is not None) and tick % 5 == 0:
                    command("robot.move", vx=(args.vx or 0.) if time.monotonic() - start >= 7 else 0., vy=0., vyaw=0.)
                if tick == args.steps:
                    break
            else:
                if app and app.wait(timeout=3):
                    raise RuntimeError(f"Application exited with {app.returncode}")
        time.sleep(.3)
    if recorder.returncode:
        raise RuntimeError(f"Recorder failed with {recorder.returncode}")
    print("MCAP", next(Path(bag).glob("*.mcap")), flush=True)


@telemetry_session()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=0, help="0 streams until interrupted")
    parser.add_argument("--wait-for-viewer", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hardware", action="store_true")
    mode.add_argument("--vx", type=float)
    parser.add_argument("--backend", choices=["robotd", "mujoco", "isaac"], default="robotd")
    parser.add_argument("--program", help="x86_64 executable name from /sdk/build yocto")
    parser.add_argument('--managed', action='store_true')
    args = parser.parse_args()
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
    node = rclpy.create_node("microduck_robotd", namespace="/" if args.hardware else "/sim")
    graph = PackageGraph(node, ("duck_node", "goal_policy"), monitor_frames=True)
    try:
        run(node, args, graph)
    except KeyboardInterrupt:
        pass
    finally:
        if args.managed:
            Path('artifacts/duck-sim-services/socket').unlink(missing_ok=True)
        graph.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
