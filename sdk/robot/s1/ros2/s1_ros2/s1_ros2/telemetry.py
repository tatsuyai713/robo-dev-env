"""ROS 2 views of S1 Zenoh telemetry, following robomaster_ros conventions."""

import os
from math import remainder, cos, isfinite, radians, sin, tau

from geometry_msgs.msg import Quaternion, TransformStamped
from nav_msgs.msg import Odometry
from robomaster_msgs.msg import ChassisStatus, WheelSpeeds
from std_msgs.msg import UInt32
from .commands import RADIUS
from sensor_msgs.msg import BatteryState, Imu, JointState, Joy
from tf2_ros import TransformBroadcaster


def _vector(value, length):
    return (isinstance(value, (list, tuple)) and len(value) == length
            and all(type(v) in (float, int) and isfinite(v) for v in value))


def _orientation(yaw, pitch, roll):
    # Convert forward/right/down to ROS forward/left/up.
    y, p, r = -radians(yaw)/2, -radians(pitch)/2, radians(roll)/2
    cy, cp, cr = cos(y), cos(p), cos(r)
    sy, sp, sr = sin(y), sin(p), sin(r)
    return Quaternion(x=sr*cp*cy-cr*sp*sy, y=cr*sp*cy+sr*cp*sy,
                      z=cr*cp*sy-sr*sp*cy, w=cr*cp*cy+sr*sp*sy)


