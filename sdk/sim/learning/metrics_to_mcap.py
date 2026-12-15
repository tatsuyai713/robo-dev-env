"""Write Isaac Lab scalar telemetry to a ROS 2 MCAP without a live graph."""
import argparse
import json
from pathlib import Path

from rclpy.serialization import serialize_message
from rosbag2_py import ConverterOptions, SequentialWriter, StorageOptions, TopicMetadata
from std_msgs.msg import String


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path)
    parser.add_argument("bag", type=Path)
    args = parser.parse_args()
    topic = "/learning/isaac/scalar"
    with args.metrics.open() as source:
        first = source.readline()
        if not first:
            parser.error("Empty metrics file")
        source.seek(0)
        writer = SequentialWriter()
        writer.open(StorageOptions(uri=str(args.bag), storage_id="mcap"), ConverterOptions("cdr", "cdr"))
        try:
            writer.create_topic(TopicMetadata(id=0, name=topic, type="std_msgs/msg/String", serialization_format="cdr"))
            for line in source:
                event = json.loads(line)
                message = String(data=json.dumps(event, allow_nan=False))
                writer.write(topic, serialize_message(message), event["wall_time_ns"])
        finally:
            writer.close()


if __name__ == "__main__":
    main()
