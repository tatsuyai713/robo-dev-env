"""duck_bridge's safety rules, checked by what a fake robotd actually receives.

  python3 -m tools.duck_bridge_rules BRIDGE [--only NAME ...]

Runs in robot-dev-robotd:local (ROS 2 Jazzy, rmw_zenoh) with a private Zenoh
router, like tools.duck_bridge_bench. robotd --sim cannot stall its state
stream, flap picked_up or report fallen on demand, so this suite replaces it
with a scriptable fake on a Unix socket that logs every request with a
monotonic time. Each check asserts on that log, never on the bridge's own
counters alone: a rule holds only if nothing unwanted reached robotd.
Derived from the attack harness of the second safety review (2026-12-17).
"""
import argparse
from contextlib import ExitStack, contextmanager
import json
import math
import os
import signal
import socket
import subprocess
import tempfile
import threading
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor
from geometry_msgs.msg import Twist
from std_msgs.msg import Bool, Float32, Float64MultiArray, String

from tools.duck_bridge_bench import router

NS = '/sim'
now = time.monotonic
# The bridge's documented defaults (safety.hpp Config).
HOLDOFF = 2.0
STATE_TIMEOUT = 0.2
HEAD_RANGES = [(-1.5707963267948966, 1.0471975511965976), (-1.5707963267949108, 1.5707963267948823),
               (-2.967059728390409, 2.9670597283903115), (-0.4363323129985753, 0.4363323129985895)]


class FakeRobotd:
    """Answers hello/subscribe/health/mode, streams robot.state at 50 Hz, logs everything."""

    def __init__(self, path):
        self.path = path
        self.log = []            # (t, connection, method, params)
        self.lock = threading.Lock()
        self.stream = True
        self.safety = dict(fallen=False, limp=False, picked_up=False)
        self.omit_picked_up = False
        self.api = 78
        self.skills = ['wave', 'dance']
        self.conns, self.subs = [], []
        self.n = 0
        if os.path.exists(path):
            os.unlink(path)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(path)
        self.server.listen(8)
        threading.Thread(target=self.accept, daemon=True).start()
        threading.Thread(target=self.streamer, daemon=True).start()

    def accept(self):
        while True:
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            with self.lock:
                self.n += 1
                n = self.n
                self.conns.append(c)
            threading.Thread(target=self.serve, args=(c, n), daemon=True).start()

    @staticmethod
    def send(c, obj):
        try:
            c.sendall((json.dumps(obj) + '\n').encode())
            return True
        except OSError:
            return False

    def serve(self, c, n):
        for line in c.makefile('rb'):
            try:
                req = json.loads(line, parse_constant=lambda name: float(name))
            except ValueError:
                req = dict(method='<invalid json>', params=line.decode(errors='replace'))
            m, p, i = req.get('method'), req.get('params'), req.get('id')
            with self.lock:
                self.log.append((now(), n, m, p))
            if i is None:
                continue
            if m == 'hello':
                result = dict(api_version=self.api)
            elif m == 'robot.subscribe':
                result = dict(accepted=True, skills=self.skills)
                with self.lock:
                    self.subs.append(c)
            elif m == 'robot.health':
                result = dict(battery=dict(volts=7.4, percent=80))
            elif m == 'robot.mode':
                result = dict(mode='walk')
            else:
                result = dict(accepted=True)
            if not self.send(c, dict(jsonrpc='2.0', id=i, result=result)):
                break  # like robotd: a reply that cannot be written ends the connection's handler
        with self.lock:
            if c in self.subs:
                self.subs.remove(c)

    def frame(self):
        safety = dict(self.safety, gain=1000)
        if self.omit_picked_up:
            safety.pop('picked_up')
        return dict(jsonrpc='2.0', method='robot.state', params=dict(
            t=0.0, t_ns=time.monotonic_ns(), joints=[0.0] * 15, targets=[0.0] * 15, policy='walk', safety=safety,
            move=dict(requested=[0, 0, 0], applied=[0, 0, 0], source=None, limited_by=[])))

    def streamer(self):
        while True:
            time.sleep(0.02)
            with self.lock:
                subs = list(self.subs) if self.stream else []
                frame = self.frame()
            for c in subs:
                self.send(c, frame)

    def drop_all(self):
        with self.lock:
            for c in self.conns:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                    c.close()
                except OSError:
                    pass
            self.conns, self.subs = [], []
            return self.n

    def calls(self, method, since=0.0):
        with self.lock:
            return [(t, n, p) for t, n, m, p in self.log if m == method and t >= since]

    def moves(self, since=0.0):
        return self.calls('robot.move', since)

    def everything(self, since=0.0):
        with self.lock:
            return [(t, n, m, p) for t, n, m, p in self.log if t >= since]


