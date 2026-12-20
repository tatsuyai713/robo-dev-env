"""s1 teleop / duck teleop: drive the robot (or its SIM) from the keyboard in a terminal.

Nothing new runs on the robot. The commands go to the same topics apps use (S1: cmd_vel and cmd_gimbal;
Microduck: microduck/sdk/cmd_vel, microduck/cmd_head, microduck/cmd_mouth) at 20 Hz, and the motion
permission is the one the other commands take:

  S1 robot      the bench lease: BENCH_KEEP every 0.1 s over the paired TLS connection (as s1 bench),
                with the per-robot project lock, so s1 bench / --supervised cannot run at the same time.
  S1 SIM        a lease file of the resident SIM (s1_sim_units.Lease, as --supervised --sim), plus a hold
                that keeps the resident SIM running while teleop runs (and starts it with --start/--live/--world).
  Microduck     no lease exists: duck_bridge forwards cmd_vel only with a fresh robot.state, re-armed by a zero,
                and stops 300 ms after the last command. teleop streams zeros while idle and takes a lock so
                that only one teleop drives.

The process runs in the KDE desktop container (the host re-enters it through scripts/workspace), with ROS 2
sourced by the launcher stage below. Keys and timing: teleop_core.py.
"""
import argparse
from contextlib import ExitStack
import fcntl
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

SDK = Path(__file__).resolve().parents[1]
if SDK != Path('/sdk') and Path('/sdk/tools').is_dir() and os.path.samefile(SDK, '/sdk'):
    SDK = Path('/sdk')  # the desktop mounts the checkout twice (as sdk/s1 does)
sys.path.insert(0, str(SDK/'tools'))
import teleop_core as core
import s1_world_options

INSIDE = SDK == Path('/sdk')
HOST_LOCK = 'ROBOT_TELEOP_HOST_LOCK'
DEV = Path('/robo-dev-env/dev-env') if INSIDE else SDK.parent/'dev-env'
ART = DEV/'artifacts'
WS = DEV/'scripts/workspace'
STAGE = 'ROBOT_TELEOP_STAGE'
CLI = {'s1': 's1', 'duck': 'duck'}
NAME = {'s1': 'S1', 'duck': 'Microduck'}
# Topics whose publishers would also drive the robot while teleop holds the permission (S1: one per robot).
S1_DRIVE_TOPICS = ('cmd_vel', 'sdk/cmd_wheels', 'cmd_gimbal', 'local/follow_rates')
DUCK_DRIVE_TOPICS = ('microduck/cmd_vel', 'microduck/sdk/cmd_vel')
BLOCKED = {'no_state': '状態なし', 'stale_state': '状態が古い', 'safety_unknown': '安全状態が不明',
           'picked_up': '持ち上げ中', 'fallen': '転倒', 'limp': '脱力', 'disabled': '無効（cmd_enable false）',
           'hold_off': '再開待ち（2 秒）', 'rearm': '再開の合図待ち'}


class Refusal(Exception):
    """A clean refusal: the message is shown as is, nothing has moved."""


# ---- arguments ----------------------------------------------------------------------------------

def parser(robot):
    p = argparse.ArgumentParser(
        prog=f'{CLI[robot]} teleop',
        description=(f'{NAME[robot]} をキーボードで手動操縦します（押している間だけ動く。Space で停止、Q か Ctrl+C で終了）。'
                     '--sim は PC の SIM、付けなければ実機です。実機では車輪が動くので、確認のうえ --yes か Yes の入力が必要です。'
                     ' キー: W/S 前後、A/D 旋回、Z/C 横移動、'
                     + ('I/J/K/L ジンバル' if robot == 's1' else 'I/J/K/L 頭、O 頭を正面、M 口')
                     + '、+/- 速さ。'),
        epilog='例: ' + (f'{CLI[robot]} teleop --sim --live（SIM と Lichtblick も起動）  '
                         f'{CLI[robot]} teleop --sim（動いている SIM を操縦）  {CLI[robot]} teleop --yes（実機）'))
    p.add_argument('target', nargs='?', metavar='ID' if robot == 's1' else 'USER@HOST',
                   help='実機の指定（省略時は選択中の機体）')
    p.add_argument('--sim', action='store_true', help='PC の SIM を操縦する')
    p.add_argument('--start', action='store_true', help='--sim: SIM が動いていなければ起動し、終了時に止める')
    p.add_argument('--live', action='store_true', help='Lichtblick で見る（--sim では SIM が動いていなければ起動）')
    p.add_argument('--record', action='store_true', help='操縦中を MCAP に記録する（s1 record / duck record と同じ）')
    if robot == 's1':
        s1_world_options.add_arguments(p)
    p.add_argument('--yes', action='store_true', help='実機: 確認の入力を省く（周囲の安全を確かめたうえで）')
    p.add_argument('--joy', nargs='?', const='auto', metavar='DEVICE',
                   help='ゲームパッドも使う（/dev/input/jsN。LB を押している間だけ動く）')
    p.add_argument('--level', type=int, metavar='N', help='最初の速さの段階（1 から。既定 %d）'
                   % (core.PROFILES[robot].default_level+1))
    p.add_argument('--repeat-delay', type=float, metavar='SEC',
                   help='押し始めに動き続ける秒数（キーリピートが始まるまで。既定 0.6、0.2〜1.0）')
    p.add_argument('--seconds', type=float, metavar='N', help='N 秒で自動的に終了する')
    return p


