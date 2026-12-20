"""Persistent SIM services share a single MuJoCo driver on the desktop ROS graph."""
import fcntl
import io
import json
import os
from pathlib import Path
import signal
import re
import shutil
import subprocess
import sys
import tempfile
import time

import s1_project_device as units

SDK = Path(__file__).resolve().parents[1]
ART = (Path('/robo-dev-env/dev-env') if SDK == Path('/sdk') else SDK.parent/'dev-env')/'artifacts'
WORK = Path('/robo-dev-env/workspace') if SDK == Path('/sdk') else SDK.parent/'workspace'
RESULTS = WORK/'s1/results'
STATE = ART/'s1-sim-services'
ROOT = STATE/'projects'


def environment(folder):
    env = dict(os.environ, S1_PROJECT_NODE=Path(folder).name.replace('-', '_'), S1_NAMESPACE='/sim',
               S1_SHARED_SIM='1', S1_ROS_ROUTER='false', RMW_IMPLEMENTATION='rmw_zenoh_cpp')
    env.setdefault('RUST_LOG', 'warn,zenoh_shm::watchdog=error')  # see s1-project: harmless on a PC
    env.pop('ROS_DOMAIN_ID',None)
    env.pop('S1_ONESHOT',None)
    env.pop('ZENOH_CONFIG_OVERRIDE',None)
    env.pop('LD_LIBRARY_PATH',None)
    return env


def stop_driver(proc):
    # A short deploy/stop can send the first SIGINT while the shell is still
    # loading ROS. Retry after launch, then bound shutdown of this SIM group.
    for sig, timeout in ((signal.SIGINT, 6), (signal.SIGINT, 6), (signal.SIGTERM, 5)):
        if proc.poll() is not None:
            return
        if sig == signal.SIGTERM:
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                return
        else:
            proc.send_signal(sig)
        try:
            proc.wait(timeout=timeout)
            return
        except subprocess.TimeoutExpired:
            continue
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


HOLDS = STATE/'holds'
LEASES = STATE/'leases'  # one file per open --supervised session (the motion permission)
LEASE_FRESH_S = .4  # as the robot's bench lease (s1_ros2/onboard.py checks the same)


class Lease:
    """The motion permission of one --supervised session: the file LEASES/PID.

    This process holds an flock on it for as long as it lives, so a session that is killed (SIGKILL) leaves only an
    unlocked file, which grants nothing whatever process gets its PID later. It writes the CLOCK_MONOTONIC time
    into the file every 0.1 s (refresh), so a session that is stopped (Ctrl+Z) loses the permission after 0.4 s, as
    on the robot, and a step of the wall clock changes nothing.
    The SIM side (s1_ros2/onboard.py, Onboard._session_open) grants motion only for a locked, fresh file."""

    def __init__(self):
        LEASES.mkdir(parents=True, exist_ok=True)
        # LEASES/.lock (a name the SIM ignores) orders creating a lease against removing dead ones.
        with (LEASES/'.lock').open('a') as mutex:
            fcntl.flock(mutex, fcntl.LOCK_EX)
            self.sweep()
            fd, temporary = tempfile.mkstemp(dir=LEASES, prefix='.lease-')  # a name the SIM ignores
            try:
                os.fchmod(fd, 0o644)
                fcntl.flock(fd, fcntl.LOCK_EX)
                self.fd = fd
                self.refresh()
                self.path = LEASES/str(os.getpid())
                os.replace(temporary, self.path)  # appears already locked and fresh
            except BaseException:
                self.fd = None
                os.close(fd)
                Path(temporary).unlink(missing_ok=True)
                raise

    @staticmethod
    def sweep():
        """Remove the files of sessions that were killed (unlocked) and stray temporary files.

        Called with LEASES/.lock held: no lease is being created meanwhile, and a live session's file stays locked."""
        for path in LEASES.iterdir():
            if path.name.startswith('.lease-'):
                path.unlink(missing_ok=True)
                continue
            if not re.fullmatch('[0-9]+', path.name):
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if os.path.samestat(os.fstat(fd), os.lstat(path)):
                    path.unlink()
            except OSError:
                pass  # locked by a live session, or already gone
            finally:
                os.close(fd)

    def refresh(self):
        os.pwrite(self.fd, b'%20.6f\n' % time.monotonic(), 0)

    def close(self):
        if self.fd is None:
            return
        self.path.unlink(missing_ok=True)
        os.close(self.fd)  # releases the lock
        self.fd = None


