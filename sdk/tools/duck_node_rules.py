"""A generated goal app (duck project new NAME --from a goal training) with duck_bridge and a fake robotd.

  python3 -m tools.duck_node_rules APP BRIDGE

Runs in robot-dev-robotd:local like tools.duck_bridge_rules. APP is the SIM build (simapp_NAME) of an app
whose inputs are microduck/goal (geometry_msgs/Point) and odom. Checks what reaches the fake robotd:
  1. the app drives once the bridge's hold-off is over, re-arming it with a zero;
  2. picked up: a zero at once and no non-zero move while held;
  3. set down: the app resumes by itself after the hold-off;
  4. the goal stops arriving: one zero within the input timeout (500 ms), then nothing;
  5. SIGTERM to the app: it sends zero itself, before the bridge's 300 ms watchdog.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor
from geometry_msgs.msg import Point, Twist

from tools.duck_bridge_bench import router
from tools.duck_bridge_rules import FakeRobotd, nonzero

now = time.monotonic
# LWRCL processes reach each other as peers through the router (client mode alone does not connect them).
SESSION = '{mode: "peer", connect: {endpoints: ["tcp/127.0.0.1:7447"]}, listen: {endpoints: ["tcp/127.0.0.1:0"]}}'


class Fake(FakeRobotd):
    def frame(self):
        f = super().frame()
        f['params']['odom'] = dict(position=[0.0, 0.0, 0.0], yaw=0.0)
        return f


def run(app, bridge_binary):
    work = tempfile.mkdtemp()
    sock = os.path.join(work, 'robotd.sock')
    session = os.path.join(work, 'session.json5')
    with open(session, 'w') as f:
        f.write(SESSION)
    env = dict(os.environ, ZENOH_SESSION_CONFIG_URI=session, DUCK_NAMESPACE='/sim',
               DUCK_PROJECT_NODE=os.path.basename(app).replace('simapp_', 'app_'),
               LD_LIBRARY_PATH='/tools/native:' + os.environ.get('LD_LIBRARY_PATH', ''))
    env.pop('ZENOH_ROUTER', None)
    out = []

    def ok(name, cond, detail=''):
        out.append(bool(cond))
        print(('PASS ' if cond else 'FAIL ') + name + (f' ({detail})' if detail else ''), flush=True)

    with router():
        fake = Fake(sock)
        blog = open(os.path.join(work, 'bridge.log'), 'w')
        nlog = open(os.path.join(work, 'node.log'), 'w')
        bridge = subprocess.Popen([bridge_binary], env=dict(env, MICRODUCK_SOCKET=sock), stderr=blog,
                                  start_new_session=True)
        node = subprocess.Popen([app], env=env, stderr=nlog, stdout=nlog, start_new_session=True)
        try:
            rclpy.init()
            pc = rclpy.create_node('pc', namespace='/sim')
            goal = pc.create_publisher(Point, 'microduck/goal', 10)
            # The bridge watchdog can send its own zero, so observe the app separately.
            commands = []

            def command(msg):
                moving = any(v != 0 for axis in (msg.linear, msg.angular) for v in (axis.x, axis.y, axis.z))
                commands.append((now(), moving))

            pc.create_subscription(Twist, 'microduck/cmd_vel', command, 10)
            ex = SingleThreadedExecutor()
            ex.add_node(pc)
            threading.Thread(target=ex.spin, daemon=True).start()
            sending = threading.Event()
            sending.set()

            def goals():
                while True:
                    if sending.is_set():
                        goal.publish(Point(x=1.0, y=0.5))
                    time.sleep(0.1)
            threading.Thread(target=goals, daemon=True).start()

            t0 = now()
            deadline = now() + 30
            while now() < deadline and not [1 for _, _, p in fake.moves(t0) if nonzero(p)]:
                time.sleep(0.05)
            first = [t for t, _, p in fake.moves(t0) if nonzero(p)]
            sub = fake.calls('robot.subscribe')
            ok('the app drives after the hold-off, re-arming with a zero', first,
               f'first non-zero move {first[0] - sub[0][0]:.2f} s after the bridge subscribed' if first and sub else '')

            time.sleep(1.0)
            held = now()
            fake.safety['picked_up'] = True
            time.sleep(2.0)
            leaked = [p for t, _, p in fake.moves(held + 0.1) if nonzero(p)]
            zeros = [round((t - held) * 1000) for t, _, p in fake.moves(held) if not nonzero(p)]
            ok('picked up for 2 s: zero at once, nothing else', zeros and zeros[0] < 100 and not leaked,
               f'zero at {zeros[:2]} ms, {len(leaked)} non-zero')

            down = now()
            fake.safety['picked_up'] = False
            deadline = now() + 8
            while now() < deadline and not [1 for t, _, p in fake.moves(down) if nonzero(p)]:
                time.sleep(0.02)
            resume = [t - down for t, _, p in fake.moves(down) if nonzero(p)]
            ok('set down: the app resumes by itself after the 2 s hold-off', resume and 1.9 < resume[0] < 3.0,
               f'resumed {resume[0]:.2f} s after set-down' if resume else 'did not resume')

            time.sleep(1.0)
            stale = now()
            sending.clear()
            time.sleep(2.0)
            ms = fake.moves(stale)
            nz = [round(t - stale, 2) for t, _, p in ms if nonzero(p)]
            z = [round(t - stale, 2) for t, _, p in ms if not nonzero(p)]
            sent = [(t - stale, moving) for t, moving in commands if t >= stale]
            stops = [round(t, 3) for t, moving in sent if not moving]
            # Allow one control period and transport jitter after the 500 ms input timeout.
            ok('stale goal: one stop from the app, then silence',
               len(stops) == 1 and stops[0] < 0.7 and not sent[-1][1] and nz and nz[-1] < 0.7
               and z and z[0] < 0.7 and not nonzero(ms[-1][2]) and ms[-1][0] - stale < 1.0,
               f'last non-zero at {nz[-1:]} s, app zeros at {stops} s, robotd zeros at {z} s')

            sending.set()
            time.sleep(1.5)
            term = now()
            node.send_signal(signal.SIGTERM)
            node.wait(timeout=10)
            time.sleep(0.2)
            z = [round((t - term) * 1000) for t, _, p in fake.moves(term) if not nonzero(p)]
            final = [round((t - term) * 1000) for t, moving in commands if t >= term and not moving]
            driving = any(moving and term - 0.3 < t < term for t, moving in commands)
            ok('SIGTERM to the app: it sends zero itself, before the bridge watchdog (300 ms)',
               driving and final and final[0] < 250 and z and z[0] < 250 and node.returncode == 0,
               f'app zero at {final} ms, robotd zeros at {z[:2]} ms, rc={node.returncode}')
            ex.shutdown()
        finally:
            for proc in (node, bridge):
                if proc.poll() is None:
                    proc.send_signal(signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    if not all(out):
        print(open(os.path.join(work, 'node.log')).read()[-1500:], file=sys.stderr)
        print(open(os.path.join(work, 'bridge.log')).read()[-2500:], file=sys.stderr)
    print(json.dumps(dict(passed=sum(out), failed=len(out) - sum(out))), flush=True)
    return 0 if all(out) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('app')
    parser.add_argument('bridge')
    args = parser.parse_args()
    sys.exit(run(args.app, args.bridge))


if __name__ == '__main__':
    main()