def check_args(robot, p, args):
    profile = core.PROFILES[robot]
    if args.sim and args.target:
        p.error('--sim のときは実機を指定しません')
    world = getattr(args, 'world', None)
    if not args.sim and (args.start or world or getattr(args, 'world_file', None)):
        p.error('--start と --world は --sim と一緒に指定します')
    if robot == 's1':
        s1_world_options.validate(p, args)
    if args.level is not None and not 1 <= args.level <= len(profile.levels):
        p.error(f'--level は 1〜{len(profile.levels)} で指定してください')
    if args.repeat_delay is not None and not 0.2 <= args.repeat_delay <= 1.0:
        p.error('--repeat-delay は 0.2〜1.0 秒で指定してください')
    if args.seconds is not None and not 0 < args.seconds <= 86400:
        p.error('--seconds は 0 より大きく 86400 以下で指定してください')


# ---- stage 1: the right container, a terminal, the ROS environment ----------------------------------

def tty_ready():
    return sys.stdin.isatty() and sys.stdout.isatty()


def enter_desktop(robot, argv):
    """On the host: run the same command in the KDE desktop container, with this terminal.

    docker exec does not end the command inside when this side is killed or its terminal closes. So this process
    stays as the parent and holds a lock on a file of the shared artifacts folder; teleop inside checks it every
    tick (HostLink) and stops, as on Q, as soon as the lock is gone."""
    if not subprocess.run([str(WS), 'ps', '-q', 'desktop'], capture_output=True, text=True).stdout.strip():
        raise Refusal('KDE の開発デスクトップが動いていません。リポジトリ直下で ./dev-env/scripts/run-dev gui を実行してから、'
                      'もう一度実行してください（teleop はデスクトップのコンテナで動きます）。')
    user = os.environ.get('USER') or subprocess.run(['id', '-un'], capture_output=True, text=True).stdout.strip()
    folder = ART/'teleop'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/f'host-{os.getpid()}.lock'
    with path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        inside = Path('/robo-dev-env/dev-env/artifacts/teleop')/path.name
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches teleop inside through the terminal
        try:
            return subprocess.call([str(WS), 'exec', '--user', user, '-e', f'{HOST_LOCK}={inside}', 'desktop',
                                    f'/sdk/{CLI[robot]}', 'teleop', *argv])
        finally:
            path.unlink(missing_ok=True)


class HostLink:
    """Inside the desktop, started from the host: alive while the host side holds its lock."""

    def __init__(self, path):
        self.path = path
        self.checked = 0.0
        self.gone = False

    def alive(self, now):
        if self.path is None or self.gone:
            return not self.gone
        if now-self.checked < 0.2:
            return True
        self.checked = now
        try:
            with open(self.path) as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
        except OSError:
            pass
        self.gone = True
        return False


def ros_environment(robot, args):
    """The environment of the ROS stage: the desktop graph for the SIM, the robot's peers for a robot."""
    env = dict(os.environ)
    env[STAGE] = 'ros'
    env['RMW_IMPLEMENTATION'] = 'rmw_zenoh_cpp'
    env.setdefault('RUST_LOG', 'warn,zenoh::net::runtime::orchestrator=error,zenoh_shm::watchdog=error,'
                               'zenoh::net::routing::dispatcher=error')
    env.pop('ROS_DOMAIN_ID', None)
    if args.sim:
        env.pop('ZENOH_CONFIG_OVERRIDE', None)  # the desktop router (ZENOH_SESSION_CONFIG_URI), as the SIM uses
        return env
    for key in ('ZENOH_CONNECT', 'ZENOH_ROUTER', 'ZENOH_SESSION_CONFIG_URI'):
        env.pop(key, None)
    env['ZENOH_ROUTER_CHECK_ATTEMPTS'] = '-1'
    if robot == 's1':
        sys.path.insert(0, str(SDK))
        from robot.s1.wifi import units
        resolved = subprocess.run([sys.executable, '-B', str(SDK/'robot/s1/wifi/units.py'), 'resolve',
                                   *([args.target] if args.target else [])], capture_output=True, text=True)
        uid = resolved.stdout.strip()
        if resolved.returncode or not uid:
            raise Refusal((resolved.stderr.strip() or 'S1 の機体が選ばれていません')
                          + '（s1 list で確かめ、s1 select ID で選びます。SIM なら --sim）')
        peers = units.robot_endpoints(uid)
        if not peers or not units.reachable_endpoints(peers, 2):
            raise Refusal(f'S1 {uid} に Wi-Fi で接続できません（{", ".join(peers) or "登録なし"}）。'
                          '電源、Wi-Fi、s1 wifi-status を確かめてください。')
        env['ZENOH_CONFIG_OVERRIDE'] = units.peer_config([uid])
        env['ROBOT_TELEOP_TARGET'] = uid
    else:
        import duck_peers
        target = args.target or duck_peers.selected_target(WORK)
        if not target:
            raise Refusal('Microduck が選ばれていません。duck teleop USER@HOST か、先に duck select USER@HOST を実行してください'
                          '（SIM なら --sim）。')
        try:
            peers = duck_peers.running_endpoints(target)
        except (RuntimeError, ValueError) as exc:
            raise Refusal(str(exc)) from None
        env['ZENOH_CONFIG_OVERRIDE'] = duck_peers.peer_config(peers)
        env['ROBOT_TELEOP_TARGET'] = target
    return env


