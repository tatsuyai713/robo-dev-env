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


def call(*cmd, **kwargs):
    print('+', *map(str, cmd), flush=True)
    return subprocess.run(list(map(str, cmd)), check=True, **kwargs)


def stale(binary):
    """True when a source of the bridge is newer than the built binary."""
    if not binary.is_file():
        return True
    built = binary.stat().st_mtime
    sources = [*SOURCE.rglob('*.[ch]pp'), SOURCE / 'CMakeLists.txt', SDK / 'robot/microduck/links.inc',
               SDK / 'robot/zero_copy.hpp', SDK / 'robot/diagnostics.hpp', SDK / 'robot/package_health.hpp']
    return any(p.stat().st_mtime > built for p in sources if p.is_file())


def build_sil(force=False):
    if force or stale(SIL):
        call(SDK / 'build', SOURCE, '--target', 'sil')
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
        call(SDK / 'build', SOURCE, '--target', 'yocto', '--backend', 'zenoh')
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


def ssh_command(target, parser):
    """Same SSH options as the other duck robot commands."""
    port = os.environ.get('MICRODUCK_PORT', '22')
    if not re.fullmatch('[0-9]{1,5}', port) or not 1 <= int(port) <= 65535:
        parser.error('Expected MICRODUCK_PORT in 1..65535')
    home = Path.home() / 'host_home' if SDK == Path('/sdk') else Path.home()

    def ssh_path(variable, filename):
        path = Path(os.environ.get(variable, home / '.ssh' / filename))
        host = os.environ.get('ROBOT_HOST_HOME')
        if SDK == Path('/sdk') and host and path.is_relative_to(host) and not path.is_relative_to(home):
            path = home / path.relative_to(host)
        if not path.is_file():
            parser.error(f'Missing {path}. Check {variable}.')
        return str(path)
    return ['ssh', '-F', '/dev/null', '-p', port, '-i', ssh_path('MICRODUCK_KEY', 'id_ed25519'),
            '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=8',
            '-o', 'UserKnownHostsFile=' + ssh_path('MICRODUCK_KNOWN_HOSTS', 'known_hosts'),
            '-T', '-o', 'BatchMode=yes', '-o', 'ServerAliveInterval=5', target]


def remote_script():
    return (SDK / 'tools/duck-bridge-unit').read_text().replace(
        '# INSERT_PEER', (SDK / 'tools/duck-peer').read_text())


def robot(args, target, parser):
    import duck_peers
    ssh = ssh_command(target, parser)
    script = remote_script()
    if args.action == 'deploy':
        payload = bundle_tar(build_robot(args.rebuild))
        digest = hashlib.sha256(payload).hexdigest()
        print('deploy duck_bridge', 'SHA256=' + digest, f'({len(payload) // 1024} KiB)', flush=True)
        address, port, previous = duck_peers.reserve(target, PEER_KEY, False)
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            subprocess.run([*ssh, shlex.join(['sh', '-c', script, 'duck-bridge', 'deploy', digest, str(port)])],
                           input=payload, check=True)
        except BaseException:
            if previous:
                duck_peers.write(address, previous.splitlines()[0], target)
            else:
                address.unlink(missing_ok=True)
            raise
        print(f'duck_bridge listens on tcp/{duck_peers.robot_ip(target)}:{port}. '
              'View with duck live, record with duck record.', flush=True)
        return
    option = str(args.lines) if args.action == 'logs' else '-'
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
        raise ValueError('Changed SIM bridge binary. Run duck bridge deploy --sim')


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
            return print(units.service(str(ROOT), 'deploy', NAME, sim_upload(), runtime=runtime))
        if units.registration(str(ROOT / NAME))['enabled']:
            sim_verify()
            print(units.service(str(ROOT), 'start', NAME, runtime=runtime))
        return
    if action == 'active':
        return print('active' if installed and units.running(str(ROOT / NAME)) else 'inactive')
    if action == 'deploy':
        DISABLED.unlink(missing_ok=True)
        return print(units.service(str(ROOT), 'deploy', NAME, sim_upload(), runtime=sim_environment))
    if not installed:
        raise ValueError('duck_bridge is not deployed in SIM. Run duck bridge deploy --sim')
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
            return subprocess.run(['tail', '-n', str(args.lines), log], check=True) if log.is_file() else print('No log')
        if not cid:
            if args.action in ('stop', 'status', 'remove'):
                installed = (ROOT / NAME / 'current').exists()
                if args.action == 'remove':
                    import shutil
                    shutil.rmtree(ROOT / NAME, ignore_errors=True)
                    DISABLED.parent.mkdir(parents=True, exist_ok=True)
                    DISABLED.touch()
                    PINNED.unlink(missing_ok=True)
                    return print('duck_bridge removed from SIM')
                return print(f'{NAME} {"inactive" if installed else "not deployed"} (no SIM running)')
            if args.action == 'deploy':
                DISABLED.unlink(missing_ok=True)
            # Starting the managed SIM boots the bridge (and enabled apps) by itself.
            cid = duck_sim_units.launch()
        if args.action in ('deploy', 'start', 'restart'):
            PINNED.touch()
        elif args.action in ('stop', 'remove'):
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
    parser = argparse.ArgumentParser(prog='duck bridge', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=ACTIONS)
    parser.add_argument('target', nargs='?', metavar='USER@HOST', help='Defaults to duck select USER@HOST')
    parser.add_argument('--sim', action='store_true', help='Use the managed SIM container')
    parser.add_argument('-n', '--lines', type=int, default=100, help='logs: number of lines (1..500)')
    parser.add_argument('--rebuild', action='store_true', help='deploy: rebuild even when up to date')
    args = parser.parse_args(argv)
    if not 1 <= args.lines <= 500:
        parser.error('Expected 1..500 lines')
    if args.sim:
        if args.target:
            parser.error('Do not specify a robot with --sim')
        return sim(args)
    try:
        target = resolve_target(args.target) if resolve_target else args.target
    except ValueError as exc:
        parser.error(str(exc))
    if not target:
        parser.error('Specify USER@HOST or run duck select USER@HOST first.')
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
