"""Receive S1 application telemetry and record the ROS 2 topics to MCAP."""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import signal
import socket
import subprocess
import time

import rclpy
from rclpy.signals import SignalHandlerOptions
from geometry_msgs.msg import Vector3, Vector3Stamped
from std_msgs.msg import Float64, Header, String, UInt64

TOPICS = {"state": String, "value": Float64, "seq": UInt64,
          "gyro": Vector3Stamped, "accel": Vector3Stamped}


def decode(packet):
    data = json.loads(packet.decode("utf-8"))
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("unknown schema")
    for key in ("seq", "mono_ns"):
        if type(data.get(key)) is not int or not 0 <= data[key] < 2**64:
            raise ValueError(key)
    def number(x):
        return type(x) in (int, float) and math.isfinite(x)
    if not number(data.get("value")):
        raise ValueError("metric")
    for name in ("gyro", "accel"):
        if name in data:
            vector = data[name]
            if not isinstance(vector, list) or len(vector) != 3 or not all(map(number, vector)):
                raise ValueError(name)
    return data


def observe(node, args):
    pub = {k: node.create_publisher(t, "/s1/" + k, 10) for k, t in TOPICS.items()}
    prefix = "s1-test-" if args.test else "s1-"
    folder = Path("/robo-dev-env/workspace/s1/results/recordings")
    folder.mkdir(parents=True, exist_ok=True)
    bag = folder / datetime.now().strftime(prefix + "%Y%m%d-%H%M%S-%f")
    count = rejected = 0
    sender = None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1" if args.test else "0.0.0.0", 17651))
        udp.settimeout(.5)
        recorder = subprocess.Popen(["ros2", "bag", "record", "-s", "mcap",
            "--storage-config-file", "config/mcap.yaml", "--disable-keyboard-controls",
            "--output", str(bag), "--topics", *(p.topic_name for p in pub.values())],
            start_new_session=True)
        try:
            deadline = time.monotonic() + 25
            while not all(any(i.node_name.startswith("rosbag2_recorder") for i in
                              node.get_subscriptions_info_by_topic(p.topic_name)) for p in pub.values()):
                if recorder.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("MCAP subscription failed")
                time.sleep(.1)
            print(f"Ready: {args.peer} -> UDP 17651 -> /s1/* -> {bag}", flush=True)
            if args.test:
                sender = subprocess.Popen(["artifacts/bin/s1/host/s1_node", "127.0.0.1", str(args.frames)])
            deadline = time.monotonic() + 12
            while not args.frames or count < args.frames:
                if recorder.poll() is not None:
                    raise RuntimeError("MCAP recorder exited")
                if args.test and time.monotonic() > deadline:
                    raise TimeoutError("S1 loopback")
                try:
                    packet, (ip, _) = udp.recvfrom(4097)
                except socket.timeout:
                    continue
                if ip != args.peer or len(packet) > 4096:
                    rejected += 1
                    continue
                try:
                    data = decode(packet)
                except (ValueError, RecursionError, OverflowError):
                    rejected += 1
                    continue
                stamp = node.get_clock().now().to_msg()
                pub["state"].publish(String(data=packet.decode()))
                pub["seq"].publish(UInt64(data=data["seq"]))
                pub["value"].publish(Float64(data=float(data["value"])))
                for key in ("gyro", "accel"):
                    if key in data:
                        x, y, z = map(float, data[key])
                        pub[key].publish(Vector3Stamped(header=Header(stamp=stamp, frame_id="s1_android"),
                                                       vector=Vector3(x=x, y=y, z=z)))
                count += 1
                if count == 1 or count % 20 == 0:
                    print(f"Received {count}, rejected {rejected}, seq={data['seq']} value={data['value']}", flush=True)
            time.sleep(.35)
        except KeyboardInterrupt:
            pass
        finally:
            if sender and sender.poll() is None:
                sender.terminate()
                sender.wait()
            if recorder.poll() is None:
                recorder.send_signal(signal.SIGINT)
                try:
                    recorder.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    recorder.kill()
                    recorder.wait()
                    raise
        if recorder.returncode:
            raise RuntimeError(f"MCAP recorder returned {recorder.returncode}")
    if args.test:
        import rosbag2_py
        reader = rosbag2_py.SequentialReader()
        reader.open(rosbag2_py.StorageOptions(uri=str(bag), storage_id="mcap"),
                    rosbag2_py.ConverterOptions("", ""))
        totals = {"/s1/" + k: 0 for k in TOPICS}
        while reader.has_next():
            totals[reader.read_next()[0]] += 1
        print(totals)
        if any(totals["/s1/" + k] != args.frames for k in ("state", "value", "seq")):
            raise RuntimeError("Incomplete S1 MCAP")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--peer", default="127.0.0.1")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--frames", type=int, default=0)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node("s1_observer")
    try:
        observe(node, args)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
