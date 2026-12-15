"""Offline validation of a short, straight raised-wheel S1 trial; no publishers."""
import json
import math
import sys
from collections import Counter
from statistics import median

import rosbag2_py as bag
from geometry_msgs.msg import Twist
from sensor_msgs.msg import JointState, BatteryState, Imu
from std_msgs.msg import String
from rclpy.serialization import deserialize_message


def require(test, reason):
    if not test:
        raise ValueError(reason)


def verify(path):
    reader = bag.SequentialReader()
    reader.open(bag.StorageOptions(uri=str(path),storage_id="mcap"),bag.ConverterOptions("",""))
    types = {'/sdk/wheels':JointState, '/sdk/encoders':String, '/sdk/ack':String,
             '/cmd_vel':Twist, '/battery':BatteryState, '/imu':Imu}
    reader.set_filter(bag.StorageFilter(topics=list(types)))
    rows = {k:[] for k in types}
    while reader.has_next():
        k, data, stamp = reader.read_next()
        m = deserialize_message(data,types[k])
        rows[k].append(json.loads(m.data) if types[k] is String else m)
    for k,v in rows.items():
        require(v, f'Missing {k}')
    ack,cmd = rows['/sdk/ack'], rows['/cmd_vel']
    drive = [m.linear.x for m in cmd if m.linear.x]
    require(drive and all(x*drive[0]>0 for x in drive) and all(
        abs(m.linear.y)<.002 and m.angular.z==0 for m in cmd), 'Expected a single straight trial')
    require(not cmd[-1].linear.x and not cmd[-1].linear.y and
            all(m.get('ok') and m['wheels']['applied'] for m in ack)
            and sum(m['op']=='drive' for m in ack)>=len(drive)
            and ack[-1]['op']=='stop','Unconfirmed command or stop')
    wheels,enc=rows['/sdk/wheels'],rows['/sdk/encoders']
    require(len(wheels)==len(enc)>=15,'Unpaired samples')
    times=[m['mono_ns']*1e-9 for m in enc]
    dt=[b-a for a,b in zip(times,times[1:])]
    require(min(dt)>0 and max(dt)<.1 and times[-1]-times[-10]>.1,'Invalid sample interval')
    require(all(b['seq']==a['seq']+1 for a,b in zip(enc,enc[1:])), 'Missing acquisition frame')
    result={}
    labels=['FL','FR','RL','RR']
    names=[s+'_wheel_joint' for s in ('front_left','front_right','rear_left','rear_right')]
    for m,j in zip(enc,wheels):
        require(j.name==names and len(j.position)==len(j.velocity)==4,'Unexpected JointState')
        v=m['value']
        require(v['order']==labels and v['modulus']==32768 and 'angle_raw' in v and
                'speed_raw' in v,'Raw ESC values unavailable; record with the updated gateway')
    for i,sign in enumerate((-1,1,-1,1)):
        angle=[m.position[i] for m in wheels]
        speed=[m.velocity[i] for m in wheels]
        raw=[m['value']['angle_raw'][i] for m in enc]
        rpm=[m['value']['speed_raw'][i] for m in enc]
        require(all(0<=n<32768 for n in raw),'Invalid ESC angle')
        require(all(abs(math.remainder(x-sign*n*math.tau/32768, math.tau))<1e-7
                    for x,n in zip(angle,raw)),'Incorrect encoder conversion')
        require(all(abs(x-sign*n*math.tau/60)<1e-7 for x,n in zip(speed,rpm)),
                'Incorrect RPM conversion')
        require(all(abs(b-a)<math.pi for a,b in zip(angle,angle[1:])), 'Angle discontinuity')
        delta=angle[-1]-angle[0]
        integral=sum((a+b)*d*.5 for a,b,d in zip(speed,speed[1:],dt))
        span=max(angle[-10:])-min(angle[-10:])
        require(abs(delta)>.10 and delta*drive[0]>0 and integral*delta>0, labels[i]+' motion or direction')
        require(span<.025,labels[i]+' is not stationary at end')
        require(max(map(abs,speed))<=3.,labels[i]+' speed limit exceeded')
        result[labels[i]]=dict(angle_deg=math.degrees(delta), speed_integral_deg=math.degrees(integral),
                               difference_deg=math.degrees(integral-delta), end_span_rad=span,
                               peak_rad_s=max(map(abs,speed)))
    require(all(math.isfinite(m.voltage) and m.voltage>0 and 0<=m.percentage<=1 for m in rows['/battery']),
            'Invalid battery data')
    require(all(abs(math.hypot(q.x,q.y,q.z,q.w)-1)<.001 for q in
                (m.orientation for m in rows['/imu'])), 'Invalid IMU quaternion')
    return dict(counts={k:len(v) for k,v in rows.items()},median_hz=1/median(dt),
                max_gap_ms=max(dt)*1000,quality_flags=Counter(
                    reason for m in enc for reason in set(m['value']['reason']) if reason),
                drive_messages=len(drive),battery_percent=round(rows['/battery'][-1].percentage*100),
                wheels=result, checks='raw conversion, signed motion, stop, ACK; no external calibration')


if __name__=='__main__':
    try:
        print(json.dumps(verify(sys.argv[1]), indent=2, allow_nan=False))
    except (ValueError,KeyError,RuntimeError,TypeError) as exc:
        sys.exit('Validation failed: '+str(exc))