WORK = Path('/robo-dev-env/workspace') if INSIDE else SDK.parent/'workspace'


def s1_overlay():
    out = Path(os.getenv('S1_ROS_WS') or ART/('s1-ros2-container-jazzy' if INSIDE else 's1-ros2-jazzy'))
    setup = out/'install/local_setup.bash'
    if not (out/'install/robomaster_msgs').is_dir():
        print('S1 のメッセージ型（robomaster_msgs）をビルドします（初回だけ）…', flush=True)
        subprocess.run([str(SDK/'s1'), 'ros2', 'build'], check=True)
    return setup


def stage1(robot, argv):
    p = parser(robot)
    args = p.parse_args(argv)
    check_args(robot, p, args)
    if not tty_ready():
        raise Refusal('キーボード操縦には端末（TTY）が必要です。パイプやスクリプト、ssh のコマンド指定からは使えません'
                      '（ssh では ssh -t を付けます）。')
    if not INSIDE:
        return enter_desktop(robot, argv)
    env = ros_environment(robot, args)
    overlay = s1_overlay() if robot == 's1' else ''
    script = ('source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash >/dev/null 2>&1 || exit 1; '
              '[[ -z $1 || ! -f $1 ]] || source "$1"; shift; exec /usr/bin/python3 -B "$@"')
    os.execve('/bin/bash', ['/bin/bash', '-c', script, 'teleop', str(overlay), __file__, robot, *argv], env)


# ---- motion permission ------------------------------------------------------------------------

