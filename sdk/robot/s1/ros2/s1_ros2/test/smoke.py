"""Exercise the installed ROS graph on a unique, simulation-only namespace."""
import os
import signal
import subprocess
import time
import uuid
import rclpy
from ffmpeg_image_transport_msgs.msg import FFMPEGPacket
from geometry_msgs.msg import Twist
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus
from std_msgs.msg import UInt32, String
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Image, Imu, JointState, BatteryState, Joy
from robomaster_msgs.msg import ChassisStatus, WheelSpeeds, H264Packet, LEDEffect
from std_msgs.msg import ColorRGBA
from visualization_msgs.msg import MarkerArray
from tf2_msgs.msg import TFMessage


def check(node, ns):
    last = {}
    frames = set()
    topics = [('diagnostics',DiagnosticArray), ('sdk/watchdog', DiagnosticArray),
                     ('sdk/raw',String), ('sdk/wheels',JointState), ('sdk/wheel_speeds',WheelSpeeds),
                     ('sdk/buttons',Joy), ('sdk/chassis',ChassisStatus), ('sdk/chassis_flags',UInt32),
                     ('odom', Odometry), ('imu', Imu), ('joint_states', JointState),
                     ('battery', BatteryState), ('sim/markers', MarkerArray),
                     ('camera/image_color/ffmpeg', FFMPEGPacket), ('camera/image_color', Image), ('camera/image_h264', H264Packet)]
    for key, cls in topics:
        node.create_subscription(cls, key, lambda m, k=key: last.update({k:m}), 5)
    node.create_subscription(TFMessage, '/tf',
        lambda m: frames.update(t.child_frame_id for t in m.transforms), 10)
    vel = node.create_publisher(Twist, 'cmd_vel', 1)
    wheels = node.create_publisher(WheelSpeeds, 'cmd_wheels', 1)
    effect = node.create_publisher(LEDEffect, 'leds/effect', 1)
    led = node.create_publisher(ColorRGBA, 'leds/color', 1)

    def wait(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=.02)

    for _ in range(100):
        wait(.1)
        if len(last) == len(topics) and ns+'/front_left_wheel_link' in frames:
            break
    assert len(last) == len(topics), list(last)
    assert len([f for f in frames if f.startswith(ns+'/')]) >= 7, frames
    assert last['sdk/buttons'].buttons[264] == 0
    assert last['sdk/chassis'].is_static and last['sdk/chassis_flags'].data == 1
    assert last['sdk/watchdog'].status[0].level == DiagnosticStatus.OK
    assert last['sdk/wheels'].name[0] == 'front_left_wheel_joint'
    assert last['odom'].header.frame_id == ns+'/odom'
    assert last['camera/image_color'].width == 640
    assert last['camera/image_color/ffmpeg'].encoding.startswith('h264;')
    assert len(last['camera/image_color'].data) == 640 * 360 * 3
    led.publish(ColorRGBA(g=1.))
    cmd = Twist()
    cmd.linear.x = .1
    for pub, msg in [(vel,cmd), (wheels,WheelSpeeds(front_left=.1,front_right=.1,
                                                    rear_left=.1,rear_right=.1))]:
        x = last['odom'].pose.pose.position.x
        for _ in range(8):
            pub.publish(msg)
            wait(.05)
        wait(.45)
        assert last['odom'].pose.pose.position.x - x > .02
        assert abs(last['odom'].twist.twist.linear.x) < .001  # coast below 1 mm/s
    assert last['sdk/watchdog'].status[0].message == 'command_timeout'
    assert last['sdk/wheel_speeds'].front_left == 0.
    lights = last['sim/markers'].markers[4:]
    assert len(lights) == 20 and all(m.color.g == 1. for m in lights)
    assert all(m.type == m.MESH_RESOURCE and m.mesh_resource.endswith(".dae") for m in lights)
    for side in ('left','right'):
        assert sum(m.header.frame_id.endswith('gimbal_'+side+'_led_link') for m in lights)==8
    effect.publish(LEDEffect(mask=63, submask=255, effect=3, color=ColorRGBA(b=.5), t1=.25, t2=.25))
    wait(.1)
    phases = set()
    for _ in range(18):
        wait(.05)
        lights = last['sim/markers'].markers[4:]
        assert len({(m.action,m.color.r,m.color.g,m.color.b) for m in lights}) == 1
        phases.add(lights[0].action)
    assert phases == {0, 2}, phases
    print('PASS: ROS motion, wheels, watchdog, LED, telemetry, TF, RGB and H.264')


if __name__ == '__main__':
    ns = 'sim_' + uuid.uuid4().hex
    os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'
    launch = subprocess.Popen(['ros2','launch','s1_ros2','s1.launch.py','sim:=true',
                               'namespace:='+ns,'tf_prefix:='+ns], start_new_session=True)
    node = None
    try:
        rclpy.init()
        node = rclpy.create_node('smoke', namespace=ns)
        check(node, ns)
    finally:
        launch.send_signal(signal.SIGINT)
        launch.wait(timeout=15)
        if node:
            node.destroy_node()
        rclpy.try_shutdown()
