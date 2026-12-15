"""Compare wheel-derived dynamics on two raised-wheel ROS recordings."""
import json
import sys
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import rosbag2_py as bag
from scipy.signal import savgol_filter
from rclpy.serialization import deserialize_message
from std_msgs.msg import String


def dynamics(path):
    reader = bag.SequentialReader()
    reader.open(bag.StorageOptions(uri=path, storage_id='mcap'), bag.ConverterOptions('', ''))
    reader.set_filter(bag.StorageFilter(topics=['/sdk/encoders']))
    frames = []
    while reader.has_next():
        _, data, _ = reader.read_next()
        frame = json.loads(deserialize_message(data, String).data)
        frames.append([frame['mono_ns'], *frame['value']['angle_raw']])
    samples = np.array(frames)
    times = (samples[:, 0] - samples[0, 0]) * 1e-9
    if min(np.diff(times)) <= 0 or max(np.diff(times)) > .1:
        raise ValueError('invalid sample timing')
    angles = np.unwrap(samples[:, 1:] * (2*np.pi/32768), axis=0)
    position = (angles-angles[0]) @ np.array([-1,1,-1,1]) * .05/4
    t = np.arange(0, times[-1], .02)
    x = np.interp(t, times, position)
    # Same bandwidth for both recordings. Derivatives of local cubic fits.
    v,a,j = [savgol_filter(x, 31, 3, deriv=i, delta=.02) for i in (1,2,3)]
    return t, (v,a,j), dict(peak_v=float(max(abs(v))), peak_a=float(max(abs(a))),
                           jerk_rms=float(np.sqrt(np.mean(j*j))), jerk_cost=float(.02*j@j))


if __name__ == '__main__':
    fig, axes = plt.subplots(3, 1, figsize=(10,6), sharex=True, layout='constrained')
    report = {}
    for label, path in zip(('previous','smooth'),sys.argv[1:3]):
        t, values, report[label] = dynamics(path)
        for ax,y,unit in zip(axes,values,['m/s','m/s²','m/s³']):
            ax.plot(t,y,label=label,lw=1.1)
            ax.set_ylabel(unit)
            ax.grid(alpha=.2)
    axes[0].legend()
    axes[-1].set_xlabel('Recording time (s)')
    out = Path(sys.argv[3])
    fig.savefig(out/'dynamics.png',dpi=150)
    text = json.dumps(report,indent=2)
    (out/'dynamics.json').write_text(text+'\n')
    print(text)
