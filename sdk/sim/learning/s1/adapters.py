"""Bridge SIM topics whose ROS types the native LWRCL image lacks, as JSON strings on s1/io/NAME."""
import json
import sys

import rclpy
from rclpy.node import Node

from sil import attach_adapter


def main():
    rclpy.init(args=['--ros-args', '-r', '__ns:=/sim'])
    node = Node('s1_io_adapters')
    for adapter in json.loads(sys.argv[1]).values():
        attach_adapter(node, *adapter)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
