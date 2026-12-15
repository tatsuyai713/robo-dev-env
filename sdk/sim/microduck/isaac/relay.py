"""Relay Isaac Sim telemetry into ROS 2 and write the same messages to MCAP."""
import argparse
import json
from pathlib import Path
import time

from geometry_msgs.msg import Point, Pose, PoseStamped, Quaternion, Vector3
import rclpy
from rclpy.serialization import serialize_message
from rosbag2_py import ConverterOptions, SequentialWriter, StorageOptions, TopicMetadata
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import JointState
from std_msgs.msg import ColorRGBA, Float64MultiArray, Header
from visualization_msgs.msg import Marker, MarkerArray


def messages(sample):
    ns = sample["time_ns"]
    seconds, nanos = divmod(ns, 1_000_000_000)
    header = Header(frame_id="world")
    header.stamp.sec = seconds
    header.stamp.nanosec = nanos
    w, x, y, z = sample["quat_wxyz"]
    yield "clock", Clock(clock=header.stamp)
    yield "joint_states", JointState(
        header=header, name=sample["names"], position=sample["position"], velocity=sample["velocity"],
    )
    yield "joint_targets", Float64MultiArray(data=sample["target"])
    yield "base_pose", PoseStamped(header=header, pose=Pose(
        position=Point(x=sample["base"][0], y=sample["base"][1], z=sample["base"][2]),
        orientation=Quaternion(x=x, y=y, z=z, w=w),
    ))
    if sample["links"]:
        markers = [Marker(
            header=header, ns="isaac_links", id=index, type=Marker.SPHERE,
            pose=Pose(position=Point(x=xyz[0], y=xyz[1], z=xyz[2]), orientation=Quaternion(w=1.0)),
            scale=Vector3(x=0.025, y=0.025, z=0.025), color=ColorRGBA(r=0.1, g=0.65, b=0.95, a=1.0),
        ) for index, xyz in enumerate(sample["links"])]
        yield "links", MarkerArray(markers=markers)


def read_trace(trace, finished):
    while not trace.is_file():
        if finished.exists():
            return
        time.sleep(0.02)
    with trace.open() as stream:
        while True:
            offset = stream.tell()
            line = stream.readline()
            if line.endswith("\n"):
                yield json.loads(line)
            elif finished.exists():
                if line:
                    raise RuntimeError("Isaac trace ended with an incomplete sample")
                return
            else:
                stream.seek(offset)
                time.sleep(0.01)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    topic_types = {
        "clock": (Clock, "rosgraph_msgs/msg/Clock"),
        "joint_states": (JointState, "sensor_msgs/msg/JointState"),
        "joint_targets": (Float64MultiArray, "std_msgs/msg/Float64MultiArray"),
        "base_pose": (PoseStamped, "geometry_msgs/msg/PoseStamped"),
        "links": (MarkerArray, "visualization_msgs/msg/MarkerArray"),
    }
    rclpy.init()
    node = rclpy.create_node("microduck_isaac_relay", namespace="/sim")
    topics = {key: node.resolve_topic_name("microduck/" + ("model" if key == "links" else key))
              for key in topic_types}
    writer = SequentialWriter()
    count = 0
    try:
        writer.open(StorageOptions(uri=str(args.directory / "mcap"), storage_id="mcap"),
                    ConverterOptions("cdr", "cdr"))
        publishers = {}
        for key, (message_type, name) in topic_types.items():
            writer.create_topic(TopicMetadata(id=0, name=topics[key], type=name, serialization_format="cdr"))
            publishers[key] = node.create_publisher(message_type, topics[key], 10)
        for sample in read_trace(args.directory / "trace.jsonl", args.directory / ".finished"):
            if sample["step"] != count + 1:
                raise RuntimeError("Isaac trace lost a simulation step")
            for key, message in messages(sample):
                publishers[key].publish(message)
                writer.write(topics[key], serialize_message(message), sample["time_ns"])
            count += 1
        if count == 0:
            raise RuntimeError("Isaac Sim produced no Microduck samples")
        print(f"Recorded {count} Isaac Microduck steps in {args.directory / 'mcap'}")
    finally:
        writer.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
