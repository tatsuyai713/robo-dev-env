"""Summarize a finalized robotd MCAP without mixing ROS and controller clocks."""
import argparse
from collections import Counter
import json
import math
import statistics

from geometry_msgs.msg import PoseStamped
from rclpy.serialization import deserialize_message
from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
from std_msgs.msg import String

from robot.microduck.robotd import JOINTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bag")
    parser.add_argument("--joint", choices=JOINTS, default="left_knee")
    args = parser.parse_args()
    index = JOINTS.index(args.joint)
    reader = SequentialReader()
    reader.open(StorageOptions(uri=args.bag, storage_id="mcap"), ConverterOptions("cdr", "cdr"))
    intervals, differences, currents = [], [], []
    modes = Counter()
    first = last = truth0 = truth1 = None
    fallen = truth_count = 0
    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic.startswith("/sim/"):
            topic = topic[4:]
        if topic in ("/microduck/ground_truth", "/microduck/sim/ground_truth"):
            truth1 = deserialize_message(data, PoseStamped).pose.position.x
            if truth0 is None:
                truth0 = truth1
            truth_count += 1
        if topic != "/microduck/robot_state":
            continue
        state = json.loads(deserialize_message(data, String).data)
        if "targets" not in state or "safety" not in state:
            raise SystemExit("Expected robotd state, not direct MuJoCo")
        if last is not None:
            dt = (state["t_ns"] - last["t_ns"]) / 1e6
            if dt <= 0:
                raise SystemExit("Non-increasing t_ns: check for mixed or restarted sessions")
            intervals.append(dt)
        if first is None:
            first = state
        last = state
        modes[state["policy"]] += 1
        fallen += int(state["safety"]["fallen"])
        differences.append(state["targets"][index] - state["joints"][index])
        if state.get("currents_ma"):
            currents.append(abs(state["currents_ma"][index]))
    if not intervals:
        raise SystemExit("Need at least two robotd samples")
    result = dict(samples=len(differences), policy_samples=dict(modes), fallen_samples=fallen,
                  interval_median_ms=statistics.median(intervals),
                  interval_p99_ms=sorted(intervals)[math.ceil(.99 * len(intervals)) - 1],
                  interval_max_ms=max(intervals), joint=args.joint,
                  target_position_rms_rad=math.sqrt(statistics.mean(d*d for d in differences)),
                  current_samples=len(currents), peak_abs_current_ma=max(currents, default=None),
                  odom_dx_m=last["odom"]["position"][0] - first["odom"]["position"][0],
                  truth_samples=truth_count, truth_dx_m=None if truth0 is None else truth1 - truth0)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