def other_lease_open(folder, now=None):
    """A --supervised session of the resident S1 SIM holds the permission (as onboard.py _session_open)."""
    import stat
    now = time.monotonic() if now is None else now
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    for name in names:
        if not re.fullmatch('[1-9][0-9]{0,9}', name) or name == str(os.getpid()):
            continue
        try:
            fd = os.open(os.path.join(folder, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                continue
            try:
                stamp = float(os.pread(fd, 64, 0).decode('ascii'))
            except (OSError, ValueError):
                continue
            if not -0.05 <= now-stamp < 0.4:
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        finally:
            os.close(fd)
    return False


class S1SimPermission:
    label = 'SIM のリース'

    def acquire(self):
        import s1_sim_units as su
        if other_lease_open(su.LEASES):
            raise Refusal('ほかのセッション（s1 project start NAME --supervised --sim）が SIM の走行許可を持っています。'
                          'そちらを Ctrl+C で終えてから、もう一度実行してください。')
        self.lease = su.Lease()

    def keep(self, now):
        self.lease.refresh()
        return True

    def text(self, ok):
        return 'あり（SIM）' if ok else 'なし'

    def release(self):
        lease = getattr(self, 'lease', None)
        if lease is not None:
            lease.close()


class S1RobotPermission:
    """The bench lease of a real S1, as s1 bench: BENCH_KEEP every 0.1 s on its own TLS connection."""
    label = 'ベンチ許可'

    def __init__(self, uid):
        self.uid = uid
        self.error = None
        self.last_ok = 0.0
        self.stopping = threading.Event()
        self.stack = ExitStack()

    def acquire(self):
        sys.path.insert(0, str(SDK/'robot/s1/wifi'))
        import projects
        try:
            self.stack.enter_context(projects.locked(self.uid))
        except BlockingIOError:
            self.stack.close()
            raise Refusal('この機体はほかのセッション（s1 bench、s1 project start --supervised、deploy など）が使っています。'
                          'そちらを終えてから、もう一度実行してください。') from None
        try:
            self.agent = self.stack.enter_context(projects.connection(self.uid))
            reply = self.agent.request('BENCH_KEEP')
        except Exception as exc:
            self.stack.close()
            raise Refusal(f'機体と TLS で接続できませんでした（{exc}）。s1 wifi-status を確かめてください。') from None
        if reply != 'OK':
            self.stack.close()
            raise Refusal(f'機体が走行許可を拒否しました（{reply}）。非常停止中なら s1 estop status で確かめ、'
                          's1 estop reset で解除します。')
        self.last_ok = time.monotonic()
        self.thread = threading.Thread(target=self._keep, name='bench-lease', daemon=True)
        self.thread.start()

    def _keep(self):
        while not self.stopping.is_set():
            sent = time.monotonic()
            try:
                reply = self.agent.request('BENCH_KEEP')
            except Exception as exc:
                self.error = f'走行許可の更新に失敗しました（{exc}）'
                return
            if reply != 'OK':
                self.error = f'機体が走行許可の更新を拒否しました（{reply}。非常停止なら s1 estop status）'
                return
            self.last_ok = sent
            self.stopping.wait(max(0.0, 0.1-(time.monotonic()-sent)))

    def keep(self, now):
        # The robot's lease lasts 400 ms; stop commanding well before that when renewals stall.
        return self.error is None and now-self.last_ok < 0.35

    def text(self, ok):
        return 'あり（ベンチ）' if ok else 'なし'

    def release(self):
        self.stopping.set()
        thread = getattr(self, 'thread', None)
        if thread is not None:
            thread.join(2)
        self.stack.close()  # closing the TLS connection ends the lease at once


class DuckPermission:
    """Microduck has no lease. One teleop at a time (a lock), no other velocity publisher, a fresh state."""
    label = 'duck_bridge'

    def __init__(self, ros, sim):
        self.ros = ros
        self.sim = sim

    def acquire(self):
        pass

    def keep(self, now):
        return True

    def text(self, ok):
        status = self.ros.status
        if not status:
            return '状態待ち'
        blocked = status.get('motion_blocked')
        if blocked:
            return '停止中: '+BLOCKED.get(blocked, blocked)
        return '歩行可'

    def release(self):
        pass


def teleop_lock(robot):
    """One teleop per robot type on this PC (the SIM and a robot alike). Held until the process ends."""
    ART.mkdir(parents=True, exist_ok=True)
    lock = (ART/f'.{robot}-teleop.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise Refusal(f'ほかの {CLI[robot]} teleop が動いています。そちらを Q で終えてから、もう一度実行してください。') from None
    return lock


# ---- SIM -------------------------------------------------------------------------------------

def other_robot_sim(robot):
    sys.path.insert(1, str(SDK))
    from observation import observe
    other = 'microduck' if robot == 's1' else 's1'
    try:
        running = observe.sim_session(other) is not None or (other == 's1' and observe.held(ART/'.s1-sim.lock'))
    except Exception:
        return False
    return running


def wants_start(args):
    return args.start or args.live or bool(getattr(args, 'world', None))


class S1Sim:
    """The resident S1 SIM on the desktop graph. A hold keeps it running while teleop runs."""

    def __init__(self, args):
        import s1_sim_units as su
        sys.path.insert(1, str(SDK))
        from observation import observe
        self.su = su
        self.hold = None
        self.started = False
        self.stack = ExitStack()
        graph = observe.sim_session('s1')
        if graph == 'isolated':
            raise Refusal('動いている S1 の SIM は s1 sim / s1 lichtblick sim / s1 demo の一時実行で、専用の ROS 2 グラフにいるため'
                          '操縦できません。それを Ctrl+C で終え、s1 teleop --sim --live で SIM ごと起動してください。')
        running = su.driver_running()
        if not running and not wants_start(args):
            raise Refusal('S1 の SIM が動いていません。SIM ごと起動して操縦するには s1 teleop --sim --live'
                          '（Lichtblick も開く）、s1 teleop --sim --start（表示なし）、s1 teleop --sim --world ball'
                          '（ボールの世界）を使います。常駐の SIM（s1 project start NAME --sim）が動いていれば、'
                          's1 teleop --sim だけで操縦できます。')
        su.STATE.mkdir(parents=True, exist_ok=True)
        lock = self.stack.enter_context((ART/'.s1-sim.lock').open('a'))
        fcntl.flock(lock, fcntl.LOCK_SH)  # s1 sim reset waits for this run
        if running:
            if getattr(args, 'world', None):
                print(f'メモ: 常駐の S1 SIM がすでに動いているので、--world {args.world} は使いません（今の世界のまま操縦します）。',
                      flush=True)
            su.HOLDS.mkdir(parents=True, exist_ok=True)
            self.hold = su.HOLDS/str(os.getpid())
            self.hold.write_text(str(time.time()+120))
            import s1_once
            s1_once.wait_sim(su.driver_running, 30, env=su.environment('s1_teleop'))
        else:
            if getattr(args, 'world', None):
                s1_world_options.apply(args)
            print('S1 の常駐 SIM を起動します（teleop の終了とともに止まります。ほかの常駐アプリが動いていれば残ります）。',
                  flush=True)
            self.hold = su.ready(120)
            self.started = True
        self.renewed = time.monotonic()

    def refresh(self, now):
        if now-self.renewed > 20:
            self.hold.write_text(str(time.time()+120))
            self.renewed = now

    def alive(self):
        return self.su.driver_running()

    def close(self):
        if self.hold is not None:
            self.hold.unlink(missing_ok=True)
        self.stack.close()
        if self.started:
            return 'SIM は数秒で止まります（常駐アプリが動いていれば残ります）。'
        return ''


class DuckSim:
    """The Microduck SIM on the desktop graph: the managed SIM container (or a running duck sim / demo)."""

    def __init__(self, args):
        sys.path.insert(1, str(SDK))
        from observation import observe
        import duck_sim_units as du
        self.du = du
        self.cid = None
        self.started = False
        graph = observe.sim_session('microduck')
        if graph is None:
            if not wants_start(args):
                raise Refusal('Microduck の SIM が動いていません。SIM ごと起動して操縦するには duck teleop --sim --live'
                              '（Lichtblick も開く）か duck teleop --sim --start（表示なし）を使います。'
                              '常駐の SIM（duck project start NAME --sim、duck bridge start --sim）が動いていれば、'
                              'duck teleop --sim だけで操縦できます。')
            print('Microduck の SIM（常駐用のコンテナと duck_bridge）を起動します（teleop の終了とともに止まります）。',
                  flush=True)
            ART.mkdir(parents=True, exist_ok=True)
            with du.LOCK.open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.cid = du.container() or du.launch()
            self.started = True

    def refresh(self, now):
        pass

    def alive(self):
        return True

    def close(self):
        if not self.started or not self.cid:
            return ''
        import duck_bridge
        with self.du.LOCK.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                busy = duck_bridge.sim_busy(self.cid)
            except subprocess.CalledProcessError:
                busy = False
            if busy:
                return 'Microduck の SIM は常駐アプリか duck_bridge のために動き続けます。'
            subprocess.run(['docker', 'stop', '-t', '30', self.cid], stdout=subprocess.DEVNULL, check=False)
        return 'Microduck の SIM を止めました。'


# ---- ROS 2 ----------------------------------------------------------------------------------

class Ros:
    def __init__(self, robot):
        import rclpy
        from rclpy.executors import SingleThreadedExecutor
        from rclpy.node import Node
        self.robot = robot
        self.ns = None
        rclpy.init(args=['--ros-args', '--disable-rosout-logs'])
        self.rclpy = rclpy
        self.node = Node(f'{robot}_teleop_{os.getpid()}')
        self.odom = None
        self.path = 0.0
        self.start = None
        self.battery = None
        self.status = None
        self.refused = 0.0
        self.lock = threading.Lock()
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)
        self.spinner = threading.Thread(target=self._spin, name='ros', daemon=True)
        self.spinner.start()
        self.pubs = None

    def subscribe(self, namespace):
        from rclpy.qos import qos_profile_sensor_data
        from nav_msgs.msg import Odometry
        from sensor_msgs.msg import BatteryState
        from std_msgs.msg import String
        self.ns = namespace.rstrip('/')
        prefix = self.ns+('/microduck/' if self.robot == 'duck' else '/')
        self.node.create_subscription(Odometry, prefix+'odom', self._odom, qos_profile_sensor_data)
        self.node.create_subscription(BatteryState, prefix+'battery', self._battery, qos_profile_sensor_data)
        if self.robot == 's1':
            self.node.create_subscription(String, self.ns+'/sdk/ack', self._ack, 10)
        else:
            self.node.create_subscription(String, self.ns+'/microduck/status', self._status, qos_profile_sensor_data)

    def _spin(self):
        try:
            self.executor.spin()
        except Exception:
            pass  # shutting down

    def _odom(self, msg):
        p = msg.pose.pose.position
        t = msg.twist.twist
        with self.lock:
            if self.odom is not None:
                step = math.hypot(p.x-self.odom[0], p.y-self.odom[1])
                if step < 1.0:  # a reset or a jump is not a distance driven
                    self.path += step
            else:
                self.start = (p.x, p.y)
            self.odom = (p.x, p.y, math.hypot(t.linear.x, t.linear.y), t.angular.z)

    def _battery(self, msg):
        if math.isfinite(msg.percentage) and msg.percentage >= 0:
            self.battery = msg.percentage*100 if msg.percentage <= 1.0 else msg.percentage

    def _ack(self, msg):
        if 'bench session required' in msg.data:
            self.refused = time.monotonic()

    def _status(self, msg):
        try:
            self.status = json.loads(msg.data)
        except ValueError:
            pass

    def drive_publishers(self, topics):
        """Other nodes publishing on these (absolute, under the namespace) topics."""
        return {t: n for t in topics if (n := self.node.count_publishers(f'{self.ns}/{t}'))}

    def open(self):
        from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
        from geometry_msgs.msg import Twist
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE)
        self.Twist = Twist
        if self.robot == 's1':
            from robomaster_msgs.msg import GimbalCommand
            self.Gimbal = GimbalCommand
            self.pubs = {'vel': self.node.create_publisher(Twist, self.ns+'/cmd_vel', qos),
                         'gimbal': self.node.create_publisher(GimbalCommand, self.ns+'/cmd_gimbal', qos)}
        else:
            from std_msgs.msg import Float32, Float64MultiArray
            self.Float32, self.Array = Float32, Float64MultiArray
            self.pubs = {'vel': self.node.create_publisher(Twist, self.ns+'/microduck/sdk/cmd_vel', qos),
                         'head': self.node.create_publisher(Float64MultiArray, self.ns+'/microduck/cmd_head', qos),
                         'mouth': self.node.create_publisher(Float32, self.ns+'/microduck/cmd_mouth', qos)}

    def velocity(self, vx=0.0, vy=0.0, wz=0.0):
        m = self.Twist()
        m.linear.x, m.linear.y, m.angular.z = float(vx), float(vy), float(wz)
        self.pubs['vel'].publish(m)

    def gimbal(self, yaw, pitch):
        m = self.Gimbal()
        m.yaw_speed, m.pitch_speed = float(yaw), float(pitch)
        self.pubs['gimbal'].publish(m)

    def head(self, yaw, pitch):
        m = self.Array()
        m.data = [0.0, float(pitch), float(yaw), 0.0]  # neck pitch, head pitch, head yaw, head roll
        self.pubs['head'].publish(m)

    def mouth(self, value):
        m = self.Float32()
        m.data = float(value)
        self.pubs['mouth'].publish(m)

    def close(self):
        try:
            self.executor.shutdown(timeout_sec=1)
            self.node.destroy_node()
            self.rclpy.try_shutdown()
        except Exception:
            pass


# ---- live view and recording ---------------------------------------------------------------------

class Child:
    """One s1|duck live / record process, output to a log; stopped as Ctrl+C would (SIGINT to its group)."""

    def __init__(self, robot, action, args, target):
        command = [str(SDK/CLI[robot]), action]
        command += ['--sim'] if args.sim else [target]
        folder = ART/'teleop'
        folder.mkdir(parents=True, exist_ok=True)
        self.log = folder/f'{robot}-{action}-{os.getpid()}.log'
        env = {k: v for k, v in os.environ.items() if k not in (STAGE, 'ROBOT_TELEOP_TARGET')}
        if not args.sim:
            env.pop('ZENOH_CONFIG_OVERRIDE', None)
        with self.log.open('wb') as out:
            self.proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                         start_new_session=True, env=env)
        self.action = action
        self.reported = False
        print(('記録' if action == 'record' else '表示') + f'を始めました（{" ".join(command[1:])}、出力は {self.log}）。',
              flush=True)

    def problem(self):
        if self.proc.poll() is not None and not self.reported:
            self.reported = True
            return f'{"記録" if self.action == "record" else "表示"}が終了しました（{self.log} を見てください）'
        return None

    def close(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGINT)
                self.proc.wait(timeout=40)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(timeout=10)
            except ProcessLookupError:
                pass
        text = self.log.read_text(errors='replace') if self.log.is_file() else ''
        saved = re.findall(r'保存完了\s+(\S+)', text)
        if saved:
            return 'MCAP: '+saved[-1]
        if self.action == 'record':
            return f'記録を確認できませんでした（{self.log}）'
        return ''


