"""An arm64 Debian 13 board stand-in with systemd, for trying `duck project deploy APP HOST` without a robot.

  python3 sdk/tools/duck_standin.py up [--name SUFFIX]     start it, print the duck environment variables
  python3 sdk/tools/duck_standin.py goal X Y SECONDS [--name SUFFIX]  publish microduck/goal, record MCAP and ground truth
  python3 sdk/tools/duck_standin.py down [--name SUFFIX]   remove its containers

Three containers share one network namespace (on robot-dev-env_default, so the dev container can reach it):
  body    the MuJoCo body server of microduck_rl (robot-dev-robotd:local), keyframe SIT, at 127.0.0.1:7801
  robotd  the x86_64 robotd of robot-dev-duck-fake-robot:trixie with --sim, socket in a shared directory
  board   robot-dev-duck-systemd-robot:trixie (MicroduckSystemdRobot.Dockerfile): linux/arm64 under qemu-user,
          systemd as PID 1, user microduck with a lingering user manager, sshd, /run/robotd.sock -> shared socket
The board's eth0 is renamed wlan0, because the robot's Zenoh launcher (duck-peer) listens on wireless
addresses only. What it does not have: motors, updaterd, configd, the board's kernel and its real timing
(everything aarch64 is emulated, several times slower than the board).
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

SDK = Path(__file__).resolve().parents[1]
INSIDE = SDK == Path('/sdk')
DEV = Path('/robo-dev-env/dev-env') if INSIDE else SDK.parent/'dev-env'
WORK = Path('/robo-dev-env/workspace') if INSIDE else SDK.parent/'workspace'
BOARD_IMAGE = 'robot-dev-duck-systemd-robot:trixie'
FAKE_IMAGE = 'robot-dev-duck-fake-robot:trixie'
ROBOTD_IMAGE = 'robot-dev-robotd:local'
NETWORK = 'robot-dev-env_default'
RL = DEV/'vendor/microduck_rl'
SHIPPED = DEV/'vendor/microduck-policies'
DOCKERFILE = DEV/'containers/MicroduckSystemdRobot.Dockerfile'


def host_path(path):
    host = os.environ.get('ROBOT_HOST_WORKSPACE')
    return str(Path(host)/Path(path).relative_to(DEV)) if INSIDE and host else str(path)


def board_name(value):
    # up() replaces the instance directory, so the name must be a single component.
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,54}', value):
        raise argparse.ArgumentTypeError('機体名は英数字で始め、英数字、ハイフン、下線で 55 文字以内にしてください')
    return value


def names(suffix):
    board_name(suffix)
    return {part: f'robot-dev-duck-standin-{suffix}-{part}' for part in ('body', 'robotd', 'board')}


def state_dir(suffix):
    return DEV/'artifacts/duck-standin'/board_name(suffix)


def run(*cmd, **kwargs):
    return subprocess.run(list(map(str, cmd)), check=True, text=True, **kwargs)


def image(name):
    return subprocess.run(['docker', 'image', 'inspect', name], capture_output=True).returncode == 0


def missing():
    """What is missing to start the stand-in, or None."""
    if shutil.which('docker') is None:
        return 'docker'
    for name in (ROBOTD_IMAGE, FAKE_IMAGE):
        if not image(name):
            return name
    if not Path('/proc/sys/fs/binfmt_misc/qemu-aarch64').exists():
        return 'binfmt qemu-aarch64'
    if not (RL/'src').is_dir():
        return str(RL)
    return None


def down(suffix):
    for name in names(suffix).values():
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True)


def board(suffix, *cmd, user='microduck', **kwargs):
    return run('docker', 'exec', '-u', user, '-e', 'XDG_RUNTIME_DIR=/run/user/1000', names(suffix)['board'], *cmd,
               capture_output=True, **kwargs)


def up(suffix='test', build=False):
    if missing():
        raise RuntimeError(f'疑似ボードに必要なものがありません: {missing()}')
    if build or not image(BOARD_IMAGE):
        empty = state_dir(suffix)/'empty'
        empty.mkdir(parents=True, exist_ok=True)
        run('docker', 'build', '--platform', 'linux/arm64', '-t', BOARD_IMAGE, '-f', DOCKERFILE, empty)
    down(suffix)
    folder = state_dir(suffix)
    shutil.rmtree(folder, ignore_errors=True)
    (folder/'shared').mkdir(parents=True)
    (folder/'shared').chmod(0o777)
    # Clones of the board image must not share their ROS namespace.
    (folder/'machine-id').write_text(uuid.uuid4().hex + '\n')
    keys = folder/'keys'
    keys.mkdir()
    for path, comment in ((keys/'id_ed25519', 'duck-standin-client'), (keys/'ssh_host_ed25519_key', 'duck-standin')):
        run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', comment, '-f', path)
    shutil.copy(keys/'id_ed25519.pub', keys/'authorized_keys')
    shutil.copy(DEV/'vendor/microduck/deploy/robotd.toml', keys/'robotd.toml')
    # Private keys stay 0600: root in the containers reads them anyway (fake-robot-keys installs the host key).
    for path in keys.iterdir():
        path.chmod(0o600 if path.name in ('id_ed25519', 'ssh_host_ed25519_key') else 0o644)
    name = names(suffix)
    try:
        run('docker', 'run', '-d', '--name', name['body'], '--network', NETWORK, '--hostname', f'standin-{suffix}',
            '-v', f'{host_path(RL)}:/robo-dev-env/dev-env/vendor/microduck_rl:ro',
            '-e', 'PYTHONPATH=/robo-dev-env/dev-env/vendor/microduck_rl/src', '-e', 'PYTHONDONTWRITEBYTECODE=1',
            '--entrypoint', 'python3', ROBOTD_IMAGE, '-m', 'mjlab_microduck.sim.body_server', '--headless',
            '--scene', '/robo-dev-env/dev-env/vendor/microduck_rl/src/mjlab_microduck/robot/microduck/scene_backlash.xml',
            '--keyframe', 'SIT', stdout=subprocess.DEVNULL)
        address = run('docker', 'inspect', '-f', '{{(index .NetworkSettings.Networks "%s").IPAddress}}' % NETWORK,
                      name['body'], capture_output=True).stdout.strip()
        # The board's robotd unit, reduced: root instead of User=root Group=robot, the socket open to the board's user.
        script = ('ort=$(ls /usr/local/lib/libonnxruntime.so.* | head -n1); cd /var/lib/robot; '
                  'RUST_LOG=info ORT_DYLIB_PATH="$ort" DUCK_RUNTIME_DIR=/run/robotd DUCK_IDENTITY=duck-standin '
                  'robotd --sim 127.0.0.1:7801 --params /keys/robotd.toml --socket /shared/robotd.sock '
                  '> /shared/robotd.log 2>&1 & '
                  'while ! test -S /shared/robotd.sock; do sleep 0.2; done; chmod 666 /shared/robotd.sock; '
                  'ln -sf /shared/robotd.sock /run/robotd.sock; wait')
        run('docker', 'run', '-d', '--name', name['robotd'], '--network', f'container:{name["body"]}',
            '-v', f'{host_path(folder)}/keys:/keys:ro', '-v', f'{host_path(folder)}/shared:/shared',
            '-v', f'{host_path(SHIPPED)}:/opt/robot/policies/current:ro', '--entrypoint', 'sh', FAKE_IMAGE, '-c', script,
            stdout=subprocess.DEVNULL)
        # --privileged stays: systemd as PID 1 needs a writable private cgroup tree (Docker mounts it read-only
        # without it, and cgroupns=host with a rw bind would hand the host's tree over instead), and renaming
        # eth0 needs NET_ADMIN. The board is a local test container on robot-dev-env_default, nothing else.
        run('docker', 'run', '-d', '--name', name['board'], '--platform', 'linux/arm64', '--privileged',
            '--cgroupns', 'private', '--tmpfs', '/run', '--tmpfs', '/run/lock', '--network', f'container:{name["body"]}',
            '-v', f'{host_path(folder)}/machine-id:/etc/machine-id:ro',
            '-v', f'{host_path(folder)}/keys:/keys:ro', '-v', f'{host_path(folder)}/shared:/shared', BOARD_IMAGE,
            stdout=subprocess.DEVNULL)
        deadline = time.monotonic() + 600
        while True:
            ready = subprocess.run(['docker', 'exec', name['board'], 'sh', '-c',
                                    'test -S /run/robotd.sock && systemctl is-active ssh && '
                                    'systemctl is-active user@1000.service'], capture_output=True, text=True)
            if ready.returncode == 0:
                break
            if time.monotonic() > deadline:
                log = folder/'shared/robotd.log'
                raise RuntimeError('疑似ボードが起動しません:\n' + ready.stdout + ready.stderr
                                   + (log.read_text()[-2000:] if log.exists() else ''))
            time.sleep(2)
        # duck-peer listens on wireless addresses only: present the board's network interface as wlan0.
        run('docker', 'exec', name['board'], 'sh', '-c',
            'ip link set eth0 down && ip link set eth0 name wlan0 && ip link set wlan0 up', capture_output=True)
        # robotd with the board's config holds the seated pose until its policy is enabled: the gamepad's
        # Start button, robotctl robot enable on a board. The policy then stands the duck up.
        run('docker', 'exec', name['robotd'], 'robotctl', 'robot', 'enable', capture_output=True)
        public = ' '.join((keys/'ssh_host_ed25519_key.pub').read_text().split()[:2])
        (keys/'known_hosts').write_text(f'{address} {public}\n')
    except BaseException:
        down(suffix)
        raise
    env = dict(MICRODUCK_KEY=str(keys/'id_ed25519'), MICRODUCK_KNOWN_HOSTS=str(keys/'known_hosts'), MICRODUCK_PORT='22')
    (folder/'env.json').write_text(json.dumps(dict(env, target=f'microduck@{address}')) + '\n')
    return f'microduck@{address}', env


def namespace(suffix):
    machine = board(suffix, 'cat', '/etc/machine-id').stdout.strip()
    return f'/duck_{machine[:12]}'


def goal(suffix, x, y, seconds, out):
    """Publish microduck/goal to the board's app from the dev container, record its topics and the ground truth."""
    sys.path.insert(0, str(SDK/'tools'))
    import duck_peers
    env = json.loads((state_dir(suffix)/'env.json').read_text())
    target = env['target']
    ns = namespace(suffix)
    peers = duck_peers.target_endpoints(target)
    config = duck_peers.peer_config(peers)
    out = Path(out)
    if not out.is_absolute():  # a bare name goes next to the other recordings
        out = WORK/'microduck/results/recordings'/out
    if not out.resolve().is_relative_to(WORK.resolve()):
        sys.exit(f'--out は {WORK} の下を指定してください（開発コンテナから記録するため）')
    out.parent.mkdir(parents=True, exist_ok=True)
    inside = lambda p: '/robo-dev-env/workspace/' + str(Path(p).relative_to(WORK))
    script = ('unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER ROS_DOMAIN_ID; source /opt/ros/jazzy/setup.bash; '
              f'ros2 bag record -s mcap --output {inside(out)} --regex "^{ns}/" & rec=$!; sleep 6; '
              f'timeout {seconds} ros2 topic pub -r 5 {ns}/microduck/goal geometry_msgs/msg/Point '
              f'"{{x: {x}, y: {y}, z: 0.0}}" > /dev/null; kill -TERM $rec; wait $rec')
    truth = subprocess.Popen(['docker', 'run', '--rm', '--name', names(suffix)['body'] + '-truth',
                              '--network', f'container:{names(suffix)["body"]}', '-v', f'{host_path(SDK)}:/sdk:ro',
                              '-e', 'PYTHONPATH=/sdk', '--entrypoint', 'python3', ROBOTD_IMAGE, '-c', TRUTH,
                              str(seconds + 8)], stdout=subprocess.PIPE, text=True)
    run(DEV/'scripts/workspace', 'run', '--no-deps', '-T', '--rm', '--pull', 'never',
        '--name', names(suffix)['body'] + '-goal', '-e', 'ZENOH_CONFIG_OVERRIDE=' + config,
        '-e', 'ZENOH_ROUTER_CHECK_ATTEMPTS=-1', 'dev', 'bash', '-c', script, cwd=DEV)
    samples = [json.loads(line) for line in truth.communicate()[0].splitlines() if line.startswith('{')]
    (out.parent/(out.name + '.truth.json')).write_text(json.dumps(samples) + '\n')
    return ns, samples


