"""Check and measure duck_bridge against robotd --sim, alone in one container.

Starts a private Zenoh router, the upstream MuJoCo body, robotd --sim and the
bridge, then drives it from a ROS 2 (rclpy, rmw_zenoh) node. Nothing of the
desktop graph is touched. Used by sdk/tests/test_duck_bridge.py and for the
latency figures in docs/MD/Technical/Microduck/03-robotd-internals.md.

  python3 -m tools.duck_bridge_bench check   BRIDGE
  python3 -m tools.duck_bridge_bench latency BRIDGE|python [--seconds N]
  python3 -m tools.duck_bridge_bench session BRIDGE [--steps N]

BRIDGE is the x86_64 SIL build of sdk/robot/microduck/bridge. `python` runs
the former rclpy bridge (robot/microduck/bridge.py of the commit before the
C++ bridge, given with --legacy DIR) for comparison.
"""
import argparse
from contextlib import ExitStack, contextmanager
import json
import math
import os
from pathlib import Path
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import QoSProfile
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import BatteryState, Imu, JointState
from std_msgs.msg import Bool, Float32, Float64MultiArray, String
from tf2_msgs.msg import TFMessage

from sim.microduck.robotd import process, simulator

NS = '/sim'
TICKS = os.sysconf('SC_CLK_TCK')
TOPICS = {
    'microduck/joint_states': JointState, 'microduck/joint_targets': JointState, 'microduck/imu': Imu,
    'microduck/odom': Odometry, 'microduck/cmd_vel_applied': Twist, 'microduck/status': String,
    'microduck/battery': BatteryState, 'microduck/robot_state': String, 'microduck/clock': Clock,
    'tf': TFMessage,
}


def offset_ns():
    """CLOCK_REALTIME - CLOCK_MONOTONIC on this host, as tight as two reads allow."""
    best = None
    for _ in range(20):
        a = time.monotonic_ns()
        r = time.time_ns()
        b = time.monotonic_ns()
        if best is None or b - a < best[0]:
            best = (b - a, r - (a + b) // 2)
    return best[1]


def percentiles(values):
    if not values:
        return None
    v = sorted(values)
    pick = lambda q: v[min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))]
    return dict(n=len(v), p50=round(pick(.5), 3), p95=round(pick(.95), 3), p99=round(pick(.99), 3),
                max=round(v[-1], 3), mean=round(statistics.mean(v), 3))


