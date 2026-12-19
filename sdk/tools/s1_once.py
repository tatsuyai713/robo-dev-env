"""Transient S1 execution. Never register a sample as a boot service."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import time


class Session:
    def __init__(self, child, path, device):
        self.child = child
        self.path = path
        self.device = device

    def log(self):
        return self.path.read_text(errors='replace')

    def poll(self):
        code = self.child.poll()
        if code is not None and self.device:
            status = re.search(r'^S1_EXIT (-?\d+)\s*\Z', self.log(), re.M)
            if not status:
                raise RuntimeError('Device session ended without a cleanup receipt:\n'+self.log())
            return code or int(status[1])
        return code


ART = (Path('/robo-dev-env/dev-env') if Path(__file__).resolve().parents[1] == Path('/sdk')
       else Path(__file__).resolve().parents[2]/'dev-env')/'artifacts'
ONCE_LOCK = ART/'.s1-sim-once.lock'  # held (shared) by every s1 sim run while its SIM is up
SHARED = ('2 つは別々の仮想機体と別々の ROS 2 の通信（s1 sim はその実行専用の中継）を使うので、トピックは混ざらず、'
          '同じ名前のノードがあってもぶつかりません。s1 sim の記録（MCAP、report.json）には常駐アプリの出力は入らず、'
          's1 topic … --sim と s1 live --sim で見えるのは常駐の SIM だけです。共有するのは PC の CPU と GPU'
          '（両方の SIM が動く間は、どちらも周期が遅れることがあります）と、ビルド済みの SIM のプログラムです')


def _held(path, mode):
    """True when another process holds path's flock so that mode (LOCK_SH or LOCK_EX) cannot be taken."""
    import fcntl
    if not path.exists():
        return False
    with path.open() as lock:
        try:
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def once_running():
    import fcntl
    return _held(ONCE_LOCK, fcntl.LOCK_EX)


def resident_running():
    import fcntl
    return _held(ART/'s1-sim-services/driver.lock', fcntl.LOCK_SH)  # the resident driver holds it exclusively


def hold_once(stack):
    """Mark this s1 sim run (until stack closes), and say what it shares with a resident SIM that runs now."""
    import fcntl
    if resident_running():
        print('メモ: 常駐の S1 SIM（s1 project start NAME --sim で動かしているアプリの仮想機体）が動いています。'
              f's1 sim はそれとは別に自分の仮想機体を起動します。{SHARED}。'
              '時間の測定などで CPU を空けたいときは、先に s1 project stop all --sim で常駐アプリを止めます。', flush=True)
    ART.mkdir(parents=True, exist_ok=True)
    lock = stack.enter_context(ONCE_LOCK.open('a'))
    fcntl.flock(lock, fcntl.LOCK_SH)


def resident_note():
    """The same note for a resident start while an s1 sim run is up (s1_sim_units.ready)."""
    if once_running():
        print('メモ: s1 sim（一時実行）が動いています。常駐の SIM はそれとは別に自分の仮想機体を起動します。'
              f'{SHARED}。', flush=True)


