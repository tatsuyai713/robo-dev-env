"""Run the round trip in the selected namespace and record it."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from model import Shuttle, train, LENGTH, RADIUS

parser=argparse.ArgumentParser()
parser.add_argument('mode',choices=['train','sim','bench'])
parser.add_argument('name')
parser.add_argument('--raised',action='store_true')
parser.add_argument('--live',action='store_true')
parser.add_argument('--no-camera',action='store_true',help='bench only: wheel telemetry without video')
args=parser.parse_args()
if args.no_camera and args.mode!='bench':
    parser.error('--no-camera is only available for bench')
if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,60}',args.name):
    parser.error('invalid run name')
import os
sdk=Path(os.environ['ROBOT_SDK_ROOT'])
dev=Path('/workspace') if sdk == Path('/sdk') else sdk.parent/'dev-env'
folder=dev/'artifacts/s1-training'/args.name
if args.mode=='train':
    train(folder)
    raise SystemExit

import os
import runpy
import signal
import subprocess
import time
from contextlib import ExitStack
from datetime import datetime
import rclpy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import JointState
from geometry_msgs.msg import Twist, Point
from std_msgs.msg import Float32, ColorRGBA
import yaml

lb=runpy.run_path(str(sdk/'tools/s1-lichtblick'))
bench=args.mode=='bench'
if not bench:
    import fcntl
    sim_lock=(dev/'artifacts/.s1-sim.lock').open('a')
    fcntl.flock(sim_lock,fcntl.LOCK_SH)
model=folder/'model.json'
fingerprint=hashlib.sha256(model.read_bytes()+Path(__file__).read_bytes()+
                           Path(__file__).with_name('model.py').read_bytes()).hexdigest()
if bench:
    if not args.raised: parser.error('requires four wheels raised and clear, then --raised')
    serial=subprocess.check_output([sdk/'s1','id'],text=True).strip()
namespace = lb['namespace'](serial) if bench else '/sim'
if bench:
    lb['direct'](serial)
    import sys
    sys.path.append(str(dev/'artifacts/s1-venv/lib'/('python%d.%d'%sys.version_info[:2])/'site-packages'))
    from robot.s1.wifi.client import connection
print('ROS 2', namespace, flush=True)
run=folder/datetime.now().strftime(args.mode+'-%Y%m%d-%H%M%S-%f')
run.mkdir()
policy=Shuttle(json.loads(model.read_text())['weights'])
result=dict(mode=args.mode,namespace=namespace,session=run.name,success=False,digest=fingerprint,legs=policy.legs)
clock=time.monotonic


def play(node, driver, health, lease=None):
    next_refresh = 0.
    motion = node.create_publisher(Twist, 'cmd_vel', 1)
    action = node.create_publisher(Twist, 'rl/cmd_vel', 5)
    goal = node.create_publisher(Point, 'rl/goal', 5)
    distance = node.create_publisher(Float32, 'rl/distance', 5)
    led = node.create_publisher(ColorRGBA, 'leds/color', 5)
    palette = [(0.,1.,0.), (0.,.4,1.), (1.,.35,0.), (.65,0.,1.)]
    last_color = None
    angles = None

    sim_now = None
    if not bench:
        from rosgraph_msgs.msg import Clock
        def on_tick(msg):
            nonlocal sim_now
            sim_now = msg.clock.sec + msg.clock.nanosec * 1e-9
        node.create_subscription(Clock, 'clock', on_tick, 1)
        result['engine'] = 'isaac' if os.getenv('ROBOT_ISAAC_SOCKET') else 'mujoco'

    wheel_time = None
    def receive(msg):
        nonlocal angles, wheel_time
        health.received()
        wheel_time = clock()
        angles = tuple(msg.position)

    node.create_subscription(JointState, 'sdk/wheels', receive, 1)
    monitor_camera = bench and not args.no_camera
    last_frame = None
    camera_deadline = clock()+16.
    def received_image(data):
        nonlocal last_frame
        if data:
            last_frame = clock()
    if monitor_camera:
        from sensor_msgs.msg import Image
        node.create_subscription(Image, 'camera/image_color', received_image, 1, raw=True)
    start = None
    next_tick = 0.
    try:
        while rclpy.ok():
            if driver is not None and driver.poll() is not None:
                raise RuntimeError("ROS driver or Wi-Fi session exited")
            rclpy.spin_once(node, timeout_sec=.05)
            if not bench and sim_now is None:
                if clock() > camera_deadline:
                    raise RuntimeError('Missing /sim/clock')
                continue
            if bench and start is None and clock() > camera_deadline:
                raise RuntimeError('No compatible wheel feedback or control node on '+namespace)
            if bench and start is None and not motion.get_subscription_count():
                continue
            if bench and clock() >= next_refresh:
                if lease.request('BENCH_KEEP') != 'OK':
                    raise RuntimeError('S1 bench authorization failed')
                next_refresh = clock()+.10
            now = clock() if bench else sim_now
            if monitor_camera:
                if last_frame is None:
                    angles = None
                    if now > camera_deadline:
                        raise RuntimeError('No decoded camera image. Wheels were not started.')
                    continue
                if now - last_frame > 1.5:
                    raise RuntimeError('Camera timed out. Stopping shuttle.')
            if bench and start is not None and now - wheel_time > .5:
                raise RuntimeError('Wheel feedback timed out. Stopping shuttle.')
            if angles is None or now < next_tick:
                continue
            if start is None:
                start, origin, leg_start = now, angles, angles
            x = sum(a-b for a,b in zip(angles, origin))*RADIUS/4
            previous = policy.stage
            command = Twist()
            command.linear.x = float(policy.step(now-start, x))
            motion.publish(command)
            color = int((now-start)/2) % len(palette)
            if color != last_color and led.get_subscription_count():
                r,g,b = palette[color]
                led.publish(ColorRGBA(r=r,g=g,b=b,a=1.))
                last_color = color
            action.publish(command)
            health.sent()
            target = LENGTH if previous == 0 else 0.
            goal.publish(Point(x=target))
            distance.publish(Float32(data=abs(target-x)))
            if previous != policy.stage:
                policy.legs[-1]['wheel_m'] = [
                    (a-b)*RADIUS for a,b in zip(angles, leg_start)]
                leg_start = angles
            if policy.stage == 4:
                result.update(end_m=x, duration=now-start)
                return
            next_tick = now+.05
            angles = None
    finally:
        if start is not None and policy.stage != 4:
            motion.publish(Twist())
        if last_color is not None:
            led.publish(ColorRGBA(r=0.,g=.78,b=.78,a=1.))


def execute():
    port=int(os.environ['S1_ROS_PORT'])
    with ExitStack() as stack:
        workers=stack.enter_context(lb['live_session'](port,run/'recording',show=args.live, simulation=not bench, namespace=namespace))
        driver=None
        if not bench:
            driver=stack.enter_context(lb['child']([sdk/'s1','ros2','sim','rviz:=false','router:=false']))
        rclpy.init(args=[],signal_handler_options=SignalHandlerOptions.NO)
        node=rclpy.create_node('roundtrip_'+args.name.replace('-','_'), namespace=namespace)
        from s1_sensors.package_graph import PackageGraph
        health = PackageGraph(node, (), monitor_frames=True, monitor_output=True)
        try:
            lease=stack.enter_context(connection(serial)) if bench else None
            play(node, driver, health, lease)
        finally:
            health.close()
            node.destroy_node()
            rclpy.shutdown()
        if any(w.poll() is not None for w in workers):
            raise RuntimeError('recording worker exited')
    meta=yaml.safe_load((run/'recording/metadata.yaml').read_text())['rosbag2_bagfile_information']
    counts={k['topic_metadata']['name']:k['message_count'] for k in meta['topics_with_message_count']}
    result['counts']=counts
    result['success']=True


signal.signal(signal.SIGTERM,signal.default_int_handler)
try:
    execute()
except BaseException as exc:
    result['error']=str(exc)
    raise
finally:
    text=json.dumps(result,indent=2,allow_nan=False)
    (run/'report.json').write_text(text+'\n')
    if result['success']:(folder/(args.mode+'.json')).write_text(text+'\n')
    print(text)
    if (run/'recording/metadata.yaml').is_file():
        print('ライブ配信は終了しました。記録を再生するには次を実行してください。')
        print(sdk/'observe', 'replay', run/'recording', '--open')