def cpu_seconds(pid):
    with open(f'/proc/{pid}/stat') as f:
        fields = f.read().rsplit(')', 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / TICKS


@contextmanager
def router():
    with process(['ros2', 'run', 'rmw_zenoh_cpp', 'rmw_zenohd']) as proc:
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', 7447), timeout=.2).close()
                break
            except OSError:
                if proc.poll() is not None:
                    raise RuntimeError('Zenoh router exited')
                time.sleep(.1)
        yield proc


@contextmanager
def raw_subscriber(path):
    """robotd's own share: t_ns to the moment a plain socket client reads the frame."""
    latencies, stop = [], threading.Event()

    def run():
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(path)
            s.sendall(b'{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}\n')
            f = s.makefile('rb')
            f.readline()
            while not stop.is_set():
                line = f.readline()
                now = time.monotonic_ns()
                if not line:
                    return
                t_ns = json.loads(line)['params']['t_ns']
                latencies.append((now - t_ns) / 1e6)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield latencies
    finally:
        stop.set()


def bridge_process(kind, path, legacy, trace=None, extra=(), flags=()):
    env = dict(DUCK_NAMESPACE=NS, MICRODUCK_SOCKET=path, **dict(e.split('=', 1) for e in extra),
               LD_LIBRARY_PATH='/tools/native:' + os.environ.get('LD_LIBRARY_PATH', ''))
    if trace:
        env['DUCK_BRIDGE_TRACE'] = trace
    if kind == 'python':
        code = ('import sys,rclpy; sys.path.insert(0, sys.argv[1]); '
                'from robot.microduck.bridge import Bridge; from robot.microduck.robotd import states; '
                'rclpy.init(); n=rclpy.create_node("microduck_robotd", namespace="/sim"); b=Bridge(n)\n'
                'with states(sys.argv[2]) as frames:\n'
                '    for s in frames: b.publish(s)')
        return process([sys.executable, '-c', code, legacy, path],
                       PYTHONPATH=legacy + ':' + os.environ.get('PYTHONPATH', ''))
    return process([kind, *flags], **env)


class Probe:
    """One rclpy node: subscribes to the bridge's topics with message info."""

    def __init__(self):
        self.node = rclpy.create_node('duck_bridge_probe', namespace=NS)
        self.lock = threading.Lock()
        self.count = {t: 0 for t in TOPICS}
        self.last = {}
        self.state_latency, self.bridge_latency, self.wire_latency = [], [], []
        self.joint_latency = []
        self.offset = offset_ns()
        self.last_twist = 0
        self.requested = []  # (received realtime ns, tick realtime ns, requested vx)
        for topic, kind in TOPICS.items():
            self.node.create_subscription(kind, topic, self.receiver(topic), QoSProfile(depth=50))
        self.cmd = self.node.create_publisher(Twist, 'microduck/cmd_vel', 10)
        self.sdk_cmd = self.node.create_publisher(Twist, 'microduck/sdk/cmd_vel', 10)
        self.enable = self.node.create_publisher(Bool, 'microduck/cmd_enable', 10)
        self.head = self.node.create_publisher(Float64MultiArray, 'microduck/cmd_head', 10)
        self.mouth = self.node.create_publisher(Float32, 'microduck/cmd_mouth', 10)
        self.skill = self.node.create_publisher(String, 'microduck/cmd_skill', 10)
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)
        self.thread = threading.Thread(target=self.executor.spin, daemon=True)
        self.thread.start()

    def receiver(self, topic):
        def callback(msg, info):
            received = info['received_timestamp']
            with self.lock:
                self.count[topic] += 1
                self.last[topic] = msg
                if topic == 'microduck/robot_state':
                    state = json.loads(msg.data)
                    tick = state['t_ns'] + self.offset
                    self.state_latency.append((received - tick) / 1e6)
                    self.bridge_latency.append((info['source_timestamp'] - tick) / 1e6)
                    self.wire_latency.append((received - info['source_timestamp']) / 1e6)
                    self.requested.append((received, tick, state['move']['requested'][0],
                                           state['move'].get('source'), state['move'].get('limited_by', [])))
                elif topic == 'microduck/joint_states':
                    stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec
                    self.joint_latency.append((received - stamp) / 1e6)
        return callback

    def get(self, topic):
        with self.lock:
            return self.last.get(topic)

    def status(self):
        msg = self.get('microduck/status')
        return json.loads(msg.data) if msg else None

    def wait(self, predicate, timeout, what):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.02)
        raise AssertionError(f'Timed out waiting for {what}: counts {self.count}')

    def twist(self, vx, vy=0., wz=0., sdk=False):
        msg = Twist()
        msg.linear.x, msg.linear.y, msg.angular.z = float(vx), float(vy), float(wz)
        (self.sdk_cmd if sdk else self.cmd).publish(msg)
        self.last_twist = time.time_ns()

    def close(self):
        self.executor.shutdown()
        self.node.destroy_node()


def walking(probe):
    s = probe.status()
    return s and s['policy'] in ('walk', 'stand') and s['bridge']['connected']


