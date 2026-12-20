"""Exercise the installed ROS graph on a unique, simulation-only namespace."""
import os
from collections import deque
import signal
import subprocess
import json
import time
import uuid
import av
import rclpy
from foxglove_msgs.msg import CompressedVideo
from ffmpeg_image_transport_msgs.msg import FFMPEGPacket
from geometry_msgs.msg import Twist
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus
from std_msgs.msg import Float64MultiArray, Int16MultiArray, UInt32, String
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Image, Imu, JointState, BatteryState, Joy
from robomaster_msgs.msg import ChassisStatus, WheelSpeeds, GimbalCommand, H264Packet, LEDEffect
from std_msgs.msg import ColorRGBA
from visualization_msgs.msg import MarkerArray
from tf2_msgs.msg import TFMessage
from s1_ros2.sim_camera import camera_mode


def check_camera(node, ns, wait):
    """Same types as the robot. The decoder subscribes only while its output is used."""
    width, height, fps = camera_mode()
    packets = 'camera/image_color/ffmpeg'
    wait(.5)
    assert not node.count_subscribers(packets), 'decoder runs without a subscriber'
    # Only compressed frames need history. Raw and decoded frames total 4 MiB per pair.
    received = {'image_color': [], 'image_raw': deque(maxlen=1), 'image_decoded': deque(maxlen=1)}
    subs = [node.create_subscription(cls, 'camera/'+key, lambda msg, k=key: received[k].append(msg), 10) for key, cls in
            (('image_color', CompressedVideo), ('image_raw', Image), ('image_decoded', Image))]
    for _ in range(100):
        wait(.1)
        if len(received['image_color']) >= 45 and all(received.values()):
            break
    assert len(received['image_color']) >= 45 and all(received.values()), {k:len(v) for k,v in received.items()}
    assert node.count_subscribers(packets) == 1
    types = dict(node.get_topic_names_and_types())
    assert types[f'/{ns}/camera/image_color'] == ['foxglove_msgs/msg/CompressedVideo'], types
    decoder = av.CodecContext.create('h264', 'r')
    started = False
    for msg in received['image_color']:
        data = bytes(msg.data)
        assert msg.format == 'h264' and msg.frame_id == ns+'/camera_optical_link'
        assert data.startswith(b'\0\0\0\1')
        started = started or b'\0\0\1\x67' in data  # SPS of the first IDR.
        if started:
            frame, = decoder.decode(av.Packet(data))
            assert (frame.width, frame.height) == (width, height)
    assert started
    stamps = [m.timestamp.sec + m.timestamp.nanosec*1e-9 for m in received['image_color'][10:]]
    gaps = [b-a for a, b in zip(stamps, stamps[1:])]
    rate = len(gaps)/sum(gaps)
    assert .85*fps < rate < 1.15*fps, f'camera rate {rate:.1f}'
    # Evenly spaced like the robot's sensor, not locked to the 50 Hz physics.
    assert sum(abs(gap*fps-1) < .02 for gap in gaps) >= .8*len(gaps), gaps
    raw = received['image_raw'][-1]
    assert (raw.encoding, raw.width, raw.height, raw.step) == ('nv12', width, height, width)
    assert len(raw.data) == width*height*3//2
    pixels = received['image_decoded'][-1]
    assert (pixels.encoding, pixels.width, len(pixels.data)) == ('bgr8', width, width*height*3)
    for sub in subs:
        node.destroy_subscription(sub)
    wait(1)
    assert not node.count_subscribers(packets), 'decoder kept its subscription'