class Viewer:
    """--live and --record as separate children (s1 live, s1 record), so each stops on its own."""

    def __init__(self, robot, args, target):
        self.children = []
        self.summary = []
        # 記録の起動や終了に失敗しても、起動済みの表示プロセスを残さない。
        with ExitStack() as stack:
            for action in ('live', 'record'):
                if getattr(args, action):
                    child = Child(robot, action, args, target)
                    stack.callback(self._stop, child)
                    self.children.append(child)
            self.stack = stack.pop_all()

    def _stop(self, child):
        line = child.close()
        if line:
            self.summary.append(line)

    def problem(self):
        return next((p for c in self.children if (p := c.problem())), None)

    def close(self):
        self.stack.close()
        return '\n'.join(self.summary)


# ---- the loop ---------------------------------------------------------------------------------

def confirm_robot(robot, args):
    if robot == 's1':
        print('注意｜実機の S1 の車輪とジンバルが動きます。床の上では機体が走り出します。\n'
              '  ・周囲 2 m に人、物、段差がないこと、バッテリーと Wi-Fi を確かめてください。\n'
              '  ・走行許可（s1 bench と同じベンチ許可）は、このコマンドの実行中だけ持ちます。\n'
              '  ・止まらないときは、別の端末で s1 estop stop を実行します（それでも止まらなければ電源を切る）。\n'
              '  ・指令を送るほかのアプリ（s1 project installed）は止めておいてください。\n'
              '  この機能は実機ではまだ確かめていません。最初は四輪を浮かせて固定し、低い速さで試してください。', flush=True)
    else:
        print('注意｜実機の Microduck が歩きます。\n'
              '  ・床が平らで、周囲 1 m に人や物、段差、机の端がないことを確かめてください。\n'
              '  ・PC からの指令は、duck_bridge を --remote-commands で配布した機体だけが受け付けます（認証なし）。\n'
              '  ・指令が 300 ms 途切れると duck_bridge が止めます。持ち上げ、転倒の間は動きません。\n'
              '  この機能は実機ではまだ確かめていません。', flush=True)
    if args.yes:
        return
    try:
        answer = input('続行するには Yes と入力してください [デフォルト No] > ')
    except EOFError:
        answer = ''
    if answer != 'Yes':
        raise Refusal('中止しました。機体は動かしていません。')