def check(args):
    results = []

    def ok(name, cond, detail=''):
        results.append(dict(name=name, ok=bool(cond), detail=detail))
        print(('PASS ' if cond else 'FAIL ') + name + (f' ({detail})' if detail else ''), flush=True)

    with ExitStack() as stack:
        stack.enter_context(router())
        path, _ = stack.enter_context(simulator())  # the session script enables, as in duck sim
        bridge = stack.enter_context(bridge_process(args.bridge, path, None))
        rclpy.init()
        probe = Probe()
        try:
            probe.wait(lambda: walking(probe), 60, 'the robot to stand ready')
            time.sleep(1.5)
            missing = [t for t, n in probe.count.items() if n == 0 and t != 'microduck/battery']
            probe.wait(lambda: probe.count['microduck/battery'] > 0, 5, 'battery')
            ok('all state topics publish', not missing, 'missing: ' + ' '.join(missing) if missing else
               ', '.join(f'{t.split("/")[-1]}={n}' for t, n in probe.count.items()))
            js = probe.get('microduck/joint_states')
            ok('joint_states has 15 named joints with effort in A', len(js.name) == 15 and js.name[0] == 'left_hip_yaw'
               and len(js.effort) == 15 and len(js.velocity) == 15, f'{len(js.name)} names')
            tf = probe.get('tf')
            ok('/tf has world->trunk_base and 15 joints', len(tf.transforms) == 16 and
               tf.transforms[0].header.frame_id == 'world', f'{len(tf.transforms)} transforms')
            odom = probe.get('microduck/odom')
            ok('odom frames', odom.header.frame_id == 'odom' and odom.child_frame_id == 'trunk_base')
            status = probe.status()
            ok('status JSON', status['api_version'] >= 78 and status['mode'] == 'walk' and status['enabled']
               and status['bridge']['stamp'] == 'robotd', json.dumps(status)[:300])

            # The bridge holds motion for 2 s after its first state; a first command after
            # silence then re-arms it (safety.hpp).
            probe.wait(lambda: probe.status()['motion_blocked'] in (None, 'rearm'), 10, 'the hold-off to end')
            # Walk forward through microduck/cmd_vel. Values beyond the trained range are clamped.
            x0 = probe.get('microduck/odom').pose.pose.position.x
            end = time.monotonic() + 5
            while time.monotonic() < end:
                probe.twist(0.9)
                time.sleep(.05)
            state = json.loads(probe.get('microduck/robot_state').data)
            x1 = probe.get('microduck/odom').pose.pose.position.x
            ok('cmd_vel walks the robot forward (odom advances)', x1 - x0 > 0.15, f'dx={x1 - x0:.3f} m')
            ok('robotd sees the bridge as move.source', state['move'].get('source') == 'duck_bridge',
               str(state['move']))
            ok('cmd_vel clamped to the trained 0.4 m/s', abs(state['move']['requested'][0] - 0.4) < 1e-9,
               str(state['move']['requested']))
            applied = probe.get('microduck/cmd_vel_applied')
            ok('cmd_vel_applied reports move.applied', abs(applied.linear.x - state['move']['applied'][0]) < 0.2,
               f'{applied.linear.x:.3f}')

            # Silence: the watchdog sends one zero move after 300 ms, before robotd's 500 ms deadman.
            silent = probe.last_twist
            probe.wait(lambda: probe.requested and probe.requested[-1][2] == 0.0, 2, 'requested to drop to zero')
            stop = next(r for r in probe.requested if r[0] > silent and r[2] == 0.0)
            ms = (stop[1] - silent) / 1e6
            ok('watchdog zeroes velocity 300 ms after the last cmd_vel', 280 < ms < 480 and 'deadman' not in stop[4],
               f'zero at {ms:.0f} ms, limited_by={stop[4]}')
            time.sleep(.5)
            ok('status counts one watchdog stop', probe.status()['bridge']['watchdog_stops'] == 1,
               str(probe.status()['bridge']))

            # Only one cmd_vel source within the watchdog window; NaN never reaches robotd.
            before = probe.status()['bridge']['rejected']
            with probe.lock:
                seen_from = len(probe.requested)
            # A status sample may still describe the preceding walk. Confirm the new
            # command at robotd before publishing on the unordered competing topic.
            end = time.monotonic() + 3
            while time.monotonic() < end:
                probe.twist(0.1)
                time.sleep(.05)
                with probe.lock:
                    if len(probe.requested) > seen_from and probe.requested[-1][2] == 0.1:
                        break
            else:
                raise AssertionError('robotd did not confirm the first cmd_vel source')
            # The depth-one subscription keeps only the latest sample. Space the
            # two messages on cmd_vel so a NaN cannot replace every valid heartbeat.
            for _ in range(20):
                probe.twist(0.1)
                probe.twist(-0.3, sdk=True)
                time.sleep(.025)
                probe.twist(float('nan'))
                time.sleep(.025)
            # Wait for the counters instead of a fixed sleep: a loaded machine delivers late.
            end = time.monotonic() + 3
            while time.monotonic() < end and probe.status()['bridge']['rejected'] - before < 30:
                time.sleep(.05)
            st = probe.status()
            with probe.lock:
                requested = [r[2] for r in probe.requested[seen_from:]]
            # Only cmd_vel owns the robot here. Count both rejected inputs per cycle,
            # allowing for a few lost samples.
            ok('second source and NaN never reach robotd, and are counted',
               requested and set(requested) <= {0.0, 0.1} and 0.1 in requested
               and st['bridge']['rejected'] - before >= 30,
               f'requested {sorted(set(requested))}, rejected +{st["bridge"]["rejected"] - before}')
            time.sleep(.5)
            end = time.monotonic() + 1
            while time.monotonic() < end:
                probe.twist(0.15, sdk=True)
                time.sleep(.05)
            state = json.loads(probe.get('microduck/robot_state').data)
            ok('microduck/sdk/cmd_vel drives once the first source went silent',
               abs(state['move']['requested'][0] - 0.15) < 1e-9, str(state['move']['requested']))
            time.sleep(.6)

            # Head and mouth intents reach robotd.
            head = Float64MultiArray(data=[0.0, 0.2, 0.3, 0.0])
            for _ in range(10):
                probe.head.publish(head)
                probe.mouth.publish(Float32(data=0.8))
                time.sleep(.05)
            state = json.loads(probe.get('microduck/robot_state').data)
            ok('cmd_head reaches robotd (head targets)', abs(state['head'][2] - 0.3) < 0.02 and
               abs(state['head'][1] - 0.2) < 0.02 and abs(state['head'][0]) < 0.02, str(state['head']))

            # Skills outside robotd's list never reach robot.do.
            before = probe.status()['bridge']['rejected']
            probe.skill.publish(String(data='not_a_skill'))
            time.sleep(.5)
            ok('cmd_skill outside the allow-list is rejected', probe.status()['bridge']['rejected'] == before + 1,
               f'rejected +{probe.status()["bridge"]["rejected"] - before}')

            # Disable: zero velocity first, then robot.enable off.
            probe.enable.publish(Bool(data=False))
            probe.wait(lambda: not probe.status()['enabled'], 5, 'disable')
            ok('cmd_enable false disables', True, probe.status()['policy'])
            probe.enable.publish(Bool(data=True))
            probe.wait(lambda: walking(probe), 30, 'enable again')
            ok('cmd_enable true enables again', True)

            # Shutdown: SIGTERM while walking -> zero move without waiting for the deadman.
            time.sleep(1)
            end = time.monotonic() + 1
            while time.monotonic() < end:
                probe.twist(0.2)
                time.sleep(.05)
            killed = time.time_ns()
            bridge.send_signal(signal.SIGTERM)
            bridge.wait(timeout=5)
            # The bridge is gone: read robotd directly.
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(path)
                s.sendall(b'{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}\n')
                f = s.makefile('rb')
                f.readline()
                move = json.loads(f.readline())['params']['move']
            ok('bridge exits on SIGTERM with a zero move', bridge.returncode == 0 and move['requested'][0] == 0.0
               and 'deadman' not in move.get('limited_by', []),
               f'rc={bridge.returncode} move={move} after {(time.time_ns() - killed) / 1e6:.0f} ms')
        finally:
            probe.close()
            rclpy.shutdown()
    failed = [r for r in results if not r['ok']]
    print(json.dumps(dict(passed=len(results) - len(failed), failed=len(failed))), flush=True)
    return 1 if failed else 0