def check(node, ns):
    last = {}
    frames = set()
    topics = [('diagnostics',DiagnosticArray), ('sdk/watchdog', DiagnosticArray),
                     ('sdk/raw',String), ('sdk/inputs',String), ('sdk/wheels',JointState), ('sdk/wheel_speeds',WheelSpeeds),
                     ('sdk/buttons',Joy), ('sdk/chassis',ChassisStatus), ('sdk/chassis_flags',UInt32),
                     ('odom', Odometry), ('imu', Imu), ('joint_states', JointState),
                     ('battery', BatteryState), ('markers', MarkerArray),
                     ('camera/image_color/ffmpeg', FFMPEGPacket), ('camera/image_h264', H264Packet),
                     ('sim/state', String), ('sdk/system', String), ('sdk/services', String),
                     ('audio', Int16MultiArray)]
    acks = []
    node.create_subscription(String, 'sdk/ack', lambda m: acks.append(json.loads(m.data)), 10)

    def wait(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=.02)

    check_camera(node, ns, wait)
    for key, cls in topics:
        node.create_subscription(cls, key, lambda m, k=key: last.update({k:m}), 5)
    node.create_subscription(TFMessage, 'tf',
        lambda m: frames.update(t.child_frame_id for t in m.transforms), 10)
    vel = node.create_publisher(Twist, 'cmd_vel', 1)
    wheels = node.create_publisher(WheelSpeeds, 'cmd_wheels', 1)
    effect = node.create_publisher(LEDEffect, 'leds/effect', 1)
    rates = node.create_publisher(Float64MultiArray, 'sdk/cmd_wheels', 1)
    led = node.create_publisher(ColorRGBA, 'leds/color', 1)
    turret = node.create_publisher(GimbalCommand, 'cmd_gimbal', 1)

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
    assert last['joint_states'].name == last['sdk/wheels'].name+['gimbal_joint', 'blaster_joint']
    assert len(last['audio'].data) == 960
    state = json.loads(last['sim/state'].data)
    assert state['camera'] is None and state['robot']['battery']['percent'] == 100
    assert json.loads(last['sdk/inputs'].data)['comip-gpio-keys']['value']['264'] is False
    assert last['camera/image_color/ffmpeg'].encoding.startswith('h264;')
    led.publish(ColorRGBA(g=1.))
    cmd = Twist()
    cmd.linear.x = .1
    for pub, msg in [(vel,cmd), (wheels,WheelSpeeds(front_left=.1,front_right=.1,
                                                    rear_left=.1,rear_right=.1)),
                     (rates,Float64MultiArray(data=[2.]*4))]:
        x = last['odom'].pose.pose.position.x
        for _ in range(12):
            pub.publish(msg)
            wait(.05)
        wait(.7)
        assert last['odom'].pose.pose.position.x - x > .02
        assert abs(last['odom'].twist.twist.linear.x) < .001  # coast below 1 mm/s
    assert last['sdk/watchdog'].status[0].message == 'command_timeout'
    assert last['sdk/wheel_speeds'].front_left == 0.
    assert all(set(a) in ({'backend', 'applied', 'status', 'error'}, {'led_status'}) for a in acks), acks
    assert sum(bool(a.get('applied')) for a in acks) >= 6, acks
    assert any(a.get('led_status') == 0 for a in acks)
    rates.publish(Float64MultiArray(data=[2.]*4))
    wait(.15)
    assert any(last['sdk/wheels'].velocity)
    acks.clear()
    rates.publish(Float64MultiArray(data=[5.,0.,0.,0.]))  # Out of range: a stop.
    wait(.15)
    assert acks and acks[0]['applied'], acks
    acks.clear()
    for _ in range(10):  # rad/s, left and down.
        turret.publish(GimbalCommand(yaw_speed=.5, pitch_speed=.2))
        wait(.05)
    yaw, pitch = last['joint_states'].position[4:]
    assert yaw > .1 and pitch > .04 and abs(last['joint_states'].velocity[4]-.5) < .1, last['joint_states']
    assert any(a.get('enabled') and a['applied'] for a in acks), acks
    wait(.7)
    assert abs(last['joint_states'].velocity[4]) < .02  # 300 ms after the last command.
    lights = [m for m in last['markers'].markers if m.type == m.MESH_RESOURCE]
    assert len(lights) == 20 and all(m.color.g == 1. for m in lights)
    assert all(m.type == m.MESH_RESOURCE and m.mesh_resource.endswith(".dae") for m in lights)
    for side in ('left','right'):
        assert sum(m.header.frame_id.endswith('gimbal_'+side+'_led_link') for m in lights)==8
    effect.publish(LEDEffect(mask=63, submask=255, effect=3, color=ColorRGBA(b=.5), t1=.25, t2=.25))
    wait(.1)
    phases = set()
    for _ in range(18):
        wait(.05)
        lights = [m for m in last['markers'].markers if m.type == m.MESH_RESOURCE]
        assert len({(m.action,m.color.r,m.color.g,m.color.b) for m in lights}) == 1
        phases.add(lights[0].action)
    assert phases == {0, 2}, phases
    print('PASS: ROS motion, wheels, watchdog, LED, telemetry, TF, H.264, NV12 and decoded video')


if __name__ == '__main__':
    ns = 'sim_' + uuid.uuid4().hex
    os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'
    os.environ['S1_SIM_LENS'] = 'pinhole'  # Independent of the selected robot's calibration.
    launch = subprocess.Popen(['ros2','launch','s1_ros2','s1.launch.py','sim:=true',
                               'namespace:='+ns], start_new_session=True)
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
