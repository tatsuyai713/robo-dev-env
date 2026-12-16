"""SIM-only views of the simulated chassis, following robomaster_ros conventions.

The topics shared with the robot (imu, odom, joint_states, ...) come from s1_onboard.
"""
from math import tau

from robomaster_msgs.msg import ChassisStatus, WheelSpeeds
from sensor_msgs.msg import Joy
from .commands import RADIUS


class Telemetry:
    def __init__(self, node):
        self.base = node.tf_frame('base_link')
        self.state = node.create_publisher(ChassisStatus, 'state', 1)
        self.chassis = node.create_publisher(ChassisStatus, 'sdk/chassis', 10)
        self.speeds = node.create_publisher(WheelSpeeds, 'sdk/wheel_speeds', 10)
        self.keys = node.create_publisher(Joy, 'sdk/buttons', 10)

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

    def motion(self, value, stamp):
        status = value['status_raw']
        names = ('is_static', 'up_hill', 'down_hill', 'on_slope', 'is_pick_up',
                 'slip', 'impact_x', 'impact_y', 'impact_z', 'roll_over', 'hill')
        state = ChassisStatus(**{k: bool(status & (1 << i)) for i, k in enumerate(names)})
        state.header.stamp, state.header.frame_id = stamp, self.base
        self.state.publish(state)
        self.chassis.publish(state)
        fr, fl, rl, rr = (v*tau/60*RADIUS for v in value['esc']['speed_raw'])
        self.speeds.publish(WheelSpeeds(front_left=-fl, front_right=fr, rear_left=-rl, rear_right=rr))
