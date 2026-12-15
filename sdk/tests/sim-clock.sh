#!/usr/bin/env bash
# Run in desktop after "s1 sim NAME" for an unmodified goal inference package.
set -eo pipefail
if [[ ! ${1:-} =~ ^[a-z][a-z0-9_-]{0,48}$ || $# != 1 ]]; then
  echo "Usage: /sdk/tests/sim-clock.sh INFERENCE_PACKAGE" >&2
  exit 2
fi
app="/workspace/artifacts/s1-sim/$1/deployed/run"
[[ -x $app ]] || { echo "Run s1 sim $1 first" >&2; exit 2; }
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=92
S1_ROS_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
export S1_ROS_PORT
source /sdk/robot/s1/ros2/zenoh.bash
export ZENOH_CONNECT="tcp/127.0.0.1:$S1_ROS_PORT"
/sdk/s1 ros2 router &
router=$!
trap 'kill "$router" 2>/dev/null || true; wait "$router" || true' EXIT
sleep 1
/usr/bin/python3 - "$app" <<'PY'
import subprocess
import sys
import time
import rclpy
from rosgraph_msgs.msg import Clock
from geometry_msgs.msg import Twist
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus

rclpy.init()
node = rclpy.create_node("time_probe", namespace="/sim")
pub = node.create_publisher(Clock, "clock", 1)
commands = []
watchdog = []
def observe(message):
    for entry in message.status:
        if entry.name == '/sim/s1_goal_policy/watchdog':
            watchdog.append(entry.level)

node.create_subscription(DiagnosticArray, 'diagnostics', observe, 10)
sub = node.create_subscription(Twist, "rl/cmd_vel", commands.append, 10)
app = subprocess.Popen([sys.argv[1]])


def spin(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if app.poll() is not None:
            raise RuntimeError("Inference app exited early")
        rclpy.spin_once(node, timeout_sec=.005)


try:
    deadline = time.monotonic() + 6
    while not pub.get_subscription_count() or not sub.get_publisher_count():
        if time.monotonic() >= deadline:
            raise RuntimeError("Missing /sim/clock subscriber or /sim/rl/cmd_vel publisher")
        spin(.05)
    spin(.25)
    if commands:
        raise RuntimeError("Timer ran before the first clock message")
    for ms, count in [(50, 1), (50, 1), (99, 1), (100, 2)]:
        pub.publish(Clock(clock=rclpy.time.Time(nanoseconds=ms*1000000).to_msg()))
        spin(.25)
        print(f"SIM {ms} ms, commands {len(commands)}", flush=True)
        if len(commands) != count:
            raise RuntimeError(f"Expected {count} commands at {ms} ms")
    if len(watchdog) < 3 or DiagnosticStatus.STALE not in watchdog:
        raise RuntimeError("Watchdog must keep publishing and detect stale input during a SIM pause")
    print(f"Received {len(watchdog)} watchdog messages including STALE")
finally:
    app.terminate()
    app.wait(timeout=5)
    node.destroy_node()
    rclpy.shutdown()
PY