def latency(args):
    trace = tempfile.mktemp(prefix='duck-bridge-trace-')
    with ExitStack() as stack:
        stack.enter_context(router())
        path, _ = stack.enter_context(simulator())
        bridge = stack.enter_context(bridge_process(args.bridge, path, args.legacy,
                                                    trace if args.bridge != 'python' else None, args.env))
        raw = stack.enter_context(raw_subscriber(path))
        rclpy.init()
        probe = Probe()
        try:
            probe.wait(lambda: probe.count['microduck/robot_state'] > 0, 60, 'robot_state')
            probe.wait(lambda: json.loads(probe.get('microduck/robot_state').data)['policy'] in ('walk', 'stand'),
                       60, 'ready')
            time.sleep(2)
            raw.clear()
            with probe.lock:
                for values in (probe.state_latency, probe.bridge_latency, probe.wire_latency,
                               probe.joint_latency, probe.requested):
                    values.clear()
            cpu0, wall0 = cpu_seconds(bridge.pid), time.monotonic()
            sent = {}
            k = 0
            commands = args.bridge != 'python'
            total = int(args.seconds * 20) + 2
            end = time.monotonic() + args.seconds
            while time.monotonic() < end:
                if commands:
                    # Unique values inside the trained range, 20 Hz like a gamepad.
                    vx = round(0.05 + k * 0.3 / total, 6)
                    k += 1
                    sent[vx] = time.time_ns()
                    probe.twist(vx)
                time.sleep(.05)
            cpu1, wall1 = cpu_seconds(bridge.pid), time.monotonic()
            with probe.lock:
                result = dict(
                    bridge=args.bridge, seconds=args.seconds,
                    frames=len(probe.state_latency),
                    robotd_tick_to_socket_read_ms=percentiles(list(raw)),
                    cpu_percent=round(100 * (cpu1 - cpu0) / (wall1 - wall0), 2),
                    state_tick_to_ros_receive_ms=percentiles(probe.state_latency),
                    state_tick_to_bridge_publish_ms=percentiles(probe.bridge_latency),
                    state_publish_to_receive_ms=percentiles(probe.wire_latency),
                    joint_states_stamp_to_receive_ms=percentiles(probe.joint_latency))
                if commands:
                    reflected, delivered = [], []
                    seen = set()
                    for received, tick, vx, _, _ in probe.requested:
                        if vx in sent and vx not in seen:
                            seen.add(vx)
                            reflected.append((tick - sent[vx]) / 1e6)
                            delivered.append((received - sent[vx]) / 1e6)
                    result.update(
                        cmd_publish_to_robotd_tick_ms=percentiles(reflected),
                        cmd_publish_to_requested_received_ms=percentiles(delivered),
                        commands_sent=len(sent), commands_reflected=len(seen))
        finally:
            probe.close()
            rclpy.shutdown()
    if commands:  # the bridge writes its trace when it exits
        writes = []
        with open(trace) as f:
            for line in f:
                _, got, wrote, vx, *_ = line.split()
                vx = round(float(vx), 6)
                if vx in sent and int(got):
                    writes.append(((int(got) - sent[vx]) / 1e6, (int(wrote) - int(got)) / 1e6))
        result.update(cmd_publish_to_bridge_callback_ms=percentiles([w[0] for w in writes]),
                      cmd_callback_to_socket_write_ms=percentiles([w[1] for w in writes]))
        os.unlink(trace)
    print(json.dumps(result, indent=1), flush=True)
    return 0


