"""Check a raised-wheel round trip directly from a ROS 2 MCAP, without output."""
import json
import math
import sys
import rosbag2_py as bag
from rclpy.serialization import deserialize_message
from std_msgs.msg import String
from sensor_msgs.msg import JointState
from geometry_msgs.msg import Twist


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify(path):
    reader = bag.SequentialReader()
    reader.open(bag.StorageOptions(uri=path, storage_id='mcap'), bag.ConverterOptions('', ''))
    types = {'/cmd_vel': Twist, '/sdk/ack': String, '/sdk/wheels': JointState,
             '/sdk/encoders': String}
    reader.set_filter(bag.StorageFilter(topics=list(types)))
    rows = {k: [] for k in types}
    while reader.has_next():
        key, data, stamp = reader.read_next()
        msg = deserialize_message(data, types[key])
        rows[key].append((stamp, json.loads(msg.data) if types[key] is String else msg))
    cmd, ack, wheels, raw = rows.values()
    require(len(cmd) and len(wheels)==len(raw)>20, 'incomplete recording')
    require(len(ack)>=len(cmd) and all(a['ok'] and a['wheels']['applied'] for _,a in ack)
            and ack[-1][1]['op']=='stop' and ack[-1][0]>cmd[-1][0], 'missing stop ACK')
    signs = []
    for t,m in cmd:
        require(m.angular.z==m.linear.y==0 and abs(m.linear.x)<=.08, 'unexpected command')
        sign = (m.linear.x>0)-(m.linear.x<0)
        if not signs or signs[-1][1]!=sign:
            signs.append((t,sign))
    require([s for _,s in signs]==[0,1,0,-1,0], 'unexpected sequence')
    for (_,m),(_,r) in zip(wheels,raw):
        v=r['value']
        for i,sign in enumerate((-1,1,-1,1)):
            require(abs(math.remainder(m.position[i]-sign*v['angle_raw'][i]*math.tau/32768,
                                       math.tau))<1e-7, 'angle mismatch')
            require(abs(m.velocity[i]-sign*v['speed_raw'][i]*math.tau/60)<1e-7, 'RPM mismatch')
    poses=[]
    for start,end in [(cmd[0][0],signs[1][0]),(signs[2][0],signs[3][0]),
                      (ack[-1][0],wheels[-1][0])]:
        segment=[(t,m.position) for t,m in wheels if start<t<=end][-12:]
        require(len(segment)==12 and segment[-1][0]-segment[0][0]>.12e9 and
                all(max(a)-min(a)<.025 for a in zip(*(p for _,p in segment))), 'not stationary')
        poses.append(segment[-1][1])
    legs=[[.05*(y-x) for x,y in zip(a,b)] for a,b in zip(poses,poses[1:])]
    for leg,target in zip(legs,(1.5,-1.5)):
        require(abs(sum(leg)/4-target)<.025 and all(abs(x-target)<.20 for x in leg),'distance')
    return dict(frames=len(raw),acks=len(ack),wheel_m=legs,stop_verified=True)


if __name__=='__main__':
    print(json.dumps(verify(sys.argv[1]),indent=2))
