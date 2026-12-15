"""Short, bounded demonstration on the dedicated container SIM graph."""
import time
import math
import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


def main():
    rclpy.init()
    node = rclpy.create_node('first_drive', namespace='/sim')
    publisher = node.create_publisher(Twist, 'cmd_vel', 1)
    positions = []
    sub = node.create_subscription(Odometry, 'odom', lambda m: positions.append(
        (m.pose.pose.position.x, m.pose.pose.position.y)), 10)
    try:
        deadline = time.monotonic() + 18
        while not positions or not publisher.get_subscription_count():
            if time.monotonic() > deadline:
                raise RuntimeError('SIM /sim/odom or /sim/cmd_vel unavailable')
            rclpy.spin_once(node, timeout_sec=.1)
        start = time.monotonic()
        # Let the viewer connect, then drive forward, stop and pause.
        for n in range(160):
            msg = Twist()
            if 60 <= n < 120:
                msg.linear.x = .06
            publisher.publish(msg)
            end = start + (n+1)*.05
            while time.monotonic() < end:
                rclpy.spin_once(node, timeout_sec=max(0,end-time.monotonic()))
        distance = math.dist(positions[-1], positions[0])
        print(f'S1 SIM 変位 {distance:.3f} m、位置データ {len(positions)} 件')
        if distance < .05:
            raise RuntimeError('Check simulated wheel speeds and odometry')
    finally:
        publisher.publish(Twist())
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