# Ground truth from the body server (port 7801 in the shared namespace), 10 Hz, as JSON lines.
# The protocol of sim.microduck.robotd.ground_truth, inlined: that module needs ROS 2 on the path.
TRUTH = '''
import json, math, socket, sys, time
sock = socket.create_connection(("127.0.0.1", 7801), timeout=2); stream = sock.makefile("rb")
def exchange(op, **fields):
    sock.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\\n")
    return json.loads(stream.readline())
exchange("hello", protocol=1, joints=15)
read = lambda: exchange("read")
end = time.monotonic() + float(sys.argv[1])
while time.monotonic() < end:
    b = read(); w, x, y, z = b["imu"]["quat"]
    print(json.dumps(dict(t=round(b["sim_time"], 3), x=round(b["trunk"][0], 4), y=round(b["trunk"][1], 4),
                          z=round(b["trunk"][2], 4), yaw=round(math.atan2(2*(w*z + x*y), 1 - 2*(y*y + z*z)), 4))),
          flush=True)
    time.sleep(0.1)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('up', 'down'):
        p = sub.add_parser(action)
        p.add_argument('--name', type=board_name, default='manual')
        if action == 'up':
            p.add_argument('--build', action='store_true')
    g = sub.add_parser('goal')
    g.add_argument('x', type=float)
    g.add_argument('y', type=float)
    g.add_argument('seconds', type=int)
    g.add_argument('--name', type=board_name, default='manual')
    g.add_argument('--out', type=Path, default=WORK/f'microduck/results/recordings/standin-{time.strftime("%Y%m%d-%H%M%S")}')
    args = parser.parse_args()
    if args.action == 'up':
        target, env = up(args.name, args.build)
        print('疑似ボード（arm64 Debian 13 + systemd、qemu で実行）を起動しました。次の環境変数で duck から使えます:')
        print('  export ' + ' '.join(f'{k}={v}' for k, v in env.items()))
        print(f'  duck project deploy APP {target}')
    elif args.action == 'down':
        down(args.name)
    else:
        ns, samples = goal(args.name, args.x, args.y, args.seconds, args.out)
        print(ns, len(samples), 'ground truth samples', samples[-1] if samples else None)


if __name__ == '__main__':
    main()
