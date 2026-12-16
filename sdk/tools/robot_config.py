"""Per-robot defaults shared between WSL and the desktop."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

SDK = Path(__file__).resolve().parents[1]
DEV = Path('/robo-dev-env/dev-env') if SDK == Path('/sdk') else SDK.parent/'dev-env'
WORK = Path('/robo-dev-env/workspace') if SDK == Path('/sdk') else SDK.parent/'workspace'
ENGINES = ('mujoco', 'isaac')
COMMON = {
    'sim.engine': ('mujoco', ENGINES, 'パッケージの物理シミュレーション'),
    'sim.live': (False, ('true', 'false'), 'Lichtblick を開く'),
    'train.engine': ('mujoco', ENGINES, '目標追従の学習エンジン'),
    'train.seed': (43, (0, 2**32-1), '目標追従の乱数シード'),
}
OPTIONS = {
    's1': {**COMMON, 'sim.camera': ('robot', ('robot', 'pinhole'),
                                    'SIM カメラのレンズ (選択中の機体の測定値 / 歪みなし)'),
           'train.physics_generations': (3, (1, 10000), '目標追従の物理学習世代数'),
           'train.parallel': (16, (1, 4096), '学習で同時に進める車体の数'),
           'train.device': ('auto', ('auto', 'cpu', 'gpu'), '学習の計算に使う装置 (auto はエンジンと並列数で速いほう / CPU / NVIDIA GPU。GPU が使えない環境では自動で CPU)')},
    'duck': {**COMMON, 'sim.backend': ('robotd', ('robotd', 'mujoco'), 'MuJoCo 接続方式 (robotd / 直接接続)'),
             'train.engine': ('mujoco', ('mujoco', 'surrogate', 'isaac'),
                              '学習エンジン (MuJoCo の物理 / robotd SIM に合わせた近似モデル / Isaac は従来の固定学習だけ)'),
             'train.parallel': (384, (1, 8192), '学習で同時に歩かせるダックの数'),
             'train.device': ('auto', ('auto', 'cpu', 'gpu'), '学習の計算に使う装置 (auto はエンジンと並列数で速いほう / CPU / NVIDIA GPU。GPU が使えない環境では自動で CPU)')},
}


def path(robot):
    return WORK/'settings'/f'{robot}.json'


def parse(robot, key, value):
    if key not in OPTIONS[robot]:
        raise ValueError(f'Unknown setting {key}. Run {robot} config')
    default, choices, _ = OPTIONS[robot][key]
    raw = str(value).lower()
    if type(default) is int:
        if raw.isascii() and raw.isdecimal() and choices[0] <= int(raw) <= choices[1]:
            return int(raw)
    elif raw in choices:
        return raw == 'true' if isinstance(default, bool) else raw
    raise ValueError(f'{key}: expected {choices}')


def read(robot):
    file = path(robot)
    if not file.exists():
        return {}
    data = json.loads(file.read_text())
    if not isinstance(data, dict):
        raise ValueError(f'Invalid {file}. Run {robot} config reset')
    return {k: parse(robot, k, v) for k, v in data.items()}


def main(robot, argv):
    parser = argparse.ArgumentParser(prog=f'{robot} config')
    sub = parser.add_subparsers(dest='op')
    for op in ('list', 'path', 'get', 'set', 'reset'):
        p = sub.add_parser(op)
        if op in ('get', 'set', 'reset'):
            p.add_argument('key', nargs='?' if op == 'reset' else None)
        if op == 'set':
            p.add_argument('value')
    args = parser.parse_args(argv)
    file = path(robot)
    if args.op == 'path':
        return print(file)
    if args.op in ('reset', 'set'):
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = read(robot) if args.key else {}
            if args.op == 'set':
                data[args.key] = parse(robot, args.key, args.value)
            elif args.key:
                if args.key not in OPTIONS[robot]:
                    parser.error('Unknown setting')
                data.pop(args.key, None)
            with tempfile.NamedTemporaryFile('w', dir=file.parent, delete=False) as tmp:
                json.dump(data, tmp, indent=2, sort_keys=True)
                tmp.write('\n')
            os.replace(tmp.name, file)
    data = read(robot)
    if args.op == 'get':
        if args.key not in OPTIONS[robot]:
            parser.error('Unknown setting')
        return print(json.dumps(data.get(args.key, OPTIONS[robot][args.key][0])).strip('"'))
    print(file)
    for key, (default, choices, description) in OPTIONS[robot].items():
        value = str(data.get(key, default)).lower()
        marker = '*' if key in data else ' '
        print(f'{marker} {key:26} {value:10} {description} {choices}')
    print(f'* 保存済み   {robot} config set sim.engine isaac   |   {robot} config reset [KEY]')


def simulate(robot, engine, command):
    print(f'{robot} SIM engine={engine}', flush=True)
    env = os.environ.copy()
    env.pop('ROBOT_ISAAC_SOCKET', None)
    if robot == 's1' and engine == 'isaac':
        print('S1 hybrid SIM: PhysX CPU translation + MuJoCo wheels, yaw, contacts and camera', flush=True)
    if engine == 'mujoco':
        os.execve(command[0], command, env)
    if env.get('ACCEPT_EULA') != 'Y':
        raise SystemExit('Review the NVIDIA license. If accepted, run with ACCEPT_EULA=Y.')
    if robot == 'duck' and not (DEV/'artifacts/isaac/microduck/microduck.usd').is_file():
        raise SystemExit(f'Generate USD first: {DEV}/scripts/isaac import-microduck')
    env.pop('ACCEPT_EULA', None)
    host = Path(env.get('ROBOT_HOST_WORKSPACE') or DEV)
    with tempfile.TemporaryDirectory(dir=DEV/'artifacts', prefix='ipc-') as tmp:
        folder = Path(tmp)
        name = 'robot-' + folder.name
        mount = host/'artifacts'/folder.name
        local = Path('/robo-dev-env/dev-env/artifacts')/folder.name if robot == 'duck' else folder
        env['ROBOT_ISAAC_SOCKET'] = str(local/'physics.sock')
        cmd = [DEV/'scripts/workspace', 'run', '--rm', '-T', '--name', name, '--no-deps',
               '--pull', 'never', '-v', f'{mount}:/ipc', '-v', f'{host}/vendor/microduck-policies:/policies:ro',
               'isaac', './isaaclab.sh', '-p', '/robot-learning/isaac_session.py', robot]
        process = subprocess.Popen(cmd, cwd=DEV)
        try:
            deadline = time.monotonic() + 180
            while not (folder/'ready').exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise SystemExit('Isaac SIM failed to start. Check the Isaac image, GPU and logs above.')
                time.sleep(.2)
            status = subprocess.call(command, env=env)
            if status:
                raise SystemExit(status)
            if not (folder/'connected').exists():
                raise SystemExit('SIM did not connect to Isaac')
        finally:
            if process.poll() is None:
                subprocess.run(['docker', 'stop', '-t', '3', name], stdout=subprocess.DEVNULL)
                process.wait(timeout=30)


if __name__ == '__main__':
    import sys
    try:
        main(sys.argv[1], sys.argv[2:])
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