@contextmanager
def bridge_process(binary, log, **env):
    proc = subprocess.Popen([binary], env={**os.environ, **env}, stderr=log, start_new_session=True)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def nonzero(p):
    return any(abs(p[k]) > 0 for k in ('vx', 'vy', 'vyaw'))


class Attacker:
    def __init__(self):
        self.node = rclpy.create_node('duck_bridge_rules', namespace=NS)
        self.cmd = self.node.create_publisher(Twist, 'microduck/cmd_vel', 10)
        self.sdk = self.node.create_publisher(Twist, 'microduck/sdk/cmd_vel', 10)
        self.head = self.node.create_publisher(Float64MultiArray, 'microduck/cmd_head', 10)
        self.mouth = self.node.create_publisher(Float32, 'microduck/cmd_mouth', 10)
        self.skill = self.node.create_publisher(String, 'microduck/cmd_skill', 10)
        self.enable = self.node.create_publisher(Bool, 'microduck/cmd_enable', 10)
        self.status = {}
        self.node.create_subscription(String, 'microduck/status', lambda m: self.status.update(json.loads(m.data)), 10)
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)
        threading.Thread(target=self.executor.spin, daemon=True).start()
        self.stream_value = None
        self.stream_stop = threading.Event()
        threading.Thread(target=self.streamer, daemon=True).start()

    def twist(self, vx, vy=0.0, wz=0.0, sdk=False):
        m = Twist()
        m.linear.x, m.linear.y, m.angular.z = float(vx), float(vy), float(wz)
        (self.sdk if sdk else self.cmd).publish(m)

    def streamer(self):
        """The blind node: publishes stream_value at 20 Hz while it is not None."""
        while not self.stream_stop.is_set():
            if self.stream_value is not None:
                self.twist(self.stream_value)
            time.sleep(0.05)

    def blocked(self):
        return self.status.get('motion_blocked')

    def wait_status(self, predicate, timeout, what):
        deadline = now() + timeout
        while now() < deadline:
            if self.status and predicate(self.status):
                return True
            time.sleep(0.02)
        raise AssertionError(f'timed out waiting for {what}; status {json.dumps(self.status)[:400]}')

    def close(self):
        self.stream_stop.set()
        self.executor.shutdown()
        self.node.destroy_node()