def not_installed(name):
    """The message for an app that is not registered on the SIM, with the command that registers it."""
    project, _, node = name.rpartition('-')
    if project and (WORK/'s1/app'/project/node/'project.json').is_file():
        return (f'{name}（プロジェクト {project} のノード {node}）は SIM に常駐登録されていません'
                f'（s1 project deploy {project} --sim で全ノードを登録）')
    return f'{name} は SIM に常駐登録されていません（s1 project deploy {name} --sim）'


def held():
    """A start that waits for the SIM to be ready keeps the driver running before its app runs."""
    for path in HOLDS.glob('*') if HOLDS.is_dir() else ():
        try:
            pid, expiry = int(path.name), float(path.read_text())
            os.kill(pid, 0)
        except (ValueError, OSError):
            continue
        if expiry > time.time():
            return True
    return False


def active_units():
    return held() or (ROOT.exists() and any(units.running(str(ROOT/n)) for n in units.names(str(ROOT))))


def driver_running():
    with (STATE/'driver.lock').open('a') as mutex:
        try:
            fcntl.flock(mutex,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def spawn_driver():
    with (STATE/'driver.log').open('a') as log:
        subprocess.Popen([sys.executable,'-B',__file__,'driver'],stdin=subprocess.DEVNULL,
                         stdout=log,stderr=log,start_new_session=True)


def ready(timeout=300):
    """Start the shared SIM if needed and return once it says /sim/connected = true.

    Apps are started only after this: an app started earlier misses the SIM's first data."""
    import s1_once
    HOLDS.mkdir(parents=True, exist_ok=True)
    hold = HOLDS/str(os.getpid())
    try:
        hold.write_text(str(time.time()+timeout+30))
        if not driver_running():
            s1_once.resident_note()
            s1_once.announce_rebuild()
        spawn_driver()
        started = time.monotonic()
        print('SIM の準備を待っています（/sim/connected）...', flush=True)
        # The driver takes its lock a moment after it is spawned; after that it must stay.
        elapsed = s1_once.wait_sim(lambda: time.monotonic()-started < 5 or driver_running(), timeout,
                                   env=environment('s1_sim_ready'))
        print(f'SIM の準備ができました（{elapsed:.1f} 秒）。', flush=True)
    except BaseException:
        # 起動失敗や中断時は呼び出し側に保持ファイルを渡せないため、ここで解除する。
        hold.unlink(missing_ok=True)
        raise
    return hold


def supervised(name, seconds=None):
    """s1 project start NAME --supervised [--seconds N] --sim: as on the robot, the registered, stopped app runs
    in the foreground with S1_ONESHOT=1 and the motion permission of the shared SIM until it ends, N seconds
    pass, Ctrl+C, or the terminal closes (SIGTERM, SIGHUP); then the app is stopped and its output shown."""
    require_desktop()
    if not ROOT.exists() or name not in units.names(str(ROOT)):
        raise ValueError(not_installed(name))
    if seconds is not None and not 0 < seconds <= 86400:
        raise ValueError('--seconds は 1〜86400 秒で指定してください')
    folder = str(ROOT/name)
    ART.mkdir(parents=True,exist_ok=True)
    # Closing the terminal (SIGHUP) or a kill (SIGTERM) ends the run as Ctrl+C does: stop the app, drop the lease.
    previous = {sig: signal.signal(sig, signal.default_int_handler) for sig in (signal.SIGTERM, signal.SIGHUP)}
    child = None
    lease = None
    offset = 0
    stopped_by = None
    try:
        print(f'SIM {name} を監視付きで起動します。仮想機体の準備ができるまで待ちます…', flush=True)
        with (ART/'.s1-sim.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_SH)
            hold = ready()
            try:
                try:
                    with (STATE/'registry.lock').open('a') as registry:
                        fcntl.flock(registry,fcntl.LOCK_EX)
                        if units.running(folder):
                            raise ValueError(f'{name} は SIM で動作中です。s1 project stop {name} --sim で止めてから --supervised で起動してください')
                        units.check(folder, name)
                        env = environment(folder)
                        env['S1_ONESHOT'] = '1'
                        binary = units.executable(folder)
                        offset = os.path.getsize(folder+'/app.log') if os.path.isfile(folder+'/app.log') else 0
                        # The motion permission of the shared SIM, as the bench session of the robot: open while
                        # this runs, already when the app starts so that its first commands are not refused.
                        lease = Lease()
                        with open(os.devnull,'rb') as null, open(folder+'/app.log','ab') as log:
                            child = subprocess.Popen([binary], cwd=folder, env=env, start_new_session=True,
                                                     stdin=null, stdout=log, stderr=log, close_fds=True)
                        # From here the outer finally stops the app, whatever ends this command
                        # (Ctrl+C, SIGTERM, SIGHUP, an error), even before its process record is written.
                        for _ in range(3):
                            lease.refresh()
                            time.sleep(.1)
                        lease.refresh()
                        ticks = units.identity(child.pid, binary)
                        if ticks:
                            # Registered as running, so that status shows it and the SIM keeps running for it.
                            with open(folder+'/process.tmp','w') as record:
                                json.dump([child.pid, ticks, None], record)
                            os.replace(folder+'/process.tmp', folder+'/process')
                finally:
                    hold.unlink(missing_ok=True)
                limit = f'{seconds:g} 秒たつか、' if seconds else ''
                print(f'SIM {name} を監視付きで起動しました。車輪とジンバルの指令は、この間だけ仮想機体に届きます。\n'
                      f'アプリが終わるか、{limit}Ctrl+C を押すと止めます（端末を閉じても止まります）。'
                      f'アプリの出力は終了後に表示します（途中は s1 project logs {name} --sim）。', flush=True)
                deadline = time.monotonic()+seconds if seconds else None
                try:
                    while child.poll() is None:
                        if deadline and time.monotonic() >= deadline:
                            stopped_by = f'{seconds:g} 秒たったので'
                            break
                        lease.refresh()
                        time.sleep(.1)
                except KeyboardInterrupt:
                    stopped_by = '中断の操作（Ctrl+C、端末の終了）があったので'
            finally:
                if lease is not None:
                    lease.close()
                if child is not None:
                    if child.poll() is None:
                        try:
                            os.killpg(child.pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass
                        try:
                            child.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                            child.wait()
                    with (STATE/'registry.lock').open('a') as registry:
                        fcntl.flock(registry,fcntl.LOCK_EX)
                        if os.path.isfile(folder+'/process') and not units.running(folder):
                            os.unlink(folder+'/process')
                    with open(folder+'/app.log','rb') as log:
                        log.seek(offset)
                        print(log.read().decode('utf-8','replace'), end='', flush=True)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    if stopped_by:
        print(f'SIM {name} を止めました（{stopped_by}）。登録は残っています（停止状態）。', flush=True)
        return
    if child.returncode:
        raise RuntimeError(f'{name} が終了コード {child.returncode} で終わりました')
    print(f'SIM {name} が終わりました（終了コード 0）', flush=True)


def driver():
    # A lock spans the entire driver lifetime, independent of any one application.
    with (STATE/'driver.lock').open('a') as mutex:
        try:
            fcntl.flock(mutex,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        while True:
            with (STATE/'registry.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_SH)
                active = active_units()
            if not active:
                return
            command = ['bash','-ec','source "$1/tools/s1-sim-python"; exec "$1/s1" ros2 sim router:=false','sim',SDK]
            # As on the robot, wheels and gimbal move only while a --supervised session is open.
            LEASES.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen(command, env=dict(environment('driver'), S1_SIM_LEASE_DIR=str(LEASES)),
                                    start_new_session=True)
            try:
                while proc.poll() is None:
                    time.sleep(2)
                    with (STATE/'registry.lock').open('a') as lock:
                        fcntl.flock(lock,fcntl.LOCK_SH)
                        if not active_units():
                            break
            finally:
                stop_driver(proc)
            time.sleep(1)


def cleanup_targets():
    paths = [STATE, ART/'s1-sim']
    for path in (RESULTS/'recordings').glob('s1-sim-*'):
        if re.fullmatch(r's1-sim-\d{8}-\d{6}-\d+', path.name):
            paths.append(path)
    cache_root = ART/'cmake'
    if not cache_root.is_symlink():
        for folder in cache_root.glob('*'):
            if folder.is_symlink() or not re.fullmatch('[0-9a-f]{16}',folder.name):
                continue
            build = folder/'sil-zenoh'
            cache = build/'CMakeCache.txt'
            if build.is_symlink() or cache.is_symlink() or not cache.is_file():
                continue
            if re.search(r'^CMAKE_INSTALL_PREFIX:PATH=/artifacts/s1-sim/[a-z][a-z0-9_-]*/host$',
                         cache.read_text(errors='replace'),re.MULTILINE):
                paths.append(build)
    for family in ('training','sessions'):
        parent = RESULTS/family
        if parent.is_symlink():
            continue
        for project in parent.glob('*'):
            if project.is_symlink() or not project.is_dir():
                continue
            for path in project.iterdir():
                if re.fullmatch(r'(sim|sil)(\.json|-\d{8}-\d{6}-\d+)', path.name):
                    paths.append(path)
    for path in paths:
        if path.is_symlink():
            raise ValueError('Refusing symbolic link: '+str(path))
        if path.exists():
            yield path


def reset(dry_run):
    targets = list(cleanup_targets())
    if not targets:
        print('S1 SIM は空です。')
        return
    print('S1 SIM の常駐アプリと仮想機体を停止し、以下を削除します。')
    for path in targets:
        print(path)
    print('ソース、学習済みモデル、実機の登録・記録は残ります。')
    if dry_run:
        return
    if ROOT.exists() and units.names(str(ROOT)):
        require_desktop()
    try:
        answer = input('削除するには Yes と入力してください [デフォルト No] > ')
    except EOFError:
        answer = ''
    if answer != 'Yes':
        print('中止しました。')
        return
    with (ART/'.s1-sim.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('実行中の SIM 試験を終了してから再試行してください。')
        if set(targets) != set(cleanup_targets()):
            raise RuntimeError('削除対象が変わりました。再確認してください。')
        if STATE.exists():
            with (STATE/'registry.lock').open('a') as registry:
                fcntl.flock(registry,fcntl.LOCK_EX)
                if ROOT.exists():
                    units.service(str(ROOT),'shutdown','all',runtime=environment)
            with (STATE/'driver.lock').open('a') as driver_lock:
                for _ in range(120):
                    try:
                        fcntl.flock(driver_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        time.sleep(.25)
                else:
                    raise RuntimeError('仮想機体が終了しなかったため、削除を中止しました。')
        for path in targets:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
    print('S1 SIM を初期化しました。')


def require_desktop():
    # The shared router and process IDs belong to the desktop container.
    if SDK != Path('/sdk'):
        raise ValueError('S1 の SIM 常駐操作は開発デスクトップの端末で実行してください。'
                         'ホストで一度だけ試す場合は s1 sim アプリ名 を使います。')


def operation(action, name, now=False, binary=None, lines=100):
    if action == 'boot' and not ROOT.exists():
        return
    if action == 'status' and name != 'all' and (not ROOT.exists() or name not in units.names(str(ROOT))):
        raise ValueError(not_installed(name))
    if action not in ('check', 'logs'):
        require_desktop()
    ART.mkdir(parents=True,exist_ok=True)
    with (ART/'.s1-sim.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        hold = None
        starting = action in ('start','restart') or (action == 'enable' and now)
        if starting and ROOT.exists() and (units.names(str(ROOT)) if name == 'all' else name in units.names(str(ROOT))):
            STATE.mkdir(parents=True,exist_ok=True)
            hold = ready()  # outside the registry lock: the driver reads the registry
        try:
            return _operation(action,name,now,binary,lines)
        finally:
            if hold is not None:
                hold.unlink(missing_ok=True)


def _operation(action, name, now, binary, lines):
    if action == 'installed' and not ROOT.exists():
        print('SIM に常駐登録したアプリはありません')
        return
    STATE.mkdir(parents=True,exist_ok=True)
    upload = None
    if binary:
        content = binary.read_bytes()
        header = json.dumps([['bin/'+binary.name,len(content)]]).encode()
        upload = io.BytesIO(header+b'\n'+content)
    with (STATE/'registry.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try:
            if action == 'deploy' and name == 'all':
                raise ValueError('all は予約語です')
            removing = units.names(str(ROOT)) if action=='remove' and name=='all' and ROOT.exists() else [name]
            result = units.s1_service(str(ROOT),action,name,upload,now=now,runtime=environment,lines=lines)
        except ValueError as exc:
            if str(exc).startswith('Not installed'):
                raise ValueError(not_installed(name)) from None
            raise
        if action == 'remove':
            # Only remove the installed copy, retaining source, builds and recordings.
            for key in removing:
                path = ART/'s1-sim'/key/'deployed'
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
        if result != 'No installed apps' and (action in ('boot','start','restart') or (action == 'enable' and now)):
            spawn_driver()
    if action == 'logs':
        print(result or f'{name} のログはまだありません')
    elif result == 'No installed apps':
        print('SIM に常駐登録したアプリはありません')
    else:
        # Every row says it is the SIM's (installed and status all list one app per line).
        print('\n'.join('SIM ' + line for line in str(result).splitlines()))


if __name__ == '__main__':
    if sys.argv[1:] == ['driver']:
        driver()
    elif sys.argv[1:] == ['boot']:
        operation('boot','all')