def observe(args):
    """--observe (robotd-live): the bridge must never write to robotd, whatever arrives."""
    results = []

    def ok(name, cond, detail=''):
        results.append(bool(cond))
        print(('PASS ' if cond else 'FAIL ') + name + (f' ({detail})' if detail else ''), flush=True)

    with ExitStack() as stack:
        stack.enter_context(router())
        path, _ = stack.enter_context(simulator())
        bridge = stack.enter_context(bridge_process(args.bridge, path, None, extra=(), flags=('--observe',)))
        rclpy.init()
        probe = Probe()
        try:
            probe.wait(lambda: walking(probe), 60, 'the robot to stand ready')
            ok('status reports observe_only', probe.status()['bridge']['observe_only'] is True)
            end = time.monotonic() + 2
            while time.monotonic() < end:
                probe.twist(0.3)
                probe.enable.publish(Bool(data=False))
                time.sleep(.05)
            state = json.loads(probe.get('microduck/robot_state').data)
            ok('cmd_vel and cmd_enable never reach robotd', state['move'].get('source') != 'duck_bridge'
               and state['move']['requested'][0] == 0.0 and probe.status()['enabled'], str(state['move']))
            ok('state topics still publish', probe.count['microduck/joint_states'] > 50)
            bridge.send_signal(signal.SIGTERM)
            bridge.wait(timeout=5)
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(path)
                s.sendall(b'{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}\n')
                f = s.makefile('rb')
                f.readline()
                move = json.loads(f.readline())['params']['move']
            ok('no zero move on exit either', bridge.returncode == 0 and move.get('source') != 'duck_bridge', str(move))
        finally:
            probe.close()
            rclpy.shutdown()
    print(json.dumps(dict(passed=sum(results), failed=len(results) - sum(results))), flush=True)
    return 0 if all(results) else 1


