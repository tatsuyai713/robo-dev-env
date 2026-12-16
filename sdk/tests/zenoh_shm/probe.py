"""Publish or check patterned images. usage: probe.py pub|sub TOPIC SIZE SECONDS"""
import array
import os
import sys
import time

import rclpy
from sensor_msgs.msg import Image


def pattern(seq, size):
    return bytes([seq % 251]) * size


def mapped_pools():
    """Large Zenoh segments mapped by this process."""
    total = 0
    for line in open('/proc/self/maps'):
        if '/dev/shm/' in line:
            start, stop = (int(x, 16) for x in line.split()[0].split('-'))
            total += stop - start >= 8 << 20
    return total


role, topic, size, seconds = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
rclpy.init()
node = rclpy.create_node(f'shm_{role}_{os.getpid()}')
end = time.monotonic() + seconds
if role == 'pub':
    pub = node.create_publisher(Image, topic, 5)
    seq = 0
    while time.monotonic() < end:
        msg = Image(width=seq, data=array.array('B', pattern(seq, size)))
        msg.header.stamp = node.get_clock().now().to_msg()
        pub.publish(msg)
        seq += 1
        time.sleep(1/30)
    print(f'sent={seq} maps={mapped_pools()}')
else:
    got, bad, lost, last, lat = 0, 0, 0, None, []

    def receive(msg):
        global got, bad, lost, last
        now = node.get_clock().now().nanoseconds
        got += 1
        bad += bytes(msg.data) != pattern(msg.width, size)
        if last is not None:
            lost += msg.width - last - 1
        last = msg.width
        lat.append(now - msg.header.stamp.sec * 10**9 - msg.header.stamp.nanosec)

    topics = [topic] if '%' not in topic else [topic % i for i in range(int(sys.argv[5]))]
    if len(topics) == 1:
        node.create_subscription(Image, topic, receive, 5)
    else:
        # One receiver, many senders: exercises the locked-memory limit.
        heard = {}
        for name in topics:
            node.create_subscription(Image, name, lambda m, n=name: heard.update({n: heard.get(n, 0)+1}), 5)
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=.1)
    lat.sort()
    if len(topics) > 1:
        print(f'senders={len(heard)} min={min(heard.values(), default=0)} maps={mapped_pools()}')
    else:
        print(f'got={got} bad={bad} lost={lost} maps={mapped_pools()}',
              f'median_us={lat[len(lat)//2]//1000 if lat else -1}')