class Telemetry:
    def __init__(self, node):
        self.base = node.tf_frame('base_link')
        self.world = node.tf_frame('odom')
        self.wheel_names = [f'{name}_wheel_joint' for name in
                            ('front_right', 'front_left', 'rear_left', 'rear_right')]
        self.camera_names = [name for name in
                             ('gimbal_joint', 'blaster_joint')]
        self.tf = TransformBroadcaster(node)
        self.imu = node.create_publisher(Imu, 'imu', 1)
        self.odom = node.create_publisher(Odometry, 'odom', 1)
        self.state = node.create_publisher(ChassisStatus, 'state', 1)
        self.battery = node.create_publisher(BatteryState, 'battery', 1)
        self.joints = [node.create_publisher(JointState, topic, 10)
                       for topic in ('joint_states', 'joint_states_p')]
        self.chassis = node.create_publisher(ChassisStatus, 'sdk/chassis', 10)
        self.flags = node.create_publisher(UInt32, 'sdk/chassis_flags', 10)
        self.wheels = node.create_publisher(JointState, 'sdk/wheels', 10)
        self.speeds = node.create_publisher(WheelSpeeds, 'sdk/wheel_speeds', 10)
        self.keys = node.create_publisher(Joy, 'sdk/buttons', 10)
        self._motion_ns = None
        self._wheel_ns = None
        self._raised = os.getenv('S1_SHUTTLE_WHEEL_ODOM') == '1'
        self._origin = None
        self._wheel_angle = None
        self._absolute = False

    def buttons(self, inputs, stamp):
        """Index by Linux EV_KEY code. Unknown slots are distinct from released."""
        gpio = inputs.get('comip-gpio-keys') if isinstance(inputs, dict) else None
        if not isinstance(gpio, dict):
            return 'missing_gpio'
        values = gpio.get('value')
        if not isinstance(values,dict) or not values:
            return str(gpio.get('reason') or 'missing_gpio')
        if not all(isinstance(k,str) and k.isascii() and k.isdecimal() and len(k)<=3 and
                   int(k)<=767 and str(int(k))==k and type(v) is bool for k,v in values.items()):
            return 'invalid_gpio'
        levels = [-1] * (max(map(int,values))+1)
        for code, pressed in values.items():
            levels[int(code)] = int(pressed)
        msg = Joy(buttons=levels)
        msg.header.stamp, msg.header.frame_id = stamp, self.base
        self.keys.publish(msg)
        return None

    def _publish_wheels(self, stamp, position, velocity):
        # JointState follows the bundled URDF, then present FL/FR/RL/RR to SDK users.
        self._publish_joint(stamp, self.wheel_names, position, velocity)
        order = (1,0,2,3)
        msg = JointState(name=[self.wheel_names[i] for i in order],
                         position=[position[i] for i in order],velocity=[velocity[i] for i in order])
        msg.header.stamp, msg.header.frame_id = stamp, self.base
        self.wheels.publish(msg)
        self.speeds.publish(WheelSpeeds(front_left=velocity[1]*RADIUS, front_right=velocity[0]*RADIUS,
                                       rear_left=velocity[2]*RADIUS, rear_right=velocity[3]*RADIUS))

    def _publish_joint(self, stamp, names, position, velocity=()):
        joint = JointState(name=names, position=position, velocity=list(velocity))
        joint.header.stamp = stamp
        for pub in self.joints:
            pub.publish(joint)

    def _wheel_frame(self, stamp, ns, angles, rates, *, absolute=True):
        # Both topics carry the same acquisition timestamp. Deliver each frame
        # once and keep a continuous joint angle through 0/32767 rollover.
        if ns is not None and self._wheel_ns is not None and ns <= self._wheel_ns:
            return
        if self._absolute and not absolute:
            return
        if self._wheel_angle is not None and self._absolute == absolute:
            angles = [old + remainder(new-old, tau) for new,old in zip(angles,self._wheel_angle)]
        self._wheel_angle, self._wheel_ns, self._absolute = angles, ns, absolute
        if self._raised:
            self._travel = sum(angles)*RADIUS/4
            self._speed = sum(rates)*RADIUS/4
            if self._origin is None:
                self._origin = self._travel
        self._publish_wheels(stamp,angles,rates)

    def _encoder_fallback(self, data, stamp, ns):
        # New encoder frames include the same ESC angles as sensors/motion,
        # in user order. Never feed resettable relative counts into an
        # absolute JointState stream, even after delayed motion packets.
        rates = data.get('rad_s')
        modulus = data.get('modulus')
        if (data.get('order') != ['FL', 'FR', 'RL', 'RR'] or not _vector(rates, 4)
                or type(modulus) is not int or modulus <= 0):
            return
        order = (1, 0, 2, 3)
        raw = data.get('angle_raw')
        if raw is not None:
            if not _vector(raw,4) or not all(0 <= x < modulus for x in raw):
                return
            counts = [x*sign for x,sign in zip(raw,(-1,1,-1,1))]
        else:
            counts = data.get('relative_counts')
            if not _vector(counts,4) or self._motion_ns is not None:
                return
        self._wheel_frame(stamp, ns, [counts[i]*tau/modulus for i in order],
                          [float(rates[i]) for i in order], absolute=raw is not None)

    def _motion(self, data, stamp, publish_odom):
        pos, vel = data.get('position_raw'), data.get('velocity_raw')
        euler = data.get('yaw_pitch_roll_raw')
        raw = data.get('imu') or {}
        acceleration, gyro = raw.get('accel_raw'), raw.get('gyro_raw')
        if not all(_vector(x, 3) for x in (euler, acceleration, gyro)):
            return
        imu = Imu()
        imu.header.stamp, imu.header.frame_id = stamp, self.base
        imu.orientation = _orientation(*euler)
        for i, (axis, sign) in enumerate(zip('xyz', (1., -1., -1.))):
            setattr(imu.linear_acceleration, axis, sign*acceleration[i]*9.81)
            setattr(imu.angular_velocity, axis, sign*gyro[i])
            imu.linear_acceleration_covariance[i*4] = 0.1**2
            imu.angular_velocity_covariance[i*4] = (0.03 if i == 2 else 0.01)**2
        self.imu.publish(imu)
        if not _vector(pos, 3) or not _vector(vel, 6):
            return
        odom = Odometry()
        odom.header.stamp, odom.header.frame_id = stamp, self.world
        odom.child_frame_id = self.base
        odom.pose.pose.position.x = float(pos[0])
        odom.pose.pose.position.y = -float(pos[1])
        odom.pose.pose.orientation = imu.orientation
        odom.twist.twist.angular = imu.angular_velocity
        odom.twist.twist.linear.x = float(vel[3])
        odom.twist.twist.linear.y = -float(vel[4])
        for i, error in enumerate((0.005, 0.005, 0., 0.01, 0.01, 0.03)):
            odom.twist.covariance[7*i] = odom.pose.covariance[7*i] = error**2
        if self._raised:
            # Straight raised-wheel test only. Raw chassis pose stays in /sdk/raw.
            if self._origin is None:
                return
            odom.pose.pose.position.x = self._travel - self._origin
            odom.pose.pose.position.y = 0.
            odom.twist.twist.linear.x = self._speed
            odom.twist.twist.linear.y = 0.
        if publish_odom:
            self.odom.publish(odom)
        tf = TransformStamped(header=odom.header, child_frame_id=self.base)
        tf.transform.translation.x = odom.pose.pose.position.x
        tf.transform.translation.y = odom.pose.pose.position.y
        tf.transform.rotation = imu.orientation
        self.tf.sendTransform(tf)

    def _power(self, data, stamp):
        fields = [data.get(k) for k in ('voltage_raw', 'current_raw', 'temp_raw', 'percent')]
        if not _vector(fields, 4) or fields[0] <= 0 or not 0 <= fields[3] <= 100:
            return
        voltage, current, temperature, percent = fields
        msg = BatteryState(voltage=voltage/1000., current=current/1000.,
                           temperature=temperature/10., percentage=percent/100.,
                           present=True, charge=-1., capacity=-1., design_capacity=2.4,
                           power_supply_technology=BatteryState.POWER_SUPPLY_TECHNOLOGY_LION,
                           power_supply_status=BatteryState.POWER_SUPPLY_STATUS_DISCHARGING)
        msg.header.stamp = stamp
        self.battery.publish(msg)

    def handle(self, key: str, msg: dict, stamp, *, publish_odom=True):
        data = msg.get('value')
        if not isinstance(data, dict):
            return
        ns = msg.get('mono_ns')
        if key == 'sensors/encoders':
            self._encoder_fallback(data, stamp, ns)
            return
        if key != 'sensors/motion':
            return
        camera = data.get('gimbal_deg') or {}
        angles = [camera.get('yaw'), camera.get('pitch')]
        if _vector(angles, 2):
            self._publish_joint(stamp, self.camera_names, [-radians(v) for v in angles])
        if not data.get('chassis_valid', True):
            return
        self._power(data.get('battery') or {}, stamp)
        status = data.get('status_raw')
        if type(status) is int and 0 <= status <= 0xffffffff:
            names = ('is_static', 'up_hill', 'down_hill', 'on_slope', 'is_pick_up',
                     'slip', 'impact_x', 'impact_y', 'impact_z', 'roll_over', 'hill')
            state = ChassisStatus(**{k: bool(status & (1 << i)) for i, k in enumerate(names)})
            state.header.stamp, state.header.frame_id = stamp, self.base
            self.state.publish(state)
            self.chassis.publish(state)
            self.flags.publish(UInt32(data=status))
        esc = data.get('esc') or {}
        angles, speeds = esc.get('angle_raw'), esc.get('speed_raw')
        if _vector(angles, 4) and _vector(speeds, 4):
            self._motion_ns = ns
            signs = (1, -1, -1, 1)
            self._wheel_frame(stamp, ns,
                                [v*f*tau/32768 for v, f in zip(angles, signs)],
                                [v*f*tau/60 for v, f in zip(speeds, signs)])
        self._motion(data, stamp, publish_odom)
