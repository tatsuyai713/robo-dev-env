"""Validate an onboard round trip using the recorded, namespaced JointState samples."""
import json
import math
import sys
from statistics import mean
import rosbag2_py as bag
from rclpy.serialization import deserialize_message
from std_msgs.msg import String
from sensor_msgs.msg import JointState


def verify(path):
    reader = bag.SequentialReader()
    reader.open(bag.StorageOptions(uri=str(path), storage_id='mcap'), bag.ConverterOptions('', ''))
    topics = [t.name for t in reader.get_all_topics_and_types()
              if t.name.startswith('/s1_') and t.name.endswith('/sdk/wheels')]
    if len(topics) != 1:
        raise ValueError('Expected one S1 wheel topic in the recording')
    wheels = topics[0]
    ack = wheels.removesuffix('wheels')+'ack'
    reader.set_filter(bag.StorageFilter(topics=[wheels, ack]))
    positions = []
    applied = leds = 0
    while reader.has_next():
        name, data, stamp = reader.read_next()
        if name == wheels:
            msg = deserialize_message(data, JointState)
            if len(msg.position) != 4 or not all(map(math.isfinite, msg.position)):
                raise ValueError('Invalid wheel feedback')
            positions.append((stamp, tuple(x*.05 for x in msg.position)))
        else:
            reply = json.loads(deserialize_message(data, String).data)
            if 'led_status' in reply:
                if reply['led_status'] != 0:
                    raise ValueError('LED command failed')
                leds += 1
            elif reply.get('applied') is True:
                applied += 1
            else:
                raise ValueError('Wheel command rejected: '+str(reply))
    if len(positions) < 20 or not applied:
        raise ValueError('Missing wheel data or acknowledgements')
    positions.sort()
    last = [p for t,p in positions if t >= positions[-1][0]-200_000_000]
    if len(last)<5 or any(max(a)-min(a)>.003 for a in zip(*last)):
        raise ValueError('Final wheel position is not stable')
    start, end = positions[0][1], positions[-1][1]
    turn = max((p for _,p in positions),key=sum)
    legs = [[y-x for x,y in zip(a,b)] for a,b in [(start,turn),(turn,end)]]
    for leg,target in zip(legs,(1.5,-1.5)):
        if abs(mean(leg)-target)>.025 or any(abs(x-target)>.20 for x in leg):
            raise ValueError('Unexpected wheel displacement: '+str(leg))
    return dict(frames=len(positions),acks=applied,led_acks=leds,wheel_m=legs,stop_verified=True)


if __name__=='__main__':
    print(json.dumps(verify(sys.argv[1]),indent=2))