def announce_rebuild():
    """Before the SIM starts: say on the terminal when it must be built again first (an SDK file changed).

    The build itself runs in `s1 ros2 sim` (sdk/robot/s1/ros2/cli), whose output s1 sim sends to sim.log, so without
    this line the terminal showed only "SIM の準備を待っています" for 20 to 60 seconds."""
    sdk = Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run([str(sdk/'s1'), 'ros2', 'stale'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return
    reason = result.stdout.strip()
    if result.returncode or not reason:
        return
    if reason == 'first':
        print('S1 の SIM（s1_ros2 とメッセージ）を初めてビルドします。数分かかることがあります。', flush=True)
    else:
        print(f'SDK のファイル（{reason} など）が変わったため、S1 の SIM（s1_ros2）をビルドし直してから起動します。'
              '20〜60 秒ほどかかります。', flush=True)


# Waits for the SIM driver's /sim/connected (transient local, true once the simulated robot is up).
READY = r'''
import os
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool
rclpy.init(args=['--ros-args', '--disable-rosout-logs'])
node = Node('s1_sim_ready_%d' % os.getpid())
seen = []
node.create_subscription(Bool, '/sim/connected', lambda msg: seen.append(msg.data), QoSProfile(
    depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
while rclpy.ok() and not any(seen):
    rclpy.spin_once(node, timeout_sec=0.2)
print('S1_SIM_READY', flush=True)
os._exit(0)  # the answer is out; the RMW teardown has nothing to add
'''


def wait_sim(alive=None, timeout=300, env=None):
    """Return once the SIM says /sim/connected = true. Apps started earlier would miss its first data.

    alive(): False when the SIM has ended (then this fails at once instead of waiting out the timeout).
    A probe that ends without the answer (e.g. it started before the ROS router) is started again.
    """
    import tempfile
    started = time.monotonic()
    failures = []
    with tempfile.TemporaryFile() as output:
        while True:
            output.seek(0)
            output.truncate()
            child = subprocess.Popen(['bash', '-c', 'source /opt/ros/jazzy/setup.bash >/dev/null 2>&1; exec /usr/bin/python3 -B -c "$1"',
                                      'ready', READY], env=env, stdin=subprocess.DEVNULL, stdout=output,
                                     start_new_session=True)
            try:
                while child.poll() is None:
                    if alive is not None and not alive():
                        raise RuntimeError('SIM（仮想機体）が準備の途中で終了しました。上のログで原因を確かめてから、もう一度実行してください')
                    if time.monotonic()-started > timeout:
                        raise RuntimeError(f'SIM（仮想機体）が {timeout:g} 秒たっても準備できませんでした（/sim/connected が届きません）。'
                                           '上のログで原因を確かめてから、もう一度実行してください')
                    time.sleep(.1)
            finally:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
            output.seek(0)
            if b'S1_SIM_READY' in output.read():
                return time.monotonic()-started
            failures.append(child.returncode)
            if len(failures) >= 20 or time.monotonic()-started > timeout:
                raise RuntimeError('SIM の準備を確かめる処理が失敗しました（終了コード '
                                   + '、'.join(map(str, failures[-3:])) + '）。もう一度実行してください')
            time.sleep(.5)


@contextmanager
def launch(bundle, uid=None, *, prepare=None, node=None, oneshot=True, log=None):
    """node: S1_PROJECT_NODE, the ROS node name (SIM only). s1 sim gives the app's name as on the robot and in the
    resident SIM (s1 project start NAME --sim): the project name, '-' replaced by '_' (PROJECT_NODE for a node).
    Without it, the unique once_ name that the temporary folder and the robot's own once records use.
    oneshot: give S1_ONESHOT=1 (SIM only), as the robot does for a time-limited run.
    log: where the SIM app's output is written (kept after the launch; default a temporary file)."""
    name = 'once_'+secrets.token_hex(12)
    if uid is not None:
        import s1_onboard as onboard
        if onboard.via_wifi():
            import projects
            with projects.launch(uid, name, onboard.pack(bundle), prepare) as app:
                yield app
            return
    with tempfile.TemporaryDirectory(prefix=name) as tmp:
        root = Path(tmp)
        path = Path(log) if log is not None and uid is None else root/'app.log'
        with path.open('wb') as output:
            opts = dict(cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                        stderr=subprocess.STDOUT, start_new_session=True)
            if uid is None:
                exe = root/bundle.name
                shutil.copy2(bundle, exe)
                env = dict(os.environ, S1_NAMESPACE='/sim', S1_PROJECT_NODE=node or name, S1_ONESHOT='1')
                if not oneshot:
                    env.pop('S1_ONESHOT')
                for key in ('LD_LIBRARY_PATH', 'ZENOH_SESSION_CONFIG_URI', 'ZENOH_ROUTER'):
                    env.pop(key, None)
                if env.get('ZENOH_CONNECT'):
                    env['ZENOH_ROUTER'] = env['ZENOH_CONNECT']
                child = subprocess.Popen([exe], env=env, **opts)
                try:
                    yield Session(child, path, False)
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGTERM)
                        try:
                            child.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                            child.wait()
                return

            import s1_onboard as onboard
            with onboard.staging(uid, onboard.pack(bundle), require_active=True) as (usb, command):
                addr = onboard.wifi_address(usb) or '-'
                port = None
                if prepare is not None:
                    response = usb.shell(command+' port '+name)
                    if not re.fullmatch(r'S1_PORT [0-9]{5}', response):
                        raise RuntimeError('Cannot select device port: '+response)
                    port = int(response.split()[1])
                    if not 17678 <= port <= 65535:
                        raise RuntimeError('Invalid device port')
                    prepare(port, usb)
                workspace = onboard.provision.DEV_ENV/'scripts/workspace'
                cmd = [workspace, 'exec', '-T', 's1-adb', *usb.adb, 'shell',
                       command+' once '+name+' '+addr+(' '+str(port) if port else '')]
                # workspace scripts resolve paths relative to the desktop mount.
                opts.pop('cwd')
                child = subprocess.Popen(cmd, **opts)
                session = Session(child, path, True)
                try:
                    deadline = time.monotonic()+30
                    while not re.search(r'^S1_READY \d+ \d+', session.log(), re.M):
                        if child.poll() is not None or time.monotonic()>deadline:
                            raise RuntimeError('Failed to launch temporary app:\n'+session.log())
                        time.sleep(.05)
                    if port and not re.search(r'^S1_READY \d+ '+str(port)+r'$', session.log(), re.M):
                        raise RuntimeError('Unexpected temporary app port')
                    print('S1 temporary app', name, 'started on', uid, flush=True)
                    yield session
                finally:
                    if child.poll() is None:
                        usb.checked(command+' cancel '+name)
                        child.wait(timeout=12)
                    session.poll()
                    print('S1 temporary app', name, 'removed', flush=True)