def session(args):
    """robotd_session as duck sim runs it: every robotd frame of the run must be in the MCAP."""
    from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
    from rclpy.serialization import deserialize_message
    results = []

    def ok(name, cond, detail=''):
        results.append(cond)
        print(('PASS ' if cond else 'FAIL ') + name + (f' ({detail})' if detail else ''), flush=True)

    with ExitStack() as stack, tempfile.NamedTemporaryFile() as lock:
        stack.enter_context(router())
        # A private session lock: a SIM on the desktop must not block or see this run.
        env = dict(os.environ, MICRODUCK_LOCK_FD=str(lock.fileno()), ROBOTD_NO_VIEW='1')
        run = subprocess.run([sys.executable, '-m', 'tools.robotd_session', '--steps', str(args.steps),
                              '--vx', '0.2'], env=env, pass_fds=[lock.fileno()], text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=args.steps / 50 + 120)
        mcap = next((line.split(' ', 1)[1] for line in run.stdout.splitlines() if line.startswith('MCAP ')), None)
        ok('robotd_session exits cleanly and writes an MCAP', run.returncode == 0 and mcap,
           f'rc={run.returncode}' + ('' if mcap else ' ' + run.stdout[-1500:]))
        if not mcap:
            return 1
    reader = SequentialReader()
    reader.open(StorageOptions(uri=str(Path(mcap).parent), storage_id='mcap'), ConverterOptions('', ''))
    counts, ticks, x = {}, [], []
    while reader.has_next():
        topic, data, _ = reader.read_next()
        counts[topic] = counts.get(topic, 0) + 1
        if topic == NS + '/microduck/robot_state':
            ticks.append(json.loads(deserialize_message(data, String).data)['t_ns'])
        elif topic == NS + '/microduck/odom':
            # The walk curves over time. Use the same initial 15 s as the short
            # regression test, since the robot can turn back on a long run.
            if args.steps <= 750 or counts.get(NS + '/clock', 0) < 750:
                x.append(deserialize_message(data, Odometry).pose.pose.position.x)
    steps = counts.get(NS + '/clock', 0)
    gaps = [(b - a) / 1e6 for a, b in zip(ticks, ticks[1:])]
    absent = [t for t in TOPICS if not counts.get(f'{NS}/{t}')]
    ok('every bridge topic is recorded', not absent, 'missing: ' + ' '.join(absent))
    # The raw frame goes first. Drops later in the same burst do not leave gaps in t_ns.
    streams = ['tf', *('microduck/' + t for t in ('joint_states', 'joint_targets', 'imu', 'odom',
                                                   'base_pose', 'clock', 'cmd_vel_applied'))]
    mismatches = {t: counts.get(f'{NS}/{t}', 0) for t in streams if counts.get(f'{NS}/{t}') != len(ticks)}
    ok('every state stream matches robot_state', not mismatches, f'{len(ticks)} frames, mismatches: {mismatches}')
    ok('session ran the requested ticks', steps == args.steps, f'{steps} /sim/clock')
    # The session enables robotd only after the bridge streams, so the first frame is recorded too.
    ok('robot_state count matches the ticks', args.steps <= len(ticks) <= args.steps + 5,
       f'{len(ticks)} robot_state for {steps} ticks')
    ok('no robotd frame is missing (t_ns steps <= 30 ms)', gaps and max(gaps) <= 30, f'max {max(gaps or [0]):.1f} ms')
    ok('the demo walks through cmd_vel', counts.get(NS + '/microduck/cmd_vel', 0) > 0 and x and x[-1] - x[0] > 0.2,
       f'dx={x[-1] - x[0]:.2f} m' if x else 'no odom')
    print(json.dumps(dict(passed=sum(map(bool, results)), failed=len(results) - sum(map(bool, results)))), flush=True)
    return 0 if all(results) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=['check', 'latency', 'session', 'observe'])
    parser.add_argument('--steps', type=int, default=1000, help='session: ticks at 50 Hz')
    parser.add_argument('bridge')
    parser.add_argument('--seconds', type=float, default=30)
    parser.add_argument('--legacy', help='directory holding robot/microduck/bridge.py of the rclpy bridge')
    parser.add_argument('--env', action='append', default=[], metavar='KEY=VALUE',
                        help='extra environment of the bridge only, e.g. ZENOH_CONFIG_OVERRIDE=...')
    args = parser.parse_args()
    if args.bridge == 'python' and not args.legacy:
        parser.error('python needs --legacy DIR')
    sys.exit({'check': check, 'latency': latency, 'session': session, 'observe': observe}[args.mode](args))


if __name__ == '__main__':
    main()
