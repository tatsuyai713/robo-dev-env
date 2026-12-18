"""duck bridge: install and run duck_bridge next to robotd, on a robot or in SIM.

One C++ source (sdk/robot/microduck/bridge) relays robotd's JSON-RPC socket
and ROS 2 topics. On a robot it runs as the systemd user unit
microduck-bridge.service with its runtime libraries bundled, so a stock
Debian 13 board and a Yocto image run the same bytes. With --sim the x86_64
build runs as a service of the managed SIM container (robot-dev-duck-managed).
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import tarfile

SDK = Path(__file__).resolve().parents[1]
DEV = Path('/robo-dev-env/dev-env') if SDK == Path('/sdk') else SDK.parent / 'dev-env'
ART = DEV / 'artifacts'
SOURCE = SDK / 'robot/microduck/bridge'
SIL = ART / 'bin/yocto/x86_64/duck_bridge'
YOCTO = ART / 'bin/lwrcl/zenoh/duck_bridge'
BUNDLE = ART / 'bin/duck-bridge/aarch64'
STATE = ART / 'duck-sim-services'
ROOT = STATE / 'bridge'
NAME = 'duck-bridge'
DISABLED = STATE / 'bridge-removed'
# Set by duck bridge start|restart|deploy --sim: the SIM then stays up for the bridge alone.
# A bridge that only came up with the managed SIM stops with its last app.
PINNED = STATE / 'bridge-pinned'
PEER_KEY = ':bridge'  # never a valid app name, so it cannot collide with one
ACTIONS = ('deploy', 'start', 'stop', 'restart', 'status', 'logs', 'remove')
HELP = ('duck_bridge を robotd の隣で動かします。機体では systemd のユーザーユニット microduck-bridge.service、'
        '--sim ではこの PC の SIM のコンテナ（robot-dev-duck-managed）のサービスです。'
        'io.yaml から作ったアプリは duck_bridge の ROS 2 トピックだけを使います。')


def call(*cmd, **kwargs):
    return subprocess.run(list(map(str, cmd)), check=True, **kwargs)


LWRCL = DEV / 'vendor/lwrcl/lwrcl'
IMAGES = {SIL: 'robot-dev-lwrcl-native:local', YOCTO: 'robot-dev-lwrcl-cross:local'}


def image_id(name):
    run = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', name],
                         capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ''


def inputs_stamp(binary):
    return binary.with_name('.' + binary.name + '.inputs')


def stale(binary):
    """True when an input of the bridge changed since the binary was built: its sources, the SDK
    headers it includes, LWRCL (compiled from source into it), or the build image, which carries
    zenoh-c, the message libraries and the toolchain (and, for the robot, the bundled libraries)."""
    if not binary.is_file():
        return True
    built = binary.stat().st_mtime
    sources = [*SOURCE.rglob('*.[ch]pp'), SOURCE / 'CMakeLists.txt', SDK / 'robot/microduck/links.inc',
               SDK / 'robot/zero_copy.hpp', SDK / 'robot/diagnostics.hpp', SDK / 'robot/package_health.hpp',
               SDK / 'cmake/Lwrcl.cmake', SDK / 'cmake/RobotSDKConfig.cmake']
    for backend in ('common', 'zenoh'):
        sources += [p for p in (LWRCL / backend).rglob('*') if p.suffix in ('.hpp', '.cpp', '.inc', '.h')]
    if any(p.stat().st_mtime > built for p in sources if p.is_file()):
        return True
    stamp = inputs_stamp(binary)
    return binary in IMAGES and (not stamp.is_file() or stamp.read_text().strip() != image_id(IMAGES[binary]))


def built(binary):
    """Records the build image the binary came from (see stale)."""
    if binary in IMAGES:
        stamp = inputs_stamp(binary)
        stamp.write_text(image_id(IMAGES[binary]) + '\n')


def build_sil(force=False):
    if force or stale(SIL):
        print('duck_bridge（SIM 用 x86_64）をビルドします', flush=True)
        call(SDK / 'build', SOURCE, '--target', 'sil')
        built(SIL)
    return SIL


def host_path(path):
    """A path under dev-env or sdk as the Docker daemon sees it."""
    host = os.environ.get('ROBOT_HOST_WORKSPACE')
    if not host or SDK != Path('/sdk'):
        return path
    if path.is_relative_to(DEV):
        return Path(host) / path.relative_to(DEV)
    return Path(host).parent / 'sdk' / path.relative_to(SDK)


def build_robot(force=False):
    """aarch64 Yocto build plus its runtime libraries for stock Debian."""
    if force or stale(YOCTO):
        print('duck_bridge（機体用 aarch64）をビルドします', flush=True)
        call(SDK / 'build', SOURCE, '--target', 'yocto', '--backend', 'zenoh')
        built(YOCTO)
    if force or not (BUNDLE / 'SHA256SUMS').is_file() or YOCTO.stat().st_mtime > (BUNDLE / 'SHA256SUMS').stat().st_mtime:
        call('docker', 'run', '--rm', '--pull', 'never', '--user', f'{os.getuid()}:{os.getgid()}',
             '-v', f'{host_path(ART)}:/artifacts', '-v', f'{host_path(SDK)}:/sdk:ro',
             'robot-dev-lwrcl-cross:local', 'bash', '/sdk/tools/duck-bridge-bundle',
             '/artifacts/bin/lwrcl/zenoh/duck_bridge', '/artifacts/bin/duck-bridge/aarch64')
    return BUNDLE


def bundle_tar(folder):
    """The verified bundle as one tar, with a checked list of members."""
    data = io.BytesIO()
    names = ['GLIBC', 'SHA256SUMS', *(f'bin/{p.name}' for p in sorted((folder / 'bin').iterdir())),
             *(f'lib/{p.name}' for p in sorted((folder / 'lib').iterdir()))]
    for name in names:
        path = folder / name
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+/-]*', name):
            raise ValueError(f'Invalid bundle file: {path}')
    binary = (folder / 'bin/duck_bridge').read_bytes()
    if binary[:6] != b'\x7fELF\x02\x01' or binary[18:20] != b'\xb7\x00':
        raise ValueError('Expected an AArch64 duck_bridge')
    with tarfile.open(fileobj=data, mode='w', format=tarfile.PAX_FORMAT) as tar:
        for name in names:
            info = tar.gettarinfo(str(folder / name), arcname=name)
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            info.mtime = 0
            with open(folder / name, 'rb') as f:
                tar.addfile(info, f)
    return data.getvalue()


def ssh_command(target, parser, probe=True):
    """Same SSH options as the other duck robot commands."""
    port = os.environ.get('MICRODUCK_PORT', '22')
    if not re.fullmatch('[0-9]{1,5}', port) or not 1 <= int(port) <= 65535:
        parser.error('MICRODUCK_PORT は 1〜65535 で指定してください')
    home = Path.home() / 'host_home' if SDK == Path('/sdk') else Path.home()

    def ssh_path(variable, filename):
        path = Path(os.environ.get(variable, home / '.ssh' / filename))
        host = os.environ.get('ROBOT_HOST_HOME')
        if SDK == Path('/sdk') and host and path.is_relative_to(host) and not path.is_relative_to(home):
            path = home / path.relative_to(host)
        if not path.is_file():
            parser.error(f'{path} がありません。{variable} を確認してください')
        return str(path)
    ssh = ['ssh', '-F', '/dev/null', '-p', port, '-i', ssh_path('MICRODUCK_KEY', 'id_ed25519'),
           '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=8',
           '-o', 'UserKnownHostsFile=' + ssh_path('MICRODUCK_KNOWN_HOSTS', 'known_hosts'),
           '-T', '-o', 'BatchMode=yes', '-o', 'ServerAliveInterval=5', target]
    if probe:  # before any build or upload: an unreachable robot is told at once, with ssh's own error
        import cli_guard
        cli_guard.ssh_reachable(ssh, target, 'duck')
    return ssh


def remote_script():
    return (SDK / 'tools/duck-bridge-unit').read_text().replace(
        '# INSERT_PEER', (SDK / 'tools/duck-peer').read_text())


REMOTE_WARNING = (
    '警告: --remote-commands を付けると、この機体と同じネットワークにいる誰でも、duck_bridge に速度（cmd_vel）、'
    '有効化（cmd_enable）、スキル、頭、口の指令を送れます。認証も暗号化もありません。'
    'duck_bridge の安全規則（指令切れの見張り、持ち上げや転倒での停止と再開の手順）は働きますが、'
    '誰が送ったかは区別しません。閉じた、信頼できるネットワークだけで使ってください。'
    '付けずに配布し直すと、機体の上のプロセスからの指令だけに戻ります。')


def commands_mode(args):
    return 'network' if getattr(args, 'remote_commands', False) else 'robot'


def settle_port(ssh, unit, address, port, previous, target):
    """After an interrupted deploy: make this PC's endpoint record match what the robot installed.
    The remote script keeps running once the upload is complete, so it may have finished."""
    import duck_peers
    try:
        installed = subprocess.run([*ssh, shlex.join(['sed', '-n', 's/^Environment=DUCK_PORT=//p',
                                                       f'.config/systemd/user/{unit}'])],
                                   capture_output=True, text=True, timeout=15).stdout.strip()
    except (subprocess.SubprocessError, OSError, KeyboardInterrupt):
        installed = None
    if installed == str(port):
        return  # the new record is right
    if installed and previous and previous.splitlines()[0].endswith(':' + installed):
        duck_peers.write(address, previous.splitlines()[0], target)
    elif installed == '':
        address.unlink(missing_ok=True)  # nothing installed on the robot
    elif installed is None:
        print(f'中断しました。機体で {unit} が入ったか確認できませんでした。もう一度 deploy してください', file=sys.stderr)
    else:
        duck_peers.write(address, f'tcp/{duck_peers.robot_ip(target)}:{installed}', target)


def robot(args, target, parser):
    import duck_peers
    ssh = ssh_command(target, parser)
    script = remote_script()
    if args.action == 'deploy':
        mode = commands_mode(args)
        if mode == 'network':
            print(REMOTE_WARNING, file=sys.stderr, flush=True)
        payload = bundle_tar(build_robot(args.rebuild))
        digest = hashlib.sha256(payload).hexdigest()
        print('deploy duck_bridge', 'SHA256=' + digest, f'({len(payload) // 1024} KiB)', flush=True)
        address, port, previous = duck_peers.reserve(target, PEER_KEY, False)
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            subprocess.run([*ssh, shlex.join(['sh', '-c', script, 'duck-bridge', 'deploy', digest, str(port), mode])],
                           input=payload, check=True)
        except subprocess.CalledProcessError:
            if previous:
                duck_peers.write(address, previous.splitlines()[0], target)
            else:
                address.unlink(missing_ok=True)
            raise
        except BaseException:
            settle_port(ssh, 'microduck-bridge.service', address, port, previous, target)
            raise
        print(f'duck_bridge は tcp/{duck_peers.robot_ip(target)}:{port} で待ち受けています。'
              'duck live で見て、duck record で記録できます', flush=True)
        print('指令（速度・有効化・スキル・頭・口）を受け付ける相手: ' +
              ('ネットワーク上のすべて（--remote-commands）' if mode == 'network' else
               'この機体の上のプロセスだけ（PC からの目標を受け取るアプリでは、目標の配信でも機体が動きます）'), flush=True)
        return
    option = str(args.lines) if args.action == 'logs' else '-'
    if args.action == 'status':
        status = subprocess.run([*ssh, 'sh', '-s', '--', args.action, option], input=script, text=True,
                                stdout=subprocess.PIPE)
        out = status.stdout
        print(out, end='')
        if status.returncode == 255:  # ssh itself failed: never report a status that was not read
            sys.exit(255)
        if 'Commands=network' in out:
            print('指令の受け付け: ネットワーク上のすべて（--remote-commands で配布。認証なし）')
        elif 'Commands=robot-only' in out:
            print('指令の受け付け: この機体の上のプロセスだけ（既定。PC からの目標を受け取るアプリでは、目標の配信でも機体が動きます）')
        return
    subprocess.run([*ssh, 'sh', '-s', '--', args.action, option], input=script, text=True, check=True)
    if args.action == 'remove':
        duck_peers.endpoint(target, PEER_KEY).unlink(missing_ok=True)


# ---- SIM: the managed container runs the bridge like an app service ----------

def sim_environment(folder, socket=None):
    import duck_sim_units
    if socket is None:
        return duck_sim_units.environment(folder)
    # During boot the socket file is not published yet.
    env = dict(os.environ, MICRODUCK_BACKEND='robotd', MICRODUCK_SOCKET=socket, DUCK_NAMESPACE='/sim',
               LD_LIBRARY_PATH='/tools/native:' + os.getenv('LD_LIBRARY_PATH', ''))
    env.pop('ROS_DOMAIN_ID', None)
    return env


def sim_upload():
    import duck_sim_units
    data = SIL.read_bytes()
    if data[:6] != b'\x7fELF\x02\x01' or data[18:20] != b'\x3e\x00':
        raise ValueError('Expected the x86_64 SIL build of duck_bridge')
    digest = hashlib.sha256(data).hexdigest().encode()
    header = json.dumps([['bin/duck_bridge', len(data)], ['lib/sha256', len(digest)]]).encode()
    return io.BytesIO(header + b'\n' + data + digest)


def sim_verify():
    import s1_project_device as units
    folder = ROOT / NAME
    binary = Path(units.executable(str(folder)))
    digest = (folder / 'current/lib/sha256').read_text()
    if binary.is_symlink() or hashlib.sha256(binary.read_bytes()).hexdigest() != digest:
        raise ValueError('SIM に配布した duck_bridge のファイルが変わっています。duck bridge deploy --sim で配布し直してください')


def sim_service(action, lines=100, socket=None):
    """Runs inside the managed container, which owns the bridge's PID."""
    import s1_project_device as units
    ROOT.mkdir(parents=True, exist_ok=True)
    installed = NAME in units.names(str(ROOT))
    if action == 'boot':
        # A managed SIM always offers the bridge, unless it was removed on purpose.
        runtime = lambda folder: sim_environment(folder, socket)
        if DISABLED.exists():
            return
        if not installed:
            print(units.service(str(ROOT), 'deploy', NAME, sim_upload(), runtime=runtime))
        # The managed SIM was explicitly started. Its bridge is a dependency.
        sim_verify()
        print(units.service(str(ROOT), 'start', NAME, runtime=runtime))
        return
    if action == 'active':
        return print('active' if installed and units.running(str(ROOT / NAME)) else 'inactive')
    if action == 'deploy':
        DISABLED.unlink(missing_ok=True)
        return print(units.service(str(ROOT), 'deploy', NAME, sim_upload(), runtime=sim_environment))
    if not installed:
        raise ValueError('SIM に duck_bridge が配布されていません。duck bridge deploy --sim を実行してください')
    if action == 'logs':
        return print(units.tail(str(ROOT / NAME), lines))
    if action in ('start', 'restart'):
        sim_verify()
    if action == 'remove':
        DISABLED.touch()
    print(units.service(str(ROOT), action, NAME, runtime=sim_environment))


