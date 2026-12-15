"""Validate the essential channels and summarize a Microduck MCAP run."""
import argparse
import json

from geometry_msgs.msg import PoseStamped
from rclpy.serialization import deserialize_message
from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
from std_msgs.msg import String


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bag")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--require-lwrcl", action="store_true")
    args = parser.parse_args()
    reader = SequentialReader()
    reader.open(StorageOptions(uri=args.bag, storage_id="mcap"), ConverterOptions("cdr", "cdr"))
    required = ("clock", "joint_states", "base_pose", "policy_step")
    counts = dict.fromkeys(required + ("model",), 0)
    first = last = status = None
    commands = set()
    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic.startswith("/sim/"):
            topic = topic[4:]
        if not topic.startswith("/microduck/"):
            continue
        channel = topic.removeprefix("/microduck/")
        if channel in counts:
            counts[channel] += 1
        if channel == "base_pose":
            point = deserialize_message(data, PoseStamped).pose.position
            last = (point.x, point.y, point.z)
            if first is None:
                first = last
        elif channel == "policy_step":
            step = json.loads(deserialize_message(data, String).data)
            if step["step"] != counts[channel]:
                raise SystemExit(f"Missing or out-of-order policy step {counts[channel]}")
            commands.add(tuple(step["command_body_twist"]))
        elif channel == "lwrcl_status":
            status = json.loads(deserialize_message(data, String).data)
    expected = args.steps if args.steps is not None else counts["policy_step"]
    if expected < 1 or any(counts[channel] != expected for channel in required) or not counts["model"]:
        raise SystemExit(f"Incomplete recording: expected {expected} steps, got {counts}")
    if args.require_lwrcl and (status is None or status["valid_joint_states"] < 1 or status["invalid_joint_states"]):
        raise SystemExit(f"No valid lwrcl observation: {status}")
    displacement = [round(end - start, 4) for start, end in zip(first, last, strict=True)]
    print(json.dumps({"samples": counts, "commands": sorted(commands),
                      "base_displacement_m": displacement, "final_base_height_m": round(last[2], 4),
                      "lwrcl": status}, indent=2))


if __name__ == "__main__":
    main()