def wait_for(predicate, seconds):
    deadline = time.monotonic()+seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


def status_line(profile, driver, command, ros, permission, ok, mode, note):
    parts = [f'[{mode} Q:終了 Space:停止 ?:説明]', core.describe(profile, command, driver), '許可:'+permission.text(ok)]
    if ros.robot == 's1' and time.monotonic()-ros.refused < 1.0:
        parts.append('機体が拒否(bench session required)')
    if ros.odom:
        parts.append(f'位置 {ros.odom[0]:+.2f},{ros.odom[1]:+.2f}m 速さ {ros.odom[2]:.2f}m/s 移動 {ros.path:.2f}m')
    if ros.battery is not None:
        parts.append(f'電池 {ros.battery:.0f}%')
    if note:
        parts.append(note)
    return ' | '.join(parts)


def run_loop(profile, driver, ros, permission, sim, pad, seconds, mode, viewer):
    term = core.Terminal()
    host = HostLink(os.environ.get(HOST_LOCK))
    period = 1.0/core.RATE_HZ
    trailing = 0
    head_sent = None
    mouth_sent = None
    mouth_repeats = 0
    note = ''
    reason = 'Q'
    lost = None
    deadline = time.monotonic()+seconds if seconds else None
    with term:
        term.message(core.help_text(profile))
        next_tick = time.monotonic()
        try:
            while True:
                now = time.monotonic()
                data = term.read(next_tick-now)
                now = time.monotonic()
                quit_now = False
                for key in core.decode(data):
                    action = driver.key(key, now)
                    if action == core.QUIT:
                        quit_now = True
                    elif action == core.STOP:
                        ros.velocity()  # at once, not at the next tick
                    elif action == core.HELP:
                        term.message(core.help_text(profile))
                if quit_now:
                    break
                if deadline and now >= deadline:
                    reason = f'{seconds:g} 秒'
                    break
                if now < next_tick:
                    continue
                next_tick += period
                if next_tick < now:
                    next_tick = now+period
                if pad is not None:
                    if pad.poll():
                        driver.gamepad(pad.command(profile))
                    else:
                        driver.stop_all()
                        pad.close()
                        pad = None
                        note = 'ゲームパッドが外れました'
                sim.refresh(now)
                ok = permission.keep(now)
                command = driver.command(now)
                if not ok:
                    driver.stop_all()
                    command = dict.fromkeys(command, 0.0)
                    lost = getattr(permission, 'error', None) or '走行許可が切れました'
                    break
                ros.velocity(command.get('vx', 0.0), command.get('vy', 0.0), command.get('wz', 0.0))
                if profile.robot == 's1':
                    yaw, pitch = command.get('yaw', 0.0), command.get('pitch', 0.0)
                    if yaw or pitch:
                        ros.gimbal(yaw, pitch)
                        trailing = core.TRAILING_ZEROS
                    elif trailing:
                        ros.gimbal(0.0, 0.0)
                        trailing -= 1
                else:
                    head = (round(driver.head['head_yaw'], 4), round(driver.head['head_pitch'], 4))
                    if driver.head_moved and (head != head_sent or trailing):
                        ros.head(*head)
                        trailing = core.TRAILING_ZEROS if head != head_sent else trailing-1
                        head_sent = head
                    if driver.mouth != mouth_sent:
                        mouth_sent, mouth_repeats = driver.mouth, core.TRAILING_ZEROS
                    if mouth_repeats:
                        ros.mouth(driver.mouth)
                        mouth_repeats -= 1
                if viewer is not None:
                    problem = viewer.problem()
                    if problem:
                        term.message(problem)
                if not sim.alive():
                    lost = 'SIM が終了しました'
                    break
                if not host.alive(now):
                    reason = 'ホスト側の端末の終了'
                    break
                term.status(status_line(profile, driver, command, ros, permission, ok, mode, note))
        except KeyboardInterrupt:
            reason = 'Ctrl+C'
        except core.Stop as exc:
            reason = str(exc)
        except EOFError:
            reason = '端末の終了'
        finally:
            # Zero first, while the permission is still held, then a few more in case one is lost.
            for _ in range(3):
                try:
                    ros.velocity()
                    if profile.robot == 's1':
                        ros.gimbal(0.0, 0.0)
                except Exception:
                    pass
                time.sleep(0.02)
    return reason, lost


