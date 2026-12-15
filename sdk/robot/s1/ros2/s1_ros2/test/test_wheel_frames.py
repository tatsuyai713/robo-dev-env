from math import tau
from s1_ros2.telemetry import Telemetry


def test_encoder_motion_same_sample_and_wrap():
    t = Telemetry.__new__(Telemetry)
    t._wheel_ns = t._wheel_angle = t._motion_ns = None
    t._absolute = False
    rows = []
    t._publish_wheels = lambda *args: rows.append(args)
    data = dict(order=['FL','FR','RL','RR'], angle_raw=[2,32766,16,8192],
                modulus=32768, relative_counts=[0]*4, rad_s=[1.,2.,3.,4.])
    t._encoder_fallback(data, None, 10)
    t._wheel_frame(None,10,[0]*4,[0]*4)
    assert len(rows)==1 and rows[0][2]==[2.,1.,3.,4.]
    data['angle_raw'] = [32766,2,15,8195]
    t._encoder_fallback(data,None,20)
    t._encoder_fallback(data,None,15)
    del data['angle_raw']
    t._encoder_fallback(data,None,200000000)
    assert len(rows)==2
    assert [round((b-a)*32768/tau) for a,b in zip(rows[0][1],rows[1][1])] == [4,4,1,3]
