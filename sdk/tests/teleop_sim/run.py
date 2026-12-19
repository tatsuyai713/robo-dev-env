"""Manual SIM test of s1 teleop / duck teleop through a pseudo-terminal (run.sh starts it). The robot is not used.

1. key-repeat drive: one 'w', the keyboard's repeat delay, then a repeat every 33 ms for a while, then nothing.
   The robot must have moved (odom), and must be still within 1 s of the last key.
2. Space: hold 'w' again, press Space while it repeats is not tested here (unit test); here: 'q' quits cleanly,
   the terminal mode is restored and the motion permission released.
3. SIGKILL: hold 'w' and kill teleop with SIGKILL while it drives. The robot must stop within the robot-side
   watchdogs (S1 SIM: the lease is unlocked at once, 0.1 s check + 200 ms wheel watchdog; Microduck: duck_bridge
   sends a zero 300 ms after the last cmd_vel).
The SIM is kept running by this script (S1: its own hold of the resident SIM; Microduck: duck bridge start --sim),
so that killing teleop does not also end the SIM. Prints MEASURED lines and exits non-zero on failure.
"""
import json
import math
import os
import pty
import re
import select
import signal
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK/'tools'))
ROBOT = sys.argv[1]
assert ROBOT in ('s1', 'duck')
TOPIC = '/sim/odom' if ROBOT == 's1' else '/sim/microduck/odom'
STILL = 0.03 if ROBOT == 's1' else 0.05   # m/s; a walking robot sways
DRIVE_S = float(os.environ.get('TELEOP_DRIVE_S', '2.0' if ROBOT == 's1' else '5.0'))


class Odom:
    def __init__(self):
        import rclpy
        from rclpy.node import Node
        from rclpy.qos import qos_profile_sensor_data
        from nav_msgs.msg import Odometry
        rclpy.init(args=['--ros-args', '--disable-rosout-logs'])
        self.node = Node(f'teleop_test_{os.getpid()}')
        self.samples = []  # (monotonic, x, y, speed)
        self.lock = threading.Lock()
        self.node.create_subscription(Odometry, TOPIC, self.receive, qos_profile_sensor_data)
        self.thread = threading.Thread(target=rclpy.spin, args=(self.node,), daemon=True)
        self.thread.start()

    def receive(self, msg):
        p, t = msg.pose.pose.position, msg.twist.twist
        with self.lock:
            self.samples.append((time.monotonic(), p.x, p.y, math.hypot(t.linear.x, t.linear.y)))

    def last(self):
        with self.lock:
            return self.samples[-1] if self.samples else None

    def since(self, t0):
        with self.lock:
            return [s for s in self.samples if s[0] >= t0]

    def speed(self, window=0.3):
        """S1: the odom twist. Microduck: the position change over the last window seconds (a walking
        robot's twist sways with every step)."""
        now = time.monotonic()
        if ROBOT == 's1':
            last = self.last()
            return last[3] if last and now-last[0] < 0.2 else None
        rows = self.since(now-window)
        if len(rows) < 2:
            return None
        (t0, x0, y0, _), (t1, x1, y1, _) = rows[0], rows[-1]
        return math.hypot(x1-x0, y1-y0)/max(t1-t0, 1e-3)


def settled_after(odom, t_ref, wait=3.0, tolerance=0.01):
    """Microduck: seconds from t_ref until the position stays within `tolerance` m of where it is `wait`
    seconds later (a walking robot sways, so its speed is a poor stop signal). Also the distance after t_ref."""
    time.sleep(max(0.0, t_ref+wait-time.monotonic()))
    rows = odom.since(t_ref)
    if len(rows) < 2:
        return None, None
    final = rows[-1]
    for i, (t, x, y, _) in enumerate(rows):
        if all(math.hypot(x2-final[1], y2-final[2]) < tolerance for _, x2, y2, _ in rows[i:]):
            return t-t_ref, math.hypot(final[1]-rows[0][1], final[2]-rows[0][2])
    return None, None


def stopped_after(odom, t_ref, timeout=4.0, hold=0.5):
    """Seconds from t_ref until the robot is still (None if never). S1: the odom twist stays below STILL for
    `hold` seconds. Microduck: settled_after."""
    if ROBOT == 'duck':
        return settled_after(odom, t_ref)[0]
    deadline = t_ref+timeout
    first = None
    while time.monotonic() < deadline+hold:
        v = odom.speed()
        now = time.monotonic()
        if v is not None and v < STILL:
            first = first or now
            if now-first >= hold:
                return first-t_ref
        else:
            first = None
        time.sleep(0.02)
    return None


class Teleop:
    def __init__(self, *args):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.pop('ROBOT_TELEOP_STAGE', None)
            os.execv(str(SDK/ROBOT), [ROBOT, 'teleop', '--sim', *args])
        self.output = b''
        import fcntl, struct
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 220, 0, 0))

    def read(self, seconds=0.0):
        end = time.monotonic()+seconds
        while True:
            r = select.select([self.fd], [], [], max(0.0, end-time.monotonic()))[0]
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.output += data
            elif time.monotonic() >= end:
                return

    def wait_for(self, text, seconds):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            self.read(0.1)
            if text.encode() in self.output:
                return True
            if self.exited() is not None:
                return False
        return False

    def send(self, data):
        os.write(self.fd, data.encode())

    def hold(self, key, seconds, delay=0.5, interval=0.033):
        """Like a held key: one character, the repeat delay, then repeats. Returns the time of the last one."""
        start = time.monotonic()
        self.send(key)
        last = start
        self.read(delay)
        while time.monotonic()-start < seconds:
            self.send(key)
            last = time.monotonic()
            self.read(interval)
        return last

    def exited(self):
        try:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            return -1
        if pid == 0:
            return None
        self.status = status
        return status

    def text(self):
        return self.output.decode('utf-8', 'replace')


