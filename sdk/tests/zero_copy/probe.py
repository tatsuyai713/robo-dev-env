"""rmw_zenoh_cpp receiver. usage: probe.py TOPIC SECONDS PATTERN"""
import sys
import time

import rclpy
from sensor_msgs.msg import Image

topic, seconds = sys.argv[1], float(sys.argv[2])
with open(sys.argv[3], 'rb') as source:
    pattern = source.read()
SIZE = 1280*720*3//2
rclpy.init()
node = rclpy.create_node('probe_py')
got = bad = lost = 0
last = -1
latency = []


def receive(msg):
    global got, bad, lost, last
    now = time.time_ns()
    seq = int(msg.header.frame_id)
    got += 1
    lost += seq-last-1
    last = seq
    latency.append((now-msg.header.stamp.sec*10**9-msg.header.stamp.nanosec)//1000)
    bad += msg.encoding != 'nv12' or bytes(msg.data) != pattern[seq % 256:seq % 256+SIZE]


node.create_subscription(Image, topic, receive, 5)
end = time.monotonic()+seconds
info, nodes = [], []
while time.monotonic() < end:
    rclpy.spin_once(node, timeout_sec=.1)
    if got and not info:
        info = node.get_publishers_info_by_topic(topic)
        nodes = [n for n in node.get_node_names_and_namespaces() if n[0] == 'probe_pub']
with open('/proc/self/maps') as maps:
    pools = sum('.zenoh' in line for line in maps)
latency.sort()
graph = [(i.node_namespace, i.node_name, i.topic_type, i.qos_profile.depth) for i in info]
print(f'rclpy got={got} bad={bad} lost={lost} mapped_segments={pools}',
      f'latency_us={latency[len(latency)//2] if latency else -1} graph={graph} nodes={nodes}', flush=True)
rclpy.shutdown()