def run(args):
    results = []

    def ok(name, cond, detail=''):
        results.append(dict(name=name, ok=bool(cond), detail=detail))
        print(('PASS ' if cond else 'FAIL ') + name + (f' ({detail})' if detail else ''), flush=True)

    def wanted(name):
        return not args.only or name in args.only

    work = tempfile.mkdtemp(prefix='duck-bridge-rules-')
    sock = os.path.join(work, 'robotd.sock')
    log = open(os.path.join(work, 'bridge.log'), 'w')
    with ExitStack() as stack:
        stack.enter_context(router())
        fake = FakeRobotd(sock)
        fake.stream = False
        env = dict(DUCK_NAMESPACE=NS, MICRODUCK_SOCKET=sock,
                   LD_LIBRARY_PATH='/tools/native:' + os.environ.get('LD_LIBRARY_PATH', ''))
        bridge = stack.enter_context(bridge_process(args.bridge, log, **env))
        rclpy.init()
        a = Attacker()
        stack.callback(rclpy.shutdown)
        stack.callback(a.close)
        a.wait_status(lambda s: s['bridge']['connected'] is not None, 30, 'bridge status')
        deadline = now() + 20
        while now() < deadline and not fake.calls('robot.subscribe'):
            time.sleep(0.05)
        time.sleep(1.0)  # discovery

        # R1: no state yet -> nothing moves, zero is absorbed silently.
        t0 = now()
        a.stream_value = 0.3
        time.sleep(1.0)
        a.stream_value = None
        moves = fake.moves(t0)
        ok('no robot.move of any kind before the first robot.state', not moves and a.blocked() == 'no_state',
           f'{len(moves)} moves, motion_blocked={a.blocked()}')

        # R2: first state -> 2 s hold-off, then re-arm; a blind stream never restarts the robot.
        a.stream_value = 0.3
        fake.stream = True
        first = now()
        a.wait_status(lambda s: s['motion_blocked'] == 'hold_off', 3, 'hold_off')
        a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 1, 'rearm')
        cleared = now() - first
        time.sleep(1.5)
        moves = [p for _, _, p in fake.moves(t0) if nonzero(p)]
        ok('after the first state: hold-off, then a running stream is not forwarded until a zero',
           not moves and 1.8 < cleared < 2.6, f'{len(moves)} non-zero moves; rearm after {cleared:.2f} s')
        a.stream_value = None
        a.twist(0.0)
        a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed after a zero')
        t1 = now()
        a.stream_value = 0.25
        time.sleep(0.5)
        moves = [p for _, _, p in fake.moves(t1) if nonzero(p)]
        ok('a zero cmd_vel re-arms, then cmd_vel is forwarded exactly', moves and all(
            p == dict(vx=0.25, vy=0, vyaw=0) for p in moves), f'{len(moves)} moves, first {moves[:1]}')

        if wanted('stale'):
            # R3: state stalls while moving -> one zero within the window, then nothing.
            fake.stream = False
            stalled = now()
            time.sleep(2.0)
            after = fake.moves(stalled)
            zeros = [round((t - stalled) * 1000) for t, _, p in after if not nonzero(p)]
            late = [p for t, _, p in after if nonzero(p) and t > stalled + STATE_TIMEOUT + 0.06]
            ok('stale state while moving: one zero before robotd\'s 500 ms deadman, nothing after',
               zeros and zeros[0] < 400 and not late and a.blocked() == 'stale_state',
               f'zero at {zeros[:3]} ms, {len(late)} late non-zero moves, motion_blocked={a.blocked()}')
            fake.stream = True
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 2, 'rearm after stale')
            moves = [p for _, _, p in fake.moves(stalled) if nonzero(p) and _ > stalled + 0.3]
            ok('state back: the blind stream still does not restart the robot', not moves, f'{len(moves)} moves')
            a.stream_value = None
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed')

        if wanted('pickup'):
            # R4: picked up while moving, flapping, set down, blind stream, cooperating re-arm.
            a.stream_value = 0.3
            time.sleep(0.5)
            held = now()
            fake.safety['picked_up'] = True
            time.sleep(0.6)
            zeros = [round((t - held) * 1000) for t, _, p in fake.moves(held) if not nonzero(p)]
            for _ in range(6):  # 2-frame blips of "put down"
                fake.safety['picked_up'] = False
                time.sleep(0.045)
                fake.safety['picked_up'] = True
                time.sleep(0.5)
            leaked = [p for t, _, p in fake.moves(held) if nonzero(p) and t > held + 0.1]
            ok('picked_up: one zero at once, and 6 two-frame flaps release nothing',
               zeros and zeros[0] < 100 and not leaked, f'zero at {zeros[:2]} ms; {len(leaked)} non-zero moves')
            down = now()
            fake.safety['picked_up'] = False
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 1, 'rearm after set-down')
            time.sleep(1.0)
            leaked = [p for t, _, p in fake.moves(down) if nonzero(p)]
            ok('set down: a node still streaming 0.3 m/s does not walk off by itself', not leaked,
               f'{len(leaked)} non-zero moves in {now() - down:.1f} s')
            a.stream_value = None
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed')
            t2 = now()
            a.stream_value = 0.3
            time.sleep(0.4)
            ok('the cooperating node re-arms with one zero and resumes',
               [p for _, _, p in fake.moves(t2) if nonzero(p)], '')

        if wanted('values'):
            # R5: NaN/inf never reach robotd, whatever is interleaved.
            a.stream_value = None
            time.sleep(0.4)
            t3 = now()
            for i in range(40):
                a.twist(0.1)
                a.twist(math.nan)
                a.twist(0.0, wz=math.inf)
                a.twist(-math.inf)
                time.sleep(0.025)
            time.sleep(0.4)
            sent = fake.moves(t3)
            bad = [p for _, _, p in sent if not all(isinstance(p[k], (int, float)) and math.isfinite(p[k])
                                                     for k in ('vx', 'vy', 'vyaw'))
                   or p['vx'] not in (0.1, 0) or p['vy'] or p['vyaw']]
            invalid = [m for _, _, m, _ in fake.everything(t3) if m == '<invalid json>']
            ok('NaN and inf cmd_vel never reach robotd (every move is exactly 0.1 or zero)',
               sent and not bad and not invalid, f'{len(sent)} moves, {len(bad)} bad, {len(invalid)} unparsable')

            # Even unused Twist axes must not conceal a malformed command.
            for axis, value in [('linear.z', math.nan), ('angular.x', math.inf), ('angular.y', -math.inf)]:
                msg = Twist()
                msg.linear.x = 0.17
                vector, field = axis.split('.')
                setattr(getattr(msg, vector), field, value)
                started = now()
                rejected = a.status['bridge']['rejected']
                for _ in range(12):
                    a.cmd.publish(msg)
                    time.sleep(0.05)
                leaks = [p for _, _, p in fake.moves(started) if nonzero(p)]
                delta = a.status['bridge']['rejected'] - rejected
                ok(f'non-finite {axis} blocks forward motion', not leaks and delta > 0,
                   f'{len(leaks)} leaked, rejected +{delta}')

        if wanted('head'):
            # R6: head clamped to the joint ranges, exact values; mouth to 0..1.
            t4 = now()
            a.head.publish(Float64MultiArray(data=[1e300, -50.0, 3.0e10, -1.0]))
            time.sleep(0.2)
            a.head.publish(Float64MultiArray(data=[0.1, 0.2, 0.3, -0.2]))
            time.sleep(0.2)
            a.head.publish(Float64MultiArray(data=[0.0, 0.0, math.nan, 0.0]))
            a.head.publish(Float64MultiArray(data=[0.0, 0.0, 0.0]))
            a.mouth.publish(Float32(data=7.0))
            time.sleep(0.3)
            heads = [p for _, _, p in fake.calls('robot.head', t4)]
            clamped = dict(neck_pitch=HEAD_RANGES[0][1], head_pitch=HEAD_RANGES[1][0],
                           head_yaw=HEAD_RANGES[2][1], head_roll=HEAD_RANGES[3][0])
            exact = dict(neck_pitch=0.1, head_pitch=0.2, head_yaw=0.3, head_roll=-0.2)
            close = lambda p, q: all(abs(p[k] - q[k]) < 1e-8 for k in q)
            ok('cmd_head: out-of-range values clamped to the joint ranges, in-range values exact, NaN/shape refused',
               len(heads) == 2 and close(heads[0], clamped) and close(heads[1], exact), str(heads))
            mouths = [p for _, _, p in fake.calls('robot.mouth', t4)]
            ok('cmd_mouth clamped to 0..1', mouths == [dict(open=1)], str(mouths))

        if wanted('skill'):
            # R7: an allowed skill is relayed, a disallowed one is not; nothing while fallen.
            t5 = now()
            for name in ['wave', 'nope', 'wave","x":"y', 'robot.relax', '', 'x' * 49]:
                a.skill.publish(String(data=name))
                time.sleep(0.15)
            done = [p for _, _, p in fake.calls('robot.do', t5)]
            ok('cmd_skill: the robotd-listed skill is relayed once, the others never', done == [dict(skill='wave')],
               str(done))

        if wanted('fallen'):
            fake.safety['fallen'] = True
            time.sleep(0.2)
            t6 = now()
            a.skill.publish(String(data='wave'))
            a.enable.publish(Bool(data=True))
            time.sleep(0.4)
            ok('while fallen: cmd_skill and cmd_enable true are not relayed',
               not fake.calls('robot.do', t6) and not fake.calls('robot.enable', t6),
               f'do={fake.calls("robot.do", t6)} enable={fake.calls("robot.enable", t6)}')
            a.enable.publish(Bool(data=False))
            time.sleep(0.3)
            ok('while fallen: cmd_enable false is relayed', [p for _, _, p in fake.calls('robot.enable', t6)] ==
               [dict(on=False)], str(fake.calls('robot.enable', t6)))
            fake.safety['fallen'] = False
            a.wait_status(lambda s: not s['fallen'], 2, 'fallen to clear')
            a.enable.publish(Bool(data=True))  # clear the latch for the next check
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 2, 'rearm after fallen')
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed')

        if wanted('limp'):
            fake.safety['limp'] = True
            a.wait_status(lambda s: s['motion_blocked'] == 'limp', 2, 'limp')
            start = now()
            for _ in range(8):
                a.twist(0.2)
                a.skill.publish(String(data='wave'))
                a.head.publish(Float64MultiArray(data=[0., 0., 0., 0.1]))
                a.mouth.publish(Float32(data=0.7))
                time.sleep(0.05)
            leaked = [m for _, _, m, p in fake.everything(start)
                      if m in ('robot.head', 'robot.mouth', 'robot.do') or (m == 'robot.move' and nonzero(p))]
            ok('limp blocks motion, head, mouth and skills', not leaked, str(leaked))
            fake.safety['limp'] = False
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 2, 'rearm after limp')
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed')

        if wanted('enable'):
            # R8: enable false while a publisher keeps going: zero first, then nothing until enable true + zero.
            a.stream_value = 0.3
            time.sleep(0.5)
            t7 = now()
            a.enable.publish(Bool(data=False))
            time.sleep(1.5)
            calls = [(t, m, p) for t, _, m, p in fake.everything(t7) if m in ('robot.move', 'robot.enable')]
            first_enable = next((i for i, c in enumerate(calls) if c[1] == 'robot.enable'), None)
            after = [c for c in calls[(first_enable or 0) + 1:] if c[1] == 'robot.move' and nonzero(c[2])]
            ok('cmd_enable false: a zero move goes first, then the running publisher is not relayed',
               first_enable and calls[first_enable - 1][1] == 'robot.move' and not nonzero(calls[first_enable - 1][2])
               and not after and a.blocked() == 'disabled', f'{len(after)} non-zero moves after; {a.blocked()}')
            t8 = now()
            a.enable.publish(Bool(data=True))
            time.sleep(1.0)
            moves = [p for _, _, p in fake.moves(t8) if nonzero(p)]
            ok('cmd_enable true is relayed, and the blind stream still needs a re-arm',
               fake.calls('robot.enable', t8) and not moves and a.blocked() == 'rearm', f'{len(moves)} moves')
            a.stream_value = None
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed')

        if wanted('sources'):
            # R9: two topics, and the sdk/cmd_vel alias.
            time.sleep(0.4)
            t9 = now()
            # Confirm a new command at robotd, not a cached holder from an earlier test.
            deadline = now() + 3
            while now() < deadline:
                a.twist(0.2)
                time.sleep(0.05)
                if any(p['vx'] == 0.2 for _, _, p in fake.moves(t9)):
                    break
            else:
                raise AssertionError('robotd did not confirm the first cmd_vel source')
            for _ in range(20):
                a.twist(0.2)
                a.twist(-0.2, sdk=True)
                time.sleep(0.05)
            vx = [p['vx'] for _, _, p in fake.moves(t9)]
            ok('two topics: only the first holder\'s values reach robotd', vx and all(v in (0.2, 0) for v in vx),
               f'{vx[:8]}')
            time.sleep(0.5)
            t10 = now()
            for _ in range(10):
                a.twist(0.15, sdk=True)
                time.sleep(0.05)
            vx = [p['vx'] for _, _, p in fake.moves(t10) if nonzero(p)]
            ok('microduck/sdk/cmd_vel drives once cmd_vel is silent (legacy alias)', vx and set(vx) == {0.15}, f'{vx[:5]}')
            time.sleep(0.5)

        if wanted('watchdog'):
            a.stream_value = 0.2
            time.sleep(0.5)
            a.stream_value = None
            last = now()
            time.sleep(0.8)
            zeros = [round((t - last) * 1000) for t, _, p in fake.moves(last) if not nonzero(p)]
            ok('publisher stops: one zero about 300 ms later', len(zeros) == 1 and 250 < zeros[0] < 450, str(zeros))

        if wanted('disconnect'):
            a.stream_value = 0.3
            time.sleep(0.5)
            t11 = now()
            previous = fake.drop_all()
            time.sleep(1.5)
            # Old sockets may still drain buffered input after shutdown. Check
            # the handshake on *each* new connection, including its first move.
            first = {}
            moves = []
            for t, n, method, params in fake.everything(t11):
                if n > previous:
                    first.setdefault(n, method)
                if method == 'robot.move' and nonzero(params) and (n > previous or t > t11 + 0.2):
                    moves.append(params)
            ok('robotd drops the connection: the bridge reconnects with hello first and waits for a re-arm',
               len(first) >= 2 and all(m == 'hello' for m in first.values()) and not moves,
               f'first calls {first}, {len(moves)} non-zero moves after reconnect, motion_blocked={a.blocked()}')
            a.stream_value = None
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 2, 'rearm after disconnect')
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, HOLDOFF + 2, 'armed')

        if wanted('restart'):
            # Remove the listener as well as the connections. The replacement
            # starts with no client identity, subscriptions or command history.
            a.stream_value = 0.2
            time.sleep(0.6)
            assert any(nonzero(p) for _, _, p in fake.moves(now() - 0.4))
            os.unlink(sock)
            fake.server.close()
            fake.drop_all()
            a.wait_status(lambda s: not s['bridge']['connected'], 3, 'disconnected')
            fake = FakeRobotd(sock)
            a.wait_status(lambda s: s['motion_blocked'] == 'hold_off', 5, 'restart hold-off')
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 2, 'restart rearm')
            time.sleep(0.5)
            ok('fresh robotd requires rearm even under continuous input',
               fake.calls('hello') and fake.calls('robot.subscribe') and not fake.calls('robot.enable')
               and not any(nonzero(p) for _, _, p in fake.moves()))
            a.stream_value = None
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed after restart')

        if wanted('kill'):
            a.stream_value = 0.2
            time.sleep(0.6)
            start = now()
            moving = any(nonzero(p) for _, _, p in fake.moves(start - 0.4))
            bridge.kill()
            bridge.wait(timeout=5)
            stopped = now()
            time.sleep(0.6)
            silent = not fake.moves(stopped)
            bridge = stack.enter_context(bridge_process(args.bridge, log, **env))
            a.wait_status(lambda s: s['motion_blocked'] == 'hold_off', 5, 'new bridge hold-off')
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm', HOLDOFF + 2, 'new bridge rearm')
            time.sleep(0.5)
            ok('SIGKILL interrupts a moving bridge; restarting does not resume the old stream',
               moving and silent and fake.calls('hello', stopped)
               and not any(nonzero(p) for _, _, p in fake.moves(stopped)))
            a.stream_value = None
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed after bridge restart')

        if wanted('api'):
            # R10: API skew is reported, not refused; a missing safety field is.
            fake.api = 77
            fake.drop_all()
            a.wait_status(lambda s: s['api_version'] == 77, 5, 'api 77')
            ok('robotd API 77: status reports api_mismatch', a.status.get('api_mismatch') is True, '')
            fake.api = 78
            fake.omit_picked_up = True
            time.sleep(0.3)
            t12 = now()
            a.stream_value = 0.3
            time.sleep(1.0)
            moves = [p for _, _, p in fake.moves(t12) if nonzero(p)]
            ok('robot.state without safety.picked_up: motion held as safety_unknown',
               not moves and a.blocked() == 'safety_unknown', f'{len(moves)} moves, {a.blocked()}')
            a.stream_value = None
            fake.omit_picked_up = False
            fake.drop_all()
            a.wait_status(lambda s: s['motion_blocked'] == 'rearm' and s['api_version'] == 78, HOLDOFF + 3, 'rearm')
            a.twist(0.0)
            a.wait_status(lambda s: s['motion_blocked'] is None, 2, 'armed')

        # R11: SIGTERM while moving -> hello, then zero, on the shutdown connection.
        a.stream_value = 0.2
        time.sleep(0.6)
        t13 = now()
        bridge.send_signal(signal.SIGTERM)
        bridge.wait(timeout=8)
        a.stream_value = None
        calls = [(n, m, p) for _, n, m, p in fake.everything(t13) if m in ('hello', 'robot.move')]
        last_conn = max((n for n, _, _ in calls), default=None)
        on_last = [(m, p) for n, m, p in calls if n == last_conn]
        ok('SIGTERM while moving: a new connection says hello, then sends zero; exit 0',
           bridge.returncode == 0 and len(on_last) >= 2 and on_last[0][0] == 'hello'
           and on_last[-1] == ('robot.move', dict(vx=0, vy=0, vyaw=0)), f'rc={bridge.returncode} {on_last[:3]}')
    log.close()
    if any(not r['ok'] for r in results):
        print(open(os.path.join(work, 'bridge.log')).read()[-6000:], flush=True)
    failed = [r for r in results if not r['ok']]
    print(json.dumps(dict(passed=len(results) - len(failed), failed=len(failed))), flush=True)
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('bridge')
    parser.add_argument('--only', nargs='*', default=[],
                        help='stale pickup values head skill fallen limp enable sources watchdog disconnect restart kill api')
    raise SystemExit(run(parser.parse_args()))


if __name__ == '__main__':
    main()
