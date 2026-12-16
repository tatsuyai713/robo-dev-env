"""Read ROS 2 MCAPs off-line. Timestamps used here are recorder receive times."""
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys

SENSORS = {
    'microduck': ('/microduck/base_pose', '/microduck/imu', '/microduck/joint_states'),
    's1': ('/odom', '/imu', '/joint_states'),
}


class Metrics:
    """One-pass reduction. Never retain point clouds or image payloads."""
    def __init__(self, robot):
        self.robot = robot
        self.pose, self.imu, self.joints = SENSORS[robot]
        self.counts = Counter()
        self.bounds = {}
        self.origin = self.last = None
        self.path_length = 0.
        self.yaw_sum = self.yaw_count = 0
        self.distance = self.speed_peak = None

    def add(self, name, stamp, msg):
        self.counts[name] += 1
        start, stop = self.bounds.get(name, (stamp, stamp))
        self.bounds[name] = (min(start, stamp), max(stop, stamp))
        if name == self.pose:
            pose = msg.pose if self.robot == 'microduck' else msg.pose.pose
            xy = (pose.position.x, pose.position.y)
            if not all(map(math.isfinite, xy)):
                raise ValueError(f'{name} 位置が有限値ではありません')
            if self.origin is None:
                self.origin = xy
            else:
                self.path_length += math.dist(self.last, xy)
            self.last = xy
        elif name == self.imu and msg.angular_velocity_covariance[0] != -1:
            wz = msg.angular_velocity.z
            if not math.isfinite(wz):
                raise ValueError(f'{name} 角速度が有限値ではありません')
            self.yaw_sum += wz*wz
            self.yaw_count += 1
        elif name == '/rl/distance':
            self.distance = msg.data
        elif name == '/rl/cmd_vel':
            self.velocity(msg.linear.x, msg.linear.y)
        elif name == '/microduck/sdk/policy':
            data = json.loads(msg.data)
            if isinstance(data,dict) and data.get('active') is True:
                fields = ('x','y','goal_x','goal_y','vx','vy')
                if all(isinstance(data.get(k),(int,float)) for k in fields):
                    self.distance = math.hypot(data['x']-data['goal_x'],data['y']-data['goal_y'])
                    self.velocity(data['vx'],data['vy'])
        if self.distance is not None and not math.isfinite(self.distance):
            raise ValueError(f'{name} 目標距離が有限値ではありません')

    def velocity(self, vx, vy):
        speed = math.hypot(vx,vy)
        if not math.isfinite(speed):
            raise ValueError('推論の速度が有限値ではありません')
        self.speed_peak = max(self.speed_peak or 0.,speed)


    def values(self):
        if not self.bounds:
            raise ValueError('受信データのない MCAP です')
        out = dict(duration_s=(max(t[1] for t in self.bounds.values()) -
                               min(t[0] for t in self.bounds.values())) / 1e9)
        for label, topic in [('position',self.pose), ('imu',self.imu), ('joint_states',self.joints),
                             ('video','/camera/image_color'), ('h264','/camera/image_color/ffmpeg')]:
            if topic in self.bounds:
                n = self.counts[topic]
                start, stop = self.bounds[topic]
                out[label+'_samples'] = n
                if stop > start:
                    out[label+'_hz'] = (n-1)*1e9/(stop-start)
        if self.counts[self.pose] >= 2:
            out.update(dx_m=self.last[0]-self.origin[0], dy_m=self.last[1]-self.origin[1],
                       path_xy_m=self.path_length)
        if self.yaw_count:
            out['gyro_z_rms_rad_s'] = math.sqrt(self.yaw_sum/self.yaw_count)
        if self.distance is not None:
            out['final_goal_distance_m'] = self.distance
        if self.speed_peak is not None:
            out['peak_policy_speed_m_s'] = self.speed_peak
        return out


def analyze(path):
    from rosbag2_py import SequentialReader, ConverterOptions, StorageOptions
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message
    reader = SequentialReader()
    reader.open(StorageOptions(uri=str(path),storage_id='mcap'),ConverterOptions('cdr','cdr'))
    names = reader.get_all_topics_and_types()
    def logical(name):
        return re.sub(r'^/(sim|s1_\w+)/', '/', name)
    types = {logical(t.name):t.type for t in names}
    if len(types) != len(names):
        raise ValueError('SIM と実機の同名トピックが含まれています。記録を分けてください。')
    found = [robot for robot,names in SENSORS.items() if set(names) & types.keys()]
    if len(found) != 1:
        raise ValueError(f'{path} の機種を判別できません。位置、IMU、関節のいずれかを含む単一機種の記録を指定してください。')
    metrics = Metrics(found[0])
    fields = [metrics.pose,metrics.imu,'/rl/distance','/rl/cmd_vel','/microduck/sdk/policy']
    decoders = {name:get_message(types[name]) for name in fields if name in types}
    while reader.has_next():
        name, data, stamp = reader.read_next()
        name = logical(name)
        metrics.add(name, stamp, deserialize_message(data, decoders[name]) if name in decoders else None)
    return dict(file=str(path), robot=metrics.robot, metrics=metrics.values(), topics=dict(metrics.counts))


def compare(first, second):
    if first['robot'] != second['robot']:
        raise ValueError('同じ機種の記録を指定してください。')
    a, b = first['metrics'], second['metrics']
    common = a.keys() & b.keys()
    if not common - {'duration_s'}:
        raise ValueError('比較できるセンサーがありません。両方に同じトピックを記録してください。')
    return dict(first=first, second=second, delta={key:b[key]-a[key] for key in sorted(common)})


def display(result):
    print('A',result['first']['file'])
    print('B',result['second']['file'])
    print(f'{"metric":26s}{"A":>12s}{"B":>12s}{"B-A":>12s}')
    a, b = result['first']['metrics'], result['second']['metrics']
    for key in dict.fromkeys([*a,*b]):
        print(f'{key:26s}'+''.join(f'{values[key]:12.5g}' if key in values else f'{"—":>12s}'
                                   for values in (a, b, result['delta'])))
    print('記録全区間の集計です。Hz は受信時刻に基づく平均です。— は欠測または計算不能です。')


if __name__ == '__main__':
    try:
        result = compare(analyze(Path(sys.argv[1])), analyze(Path(sys.argv[2])))
        if '--json' in sys.argv[3:]:
            print(json.dumps(result,indent=2,allow_nan=False))
        else:
            display(result)
    except (RuntimeError, ValueError, ImportError, AttributeError) as error:
        sys.exit(str(error))