def sim(args):
    import fcntl
    import duck_sim_units
    if args.action == 'deploy':
        build_sil(args.rebuild)
    ART.mkdir(parents=True, exist_ok=True)
    with duck_sim_units.LOCK.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cid = duck_sim_units.container()
        if args.action == 'logs':
            log = ROOT / NAME / 'app.log'
            return subprocess.run(['tail', '-n', str(args.lines), log], check=True) if log.is_file() else print('ログはまだありません')
        if not cid:
            if args.action in ('stop', 'status', 'remove'):
                installed = (ROOT / NAME / 'current').exists()
                if args.action == 'remove':
                    import shutil
                    shutil.rmtree(ROOT / NAME, ignore_errors=True)
                    DISABLED.parent.mkdir(parents=True, exist_ok=True)
                    DISABLED.touch()
                    PINNED.unlink(missing_ok=True)
                    return print('SIM の duck_bridge を削除しました')
                return print(f'{NAME} {"inactive" if installed else "not deployed"}（SIM は動いていません）')
            if args.action == 'deploy':
                (ROOT / NAME / 'process').unlink(missing_ok=True)
                PINNED.unlink(missing_ok=True)
                return sim_service('deploy')
            # Starting the managed SIM boots the bridge (and enabled apps) by itself.
            cid = duck_sim_units.launch()
        if args.action in ('start', 'restart'):
            PINNED.touch()
        elif args.action in ('stop', 'remove', 'deploy'):
            PINNED.unlink(missing_ok=True)
        try:
            subprocess.run(['docker', 'exec', cid, 'python3', '-B', '/sdk/tools/duck_bridge.py', 'sim-service',
                            args.action], check=True)
        finally:
            if not sim_busy(cid):
                subprocess.run(['docker', 'stop', '-t', '30', cid], check=True)


