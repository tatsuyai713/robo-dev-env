"""Verify that each SIL step produced one sample on the three required channels."""
import argparse
import json

from rclpy.serialization import deserialize_message
from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
from std_msgs.msg import String


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bag")
    args = parser.parse_args()
    reader = SequentialReader()
    reader.open(StorageOptions(uri=args.bag, storage_id="mcap"), ConverterOptions("cdr", "cdr"))
    counts = {"/sil/step": 0, "/sil/clock": 0, "/sil/joint_states": 0}
    planned = None
    while reader.has_next():
        topic, data, _ = reader.read_next()
        if topic not in counts:
            continue
        counts[topic] += 1
        if topic == "/sil/step":
            sample = json.loads(deserialize_message(data, String).data)
            if planned is None:
                planned = sample["planned_steps"]
            if sample["step"] != counts[topic] or sample["planned_steps"] != planned:
                raise SystemExit(f"Missing or out-of-order SIL sample at step {counts[topic]}")
    if planned is None or any(count != planned for count in counts.values()):
        raise SystemExit(f"Incomplete SIL recording: expected {planned} samples per channel, got {counts}")
    print(f"Verified {planned} SIL samples per required channel.")


if __name__ == "__main__":
    main()