def ok(name, condition, detail=''):
    print(('OK  ' if condition else 'NG  ')+name+(f'  ({detail})' if detail else ''), flush=True)
    if not condition:
        global FAILED
        FAILED = True


FAILED = False


def scenario(odom):
    t = Teleop()
    if not t.wait_for('Q:終了', 120):
        print(t.text()[-3000:])
        ok('teleop started', False)
        return
    ok('teleop started and shows the status line', True)
    t.read(1.0)
    before = odom.last()
    ok('odom received', before is not None)
    last = t.hold('w', DRIVE_S)
    after_keys = odom.last()
    latency = stopped_after(odom, last)
    end = odom.last()
    driven = math.hypot(end[1]-before[1], end[2]-before[2]) if before and end else 0.0
    peak = max((s[3] for s in odom.since(last-DRIVE_S)), default=0.0)
    print(f'MEASURED {ROBOT} key-repeat drive: {DRIVE_S:g} s held, displacement {driven:.3f} m, '
          f'peak odom speed {peak:.3f} m/s, stopped {latency if latency is None else round(latency, 3)} s after the last key'
          ,flush=True)
    ok('the robot moved while the key repeated', driven > (0.2 if ROBOT == 's1' else 0.05), f'{driven:.3f} m')
    ok('the robot stopped within 1.0 s of the last key', latency is not None and latency <= 1.0 + (0 if ROBOT == 's1' else 1.0),
       f'{latency}')
    # Space stops at once although the key still repeats? (terminal: the next repeat moves again; unit-tested)
    t.send('q')
    t.read(3)
    status = None
    for _ in range(100):
        status = t.exited()
        if status is not None:
            break
        t.read(0.1)
    ok('q ends teleop with status 0', status is not None and os.waitstatus_to_exitcode(status) == 0, t.text()[-300:].replace('\r', ' '))
    ok('the summary says the permission was returned', '走行許可を返しました' in t.text())
    ok('the cursor is shown again (terminal restored)', '\x1b[?25h' in t.text())
    # SIGKILL while driving
    t = Teleop()
    if not t.wait_for('Q:終了', 60):
        ok('second teleop started', False, t.text()[-500:])
        return
    t.read(1.0)
    start = time.monotonic()
    t.send('w')
    t.read(0.5)
    while time.monotonic()-start < DRIVE_S:
        t.send('w')
        t.read(0.033)
    moving = odom.speed()
    os.kill(t.pid, signal.SIGKILL)
    killed = time.monotonic()
    os.waitpid(t.pid, 0)
    latency = stopped_after(odom, killed)
    if ROBOT == 's1':  # what a killed teleop leaves: a hold file of a dead PID (counts for nothing)
        import s1_sim_units as su
        (su.HOLDS/str(t.pid)).unlink(missing_ok=True)
    print(f'MEASURED {ROBOT} SIGKILL while driving at {moving if moving is None else round(moving, 3)} m/s: '
          f'stopped {latency if latency is None else round(latency, 3)} s after the kill'
          ,flush=True)
    ok('moving before the kill', moving is not None and moving > STILL, f'{moving}')
    time.sleep(0.5)
    left = subprocess.run(['pgrep', '-f', f'robot_teleop.py {ROBOT} '], capture_output=True, text=True).stdout.split()
    ok('no teleop process is left after SIGKILL', not left, ' '.join(left))
    limit = 1.0 if ROBOT == 's1' else 2.0
    ok(f'stopped within {limit} s of SIGKILL (robot-side watchdogs)', latency is not None and latency <= limit, f'{latency}')
    if ROBOT == 's1':
        import s1_sim_units as su
        from robot_teleop import other_lease_open
        time.sleep(0.5)
        ok('the killed lease grants nothing (unlocked)', not other_lease_open(su.LEASES))


def keep_sim():
    """Keep the SIM running for the test. Returns a cleanup function."""
    if ROBOT == 's1':
        import s1_sim_units as su
        if not su.driver_running():
            print('starting the resident S1 SIM for the test', flush=True)
            hold = su.ready(240)
        else:
            su.HOLDS.mkdir(parents=True, exist_ok=True)
            hold = su.HOLDS/str(os.getpid())
        stop = threading.Event()
        def renew():
            while not stop.wait(10):
                hold.write_text(str(time.time()+60))
        hold.write_text(str(time.time()+60))
        threading.Thread(target=renew, daemon=True).start()
        return lambda: (stop.set(), hold.unlink(missing_ok=True))
    import duck_sim_units as du
    started = du.container() is None
    if started:
        print('starting the Microduck SIM (duck bridge start --sim) for the test', flush=True)
        subprocess.run([str(SDK/'duck'), 'bridge', 'start', '--sim'], check=True)
    def cleanup():
        if started:
            subprocess.run([str(SDK/'duck'), 'bridge', 'stop', '--sim'], check=False)
    return cleanup


def main():
    cleanup = keep_sim()
    try:
        odom = Odom()
        deadline = time.monotonic()+90
        while odom.last() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        if ROBOT == 'duck':
            time.sleep(5)  # stand-up and the 2 s hold-off after the start
        scenario(odom)
    finally:
        cleanup()
    print('RESULT', 'NG' if FAILED else 'OK', flush=True)
    os._exit(1 if FAILED else 0)  # no ROS teardown races with the spinning thread


if __name__ == '__main__':
    main()