def keeps_sim(cid):
    """True while a bridge the user started explicitly runs in the managed SIM."""
    if not PINNED.exists():
        return False
    state = subprocess.run(['docker', 'exec', cid, 'python3', '-B', '/sdk/tools/duck_bridge.py', 'sim-service',
                            'active'], text=True, stdout=subprocess.PIPE, check=False).stdout
    return state.strip() == 'active'


def sim_busy(cid):
    """Keep the managed SIM while a pinned bridge or any app service runs in it."""
    apps = subprocess.run(['docker', 'exec', cid, 'python3', '-B', '/sdk/tools/duck_sim_units.py', 'service',
                           'installed', 'all', '0'], text=True, stdout=subprocess.PIPE, check=True).stdout
    return keeps_sim(cid) or any(' active ' in line for line in apps.splitlines())


def main(argv, resolve_target=None):
    parser = argparse.ArgumentParser(prog='duck bridge', description=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=ACTIONS)
    parser.add_argument('target', nargs='?', metavar='USER@HOST', help='省略時は duck select で選んだ機体')
    parser.add_argument('--sim', action='store_true', help='この PC の SIM（常駐用のコンテナ）で動かす')
    parser.add_argument('-n', '--lines', type=int, default=100, help='logs: 表示する行数（1〜500）')
    parser.add_argument('--rebuild', action='store_true', help='deploy: 最新でもビルドし直す')
    parser.add_argument('--remote-commands', action='store_true',
                        help='deploy: ネットワーク上の PC からの指令も受け付ける（既定は機体の上のプロセスだけ。認証なし）')
    args = parser.parse_args(argv)
    if not 1 <= args.lines <= 500:
        parser.error('行数は 1〜500 で指定してください')
    if args.remote_commands and (args.sim or args.action != 'deploy'):
        parser.error('--remote-commands は機体への deploy にだけ指定できます')
    if args.sim:
        if args.target:
            parser.error('--sim のときは機体（USER@HOST）を指定しません')
        return sim(args)
    try:
        target = resolve_target(args.target) if resolve_target else args.target
    except ValueError as exc:
        parser.error(str(exc))
    if not target:
        parser.error('機体を USER@HOST で指定するか、先に duck select USER@HOST を実行してください')
    return robot(args, target, parser)


if __name__ == '__main__':
    sys.path.insert(0, str(SDK / 'tools'))
    if len(sys.argv) >= 3 and sys.argv[1] == 'sim-service':
        try:
            sim_service(sys.argv[2])
        except (OSError, ValueError, RuntimeError) as exc:
            sys.exit(str(exc))
    elif sys.argv[1:2] == ['build']:
        print(build_sil(True) if sys.argv[2:] == ['sil'] else build_robot(True))
    else:
        try:
            main(sys.argv[1:])
        except subprocess.CalledProcessError as exc:
            sys.exit(exc.returncode or 1)
        except (OSError, ValueError, RuntimeError) as exc:
            sys.exit(str(exc))
