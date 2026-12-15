"""Closed loop test on a private router. No actuator publisher."""
import subprocess
import sys
import time

import rclpy
from geometry_msgs.msg import Point, Twist
from nav_msgs.msg import Odometry


def main(binary):
    rclpy.init()
    node = rclpy.create_node('policy_test')
    pose = node.create_publisher(Odometry, '/odom', 10)
    goal = node.create_publisher(Point, '/rl/goal', 10)
    outputs = []
    node.create_subscription(Twist, '/rl/cmd_vel', outputs.append, 10)
    msg = Odometry()
    msg.header.frame_id = 'odom'
    msg.child_frame_id = 'base_link'
    msg.pose.pose.orientation.w = 1.
    pos = msg.pose.pose.position
    app = subprocess.Popen([binary])
    try:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            msg.header.stamp = node.get_clock().now().to_msg()
            pose.publish(msg)
            goal.publish(Point(x=.2))
            rclpy.spin_once(node, timeout_sec=.07)
            if outputs:
                v = outputs[-1].linear
                assert max(abs(v.x), abs(v.y)) <= .080001
                pos.x += .05*v.x
                pos.y += .05*v.y
                if ((pos.x-.2)**2+pos.y**2)**.5 <= .05 and v.x == v.y == 0:
                    break
        else:
            raise AssertionError((pos, len(outputs)))
        for _ in range(6):
            goal.publish(Point(x=-.2))
            pose.publish(msg)
            rclpy.spin_once(node, timeout_sec=.1)
        assert outputs[-1].linear.x < 0
        outputs.clear()
        for _ in range(10):
            rclpy.spin_once(node, timeout_sec=.1)
        assert len(outputs) >= 8 and outputs[-1] == Twist()
        print('Reached', pos, 'and stopped on missing odometry')
    finally:
        app.terminate()
        app.wait(timeout=3)
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main(sys.argv[1])