def stage2(robot, argv):
    p = parser(robot)
    args = p.parse_args(argv)
    check_args(robot, p, args)
    profile = core.PROFILES[robot]
    if not tty_ready():
        raise Refusal('キーボード操縦には端末（TTY）が必要です。')
    pad = None
    if args.joy:
        devices = [args.joy] if args.joy != 'auto' else core.Gamepad.find()
        if not devices:
            raise Refusal('ゲームパッド（/dev/input/js*）が見つかりません。デスクトップのコンテナに入力デバイスが渡されていないと'
                          '使えません。--joy を外せばキーボードだけで操縦できます。')
        try:
            pad = core.Gamepad(devices[0])
        except OSError as exc:
            raise Refusal(f'ゲームパッド {devices[0]} を開けません（{exc}）。') from None
    target = os.environ.get('ROBOT_TELEOP_TARGET')
    if args.sim and other_robot_sim(robot):
        other = 'Microduck' if robot == 's1' else 'S1'
        stop = ('duck sim を Ctrl+C で、常駐の SIM は duck project stop all --sim と duck bridge stop --sim で止めます'
                if robot == 's1' else 's1 sim を Ctrl+C で、常駐の SIM は s1 project stop all --sim で止めます')
        raise Refusal(f'{other} の SIM が動いています。S1 と Microduck の SIM はどちらも /sim を使うので、同時には操縦しません。'
                      f'先に {other} の SIM を終えてください（{stop}）。')
    lock = teleop_lock(robot)
    previous = core.install_signals()
    muted = None
    stack = ExitStack()
    summary = []
    reason, lost = 'Q', None
    try:
        with stack:
            if args.sim:
                sim = (S1Sim if robot == 's1' else DuckSim)(args)
                stack.callback(lambda: summary.append(sim.close()))
                namespace = '/sim'
                mode = 'SIM'
            else:
                confirm_robot(robot, args)
                sim = type('Robot', (), {'refresh': lambda self, now: None, 'alive': lambda self: True})()
                mode = '実機'
            ros = Ros(robot)
            stack.callback(ros.close)
            if not args.sim:
                namespace = resolve_namespace(robot, ros, target)
            ros.subscribe(namespace)
            if robot == 's1':
                permission = S1SimPermission() if args.sim else S1RobotPermission(target)
            else:
                permission = DuckPermission(ros, args.sim)
            if robot == 's1' and args.sim:
                import s1_sim_units
                if other_lease_open(s1_sim_units.LEASES):
                    S1SimPermission().acquire()  # refuses with the --supervised message
            # Who else drives: checked before this node publishes anything (the graph needs a moment).
            time.sleep(1.5)
            others = ros.drive_publishers(S1_DRIVE_TOPICS if robot == 's1' else DUCK_DRIVE_TOPICS)
            if others:
                listed = '、'.join(f'{namespace}/{t}（{n}）' for t, n in others.items())
                raise Refusal(f'ほかのノードが指令を送っています: {listed}。走行許可は機体で 1 つなので、teleop の間はその指令でも動きます。'
                              f'先にそのアプリを止めてください（{CLI[robot]} project installed{" --sim" if args.sim else ""} で確認）。')
            if robot == 'duck':
                if not wait_for(lambda: ros.status is not None, 60 if args.sim else 10):
                    raise Refusal(f'duck_bridge の状態（{namespace}/microduck/status）が届きません。'
                                  + ('SIM の duck_bridge を duck bridge deploy --sim と duck bridge start --sim で用意してください。'
                                     if args.sim else 'duck bridge status で duck_bridge が動いているか確かめてください。'))
                commands = (ros.status.get('bridge') or {}).get('commands')
                if not args.sim and commands != 'network':
                    raise Refusal('この機体の duck_bridge は、機体の上のプロセスからの指令だけを受け付けます（既定の安全設定）。'
                                  'PC から操縦するには、閉じた信頼できるネットワークで duck bridge deploy --remote-commands を'
                                  '実行してから使います（認証なし。誰でも指令を送れるようになります）。')
                if commands == 'none':
                    raise Refusal('この duck_bridge は観測専用（--observe）で、指令を受け付けません。')
            permission.acquire()
            stack.callback(permission.release)
            ros.open()
            ros.velocity()  # a zero first: re-arms duck_bridge, harmless on the S1
            viewer = None
            if args.live or args.record:
                viewer = Viewer(robot, args, target)
                stack.callback(lambda: summary.append(viewer.close()))
            wait_for(lambda: ros.odom is not None, 3)
            driver = core.Driver(profile, initial_hold=args.repeat_delay or core.INITIAL_HOLD_S,
                                 level=None if args.level is None else args.level-1)
            reason, lost = run_loop(profile, driver, ros, permission, sim, pad, args.seconds, mode, viewer)
            moved = ros.path
            start, odom = ros.start, ros.odom
            # While the permission, the ROS node and the SIM are released, Zenoh may log samples that arrive
            # for subscriptions already gone ("Received Data for unknown expr_id"): harmless, so muted.
            sys.stdout.flush()
            muted = (os.dup(1), os.dup(2))  # Zenoh's log goes to stdout
            with open(os.devnull, 'wb') as null:
                os.dup2(null.fileno(), 1)
                os.dup2(null.fileno(), 2)
    finally:
        if muted is not None:
            sys.stdout.flush()
            for fd, saved in zip((1, 2), muted):
                os.dup2(saved, fd)
                os.close(saved)
        core.restore_signals(previous)
        lock.close()
        if pad is not None:
            pad.close()
    print(f'終了しました（{reason}）。速度 0 を送り、走行許可を返しました。'
          + (f' 移動 {moved:.2f} m（odom の経路長）' if odom else ''), flush=True)
    if odom and start:
        print(f'TELEOP_RESULT path_m={moved:.3f} displacement_m={math.hypot(odom[0]-start[0], odom[1]-start[1]):.3f}',
              flush=True)
    for line in summary:
        if line:
            print(line, flush=True)
    if lost:
        print(f'停止の理由: {lost}', file=sys.stderr, flush=True)
        return 1
    return 0


def resolve_namespace(robot, ros, target):
    if robot == 's1':
        sys.path.insert(0, str(SDK))
        from robot.s1.wifi.units import namespace
        return namespace(target)
    # Microduck: /duck_<machine id>, as its duck_bridge publishes it.
    found = []
    def look():
        found[:] = sorted({name.split('/microduck/')[0] for name, _ in ros.node.get_topic_names_and_types()
                           if re.fullmatch(r'/duck_[0-9a-f]{12}/microduck/status', name)})
        return bool(found)
    if not wait_for(look, 8):
        raise Refusal(f'{target} の duck_bridge が見つかりません（/duck_…/microduck/status）。duck bridge status で確かめてください。')
    if len(found) > 1:
        raise Refusal('duck_bridge が複数見つかりました: '+'、'.join(found))
    return found[0]


def main(robot, argv):
    try:
        if os.environ.get(STAGE) == 'ros':
            return stage2(robot, argv)
        return stage1(robot, argv)
    except Refusal as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2:]))
