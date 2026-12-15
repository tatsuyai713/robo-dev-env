"""Generate an offline ROS 2 bag without opening a ROS graph."""
import math
from pathlib import Path
from xml.etree import ElementTree as ET

from builtin_interfaces.msg import Time
from geometry_msgs.msg import Point, Quaternion, TransformStamped, Twist, Vector3
from nav_msgs.msg import Odometry
from rclpy.serialization import serialize_message
import rosbag2_py as bag
from scipy.spatial.transform import Rotation
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32
from tf2_msgs.msg import TFMessage

from s1_ros2.model import description


def quaternion(rotation):
    x, y, z, w = rotation.as_quat()
    return Quaternion(x=x, y=y, z=z, w=w)


def frames():
    root = Path(__file__).resolve().parents[3] / 'robot/s1/ros2/robomaster_description'
    urdf = ET.fromstring(description(root / 'urdf/robomaster_s1.urdf.xacro', False))
    fixed, moving = [], {}
    for joint in urdf.findall('joint'):
        tf = TransformStamped()
        tf.header.frame_id = joint.find('parent').get('link')
        tf.child_frame_id = joint.find('child').get('link')
        origin = joint.find('origin')
        x, y, z = map(float, origin.get('xyz').split())
        tf.transform.translation = Vector3(x=x, y=y, z=z)
        rotation = Rotation.from_euler('xyz', list(map(float, origin.get('rpy').split())))
        if joint.get('type') == 'fixed':
            tf.transform.rotation = quaternion(rotation)
            fixed.append(tf)
        else:
            axis = list(map(float, joint.find('axis').get('xyz').split()))
            moving[joint.get('name')] = (tf, rotation, axis)
    return fixed, moving


def replay(theta, rollout, task, directory):
    fixed, moving = frames()
    writer = bag.SequentialWriter()
    writer.open(bag.StorageOptions(uri=str(directory), storage_id='mcap'),
                bag.ConverterOptions('cdr', 'cdr'))
    topics = {'/tf_static': TFMessage, '/tf': TFMessage, '/joint_states': JointState,
              '/odom': Odometry, '/rl/goal': Point, '/rl/cmd_vel': Twist, '/rl/distance': Float32}
    for i, (name, cls) in enumerate(topics.items()):
        msg = cls.__module__.split('.')[0] + '/msg/' + cls.__name__
        writer.create_topic(bag.TopicMetadata(id=i, name=name, type=msg, serialization_format='cdr'))

    def record(sim, sample, gx, gy, distance, vx, vy):
        ns = 10**9 + round(sim.elapsed * 1e9)
        stamp = Time(sec=ns//10**9, nanosec=ns%10**9)

        def emit(topic, obj):
            writer.write(topic, serialize_message(obj), ns)

        if fixed:
            for tf in fixed:
                tf.header.stamp = stamp
            emit('/tf_static', TFMessage(transforms=fixed))
            fixed.clear()
        odom = Odometry(child_frame_id='base_link')
        odom.header.stamp = stamp
        odom.header.frame_id = 'odom'
        odom.pose.pose.position = Point(x=sim.x, y=sim.y)
        odom.pose.pose.orientation = quaternion(Rotation.from_euler('z', sim.yaw))
        odom.twist.twist.linear = Vector3(x=vx, y=vy)
        emit('/odom', odom)
        base = TransformStamped(header=odom.header, child_frame_id='base_link')
        base.transform.translation = Vector3(x=sim.x, y=sim.y)
        base.transform.rotation = odom.pose.pose.orientation
        transforms = [base]
        joints = JointState()
        joints.header.stamp = stamp
        wheels = ('front_right', 'front_left', 'rear_left', 'rear_right')
        angles = {wheel+'_wheel_joint': sign*value*math.tau/32768 for wheel, sign, value in
                  zip(wheels, (1, -1, -1, 1), sample['esc']['angle_raw'])}
        for name, (tf, rotation, axis) in moving.items():
            angle = angles.get(name, 0.)
            joints.name.append(name)
            joints.position.append(angle)
            tf.header.stamp = stamp
            tf.transform.rotation = quaternion(rotation * Rotation.from_rotvec([a*angle for a in axis]))
            transforms.append(tf)
        emit('/joint_states', joints)
        emit('/tf', TFMessage(transforms=transforms))
        emit('/rl/goal', Point(x=gx, y=gy))
        emit('/rl/cmd_vel', odom.twist.twist)
        emit('/rl/distance', Float32(data=distance))

    try:
        print(rollout(theta, task, dt=0.1, callback=record))
    finally:
        writer.close()
