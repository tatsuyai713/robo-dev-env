"""Check a finalized robotd MCAP recording, including ROS data and raw IPC."""
import argparse
from collections import Counter
import json
import math

from rclpy.serialization import deserialize_message
from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions

from robot.microduck.bridge import TOPICS
from geometry_msgs.msg import PoseStamped
from robot.microduck.robotd import JOINTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bag")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--forward", action="store_true")
    args = parser.parse_args()
    reader = SequentialReader()
    reader.open(StorageOptions(uri=args.bag, storage_id="mcap"), ConverterOptions("cdr", "cdr"))
    counts = Counter()
    first = last = None
    truth = []
    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic.startswith("/sim/"):
            topic = topic[4:]
        if topic in ("/microduck/ground_truth", "/microduck/sim/ground_truth"):
            truth.append(deserialize_message(data, PoseStamped).pose.position.x)
        if topic not in TOPICS:
            continue
        msg = deserialize_message(data, TOPICS[topic])
        counts[topic] += 1
        if topic == "/microduck/robot_state":
            last = json.loads(msg.data)
            if first is None:
                first = last
        elif topic == "/microduck/joint_states":
            if list(msg.name) != JOINTS or len(msg.position) != 15 or not all(map(math.isfinite, msg.position)):
                raise SystemExit("Invalid joint data")
        elif topic == "/microduck/imu" and msg.linear_acceleration_covariance[0] != -1:
            raise SystemExit("Missing acceleration must be marked unavailable")
        elif topic == "/tf" and not any(t.child_frame_id == "trunk_base" for t in msg.transforms):
            raise SystemExit("Missing trunk transform")
    expected = args.steps or counts["/microduck/robot_state"]
    print(dict(counts))
    if not expected or any(counts[t] != expected for t in TOPICS if t != "/microduck/model") or not counts["/microduck/model"]:
        raise SystemExit("Incomplete recording")
    delta = last["odom"]["position"][0] - first["odom"]["position"][0]
    print(f"Odometry dx={delta:.3f} m, final height={last['odom']['position'][2]:.3f} m")
    if truth:
        print(f"MuJoCo dx={truth[-1]-truth[0]:.3f} m ({len(truth)} samples)")
    if args.forward and (len(truth) != expected or truth[-1]-truth[0] < .05
                         or last["safety"]["fallen"] or last["move"]["applied"][0] <= 0):
        raise SystemExit("Forward walking check failed")


if __name__ == "__main__":
    main()
