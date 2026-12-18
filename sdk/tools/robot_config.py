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
    'lwrcl.backend': ('zenoh', ('zenoh', 'native'), '機体用アプリの通信方式。native は io.yaml の relay が必要'),
    'sim.engine': ('mujoco', ENGINES, 'パッケージの物理シミュレーション'),
    'sim.live': (False, ('true', 'false'), 'Lichtblick を開く'),
    'train.engine': ('mujoco', ENGINES, '目標追従の学習エンジン'),
    'train.seed': (43, (0, 2**32-1), '目標追従の乱数シード'),
}
# S1 training (s1 train --engine, --parallel, --device auto). The one place these limits are defined.
# Most chassis run.envs() may advance together, per engine. planar is a few array operations per step:
# 1,048,576 chassis take about 40 ms per step on the GPU and about 400 MB of GPU memory (an RTX A2000 with
# 3.5 GB free); MuJoCo runs one process per CPU core and Isaac one PhysX scene, measured up to 4096.
# Most chassis run.envs() may advance together, per S1 engine. planar: 1048576 chassis take 434 MiB of GPU memory
# with tensors=True (237 MiB with numpy values), measured with the S1 goal example's model on an RTX A2000 Laptop.
S1_PARALLEL = {'planar': 1048576, 'mujoco': 4096, 'isaac': 4096}
# device auto: the GPU from this many chassis on, when PyTorch can use CUDA (docs/MD/Technical/Environment/
# 06-learning.md). planar, observe -> model -> act -> step with numpy values, GPU vs 28 CPU threads: equal at 8192
# (1.9 ms per step), 1.6x at 16384, 2.2x at 65536, 3x at 1048576 (6x and 10x with tensors=True). Isaac: the CPU
# was faster up to its cap of 4096 (60 s vs 64 s): never the GPU. MuJoCo computes on the CPU.
S1_AUTO_GPU = {'planar': 16384, 'isaac': None, 'mujoco': None}
S1_ENGINES = tuple(S1_PARALLEL)

OPTIONS = {
    's1': {**COMMON, 'sim.camera': ('robot', ('robot', 'pinhole'),
                                    'SIM カメラのレンズ (選択中の機体の測定値 / 歪みなし)'),
           'train.engine': ('mujoco', S1_ENGINES, '目標追従の学習エンジン (planar は平面シミュレーターだけ)'),
           'train.physics_generations': (3, (1, 10000), '目標追従の物理学習世代数'),
           'train.parallel': (16, (1, max(S1_PARALLEL.values())),
                              '学習で同時に進める車体の数 (mujoco と isaac は 4096 まで、planar は 1048576 まで)'),
           'train.device': ('auto', ('auto', 'cpu', 'gpu'), '学習の計算に使う装置 (auto はエンジンと並列数で速いほう / CPU / NVIDIA GPU。GPU が使えない環境では自動で CPU)')},
    'duck': {**COMMON, 'sim.backend': ('robotd', ('robotd', 'mujoco'), 'MuJoCo 接続方式 (robotd / 直接接続)'),
             'train.engine': ('mujoco', ('mujoco', 'surrogate', 'isaac'),
                              '学習エンジン (MuJoCo の物理 / robotd SIM に合わせた近似モデル / Isaac Lab の PhysX)'),
             'train.parallel': (384, (1, 8192), '学習で同時に歩かせるダックの数'),
             'train.device': ('auto', ('auto', 'cpu', 'gpu'), '学習の計算に使う装置 (auto はエンジンと並列数で速いほう / CPU / NVIDIA GPU。GPU が使えない環境では自動で CPU)')},
}


def path(robot):
    return WORK/'settings'/f'{robot}.json'


def parse(robot, key, value):
    if key not in OPTIONS[robot]:
        raise ValueError(f'{key} という設定はありません。{robot} config で一覧を確認してください')
    default, choices, _ = OPTIONS[robot][key]
    raw = str(value).lower()
    if type(default) is int:
        if raw.isascii() and raw.isdecimal() and choices[0] <= int(raw) <= choices[1]:
            return int(raw)
    elif raw in choices:
        return raw == 'true' if isinstance(default, bool) else raw
    raise ValueError(f'{key} に書ける値は ' + (f'{choices[0]}〜{choices[1]} の整数' if type(default) is int else '、'.join(choices)) + ' です')


def read(robot):
    file = path(robot)
    if not file.exists():
        return {}
    data = json.loads(file.read_text())
    if not isinstance(data, dict):
        raise ValueError(f'{file} の形式が正しくありません。{robot} config reset で初期化してください')
    return {k: parse(robot, k, v) for k, v in data.items()}


def backend_option(parser):
    parser.add_argument('--backend', choices=('zenoh', 'native'),
                        help='機体用 LWRCL。native は機体内中継付き、zenoh は直接通信')


def native_command(robot, folder, args, parser):
    """Resolve exactly once for build and deploy. Never launch a desktop relay."""
    sim = getattr(args, 'sim', False)
    backend = getattr(args, 'backend', None)
    if backend is None:
        backend = 'zenoh' if sim else read(robot).get('lwrcl.backend', 'zenoh')
    if backend == 'zenoh':
        if not sim and robot == 's1' and (folder/'io.yaml').is_file():
            import yaml
            data = yaml.safe_load((folder/'io.yaml').read_text())
            if isinstance(data, dict) and isinstance(data.get('inputs'), dict) and any(key in data['inputs'] for key in ('camera_yuy2', 'camera_gray', 'camera_patches', 'camera_small')):
                parser.error('camera_yuy2 / camera_gray / camera_patches / camera_small には --backend native が必要です')
            if isinstance(data, dict) and 'relay_auth' in data:
                parser.error('relay_auth を使う機体用アプリは --backend native が必要です')
        return None
    if backend != 'native':
        parser.error('Unknown LWRCL backend')
    if sim and args.action == 'deploy':
        parser.error('Native の中継は機体内専用です。SIM は native-test または --backend zenoh を指定してください')
    if not sim:
        import sys
        sys.path.insert(0, str(SDK/'policy'))
        import app_io
        routes = {}
        app_io.parse_all(folder/'io.yaml', 'microduck' if robot == 'duck' else 's1', relay_out=routes)
        if not routes:
            parser.error('Native の機体用ビルドには io.yaml の relay に中継する信号名を指定してください')
    return [SDK/'tools/native-build', robot, folder, '--sim' if sim else '--with-relay']


def main(robot, argv):
    parser = argparse.ArgumentParser(prog=f'{robot} config', description='SIM と学習の設定を表示、変更します')
    if argv and argv[0] in OPTIONS[robot]:
        # A common slip: duck config train.device gpu (without set).
        parser.error(f'{robot} config set {" ".join(argv) if len(argv) > 1 else argv[0] + " 値"} の形で指定してください'
                     f'（表示は {robot} config get {argv[0]}）')
    sub = parser.add_subparsers(dest='op', metavar='{list,path,get,set,reset}')
    words = {'list': '一覧（省略時）', 'path': '保存先のファイル', 'get': '1 項目の値', 'set': '値を保存', 'reset': '保存した値を消す（KEY を省略すると全部）'}
    for op in ('list', 'path', 'get', 'set', 'reset'):
        p = sub.add_parser(op, help=words[op])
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
                    parser.error(f'{args.key} という設定はありません')
                data.pop(args.key, None)
            with tempfile.NamedTemporaryFile('w', dir=file.parent, delete=False) as tmp:
                json.dump(data, tmp, indent=2, sort_keys=True)
                tmp.write('\n')
            os.replace(tmp.name, file)
    data = read(robot)
    if args.op == 'get':
        if args.key not in OPTIONS[robot]:
            parser.error(f'{args.key} という設定はありません')
        return print(json.dumps(data.get(args.key, OPTIONS[robot][args.key][0])).strip('"'))
    print(file)
    for key, (default, choices, description) in OPTIONS[robot].items():
        value = str(data.get(key, default)).lower()
        marker = '*' if key in data else ' '
        print(f'{marker} {key:26} {value:10} {description} {choices}')
    print(f'* 保存済み   {robot} config set sim.engine isaac   |   {robot} config reset [KEY]')


def simulate(robot, engine, command, interrupt=None):
    print(f'{robot} SIM engine={engine}', flush=True)
    env = os.environ.copy()
    env.pop('ROBOT_ISAAC_SOCKET', None)
    if robot == 's1' and engine == 'isaac':
        print('S1 hybrid SIM: PhysX CPU translation + MuJoCo wheels, yaw, contacts and camera', flush=True)
    import cli_guard  # Ctrl-C: one line, exit 130, the session's MCAP path still printed (its stdout)
    if engine == 'mujoco':
        status = cli_guard.child(command, env=env, interrupt=interrupt)
        if status:
            raise SystemExit(status)
        return
    if env.get('ACCEPT_EULA') != 'Y':
        raise SystemExit('Isaac Sim は NVIDIA の使用条件への同意が必要です。読んで同意する場合だけ、コマンドの前に ACCEPT_EULA=Y を付けて実行してください')
    if robot == 'duck' and not (DEV/'artifacts/isaac/microduck/microduck.usd').is_file():
        raise SystemExit(f'先に USD を作ってください: ACCEPT_EULA=Y {DEV}/scripts/isaac import-microduck')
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
                    raise SystemExit('Isaac SIM が起動しませんでした。Isaac のイメージ、GPU と上のログを確認してください')
                time.sleep(.2)
            status = cli_guard.child(command, env=env, interrupt=interrupt)
            if status:
                raise SystemExit(status)
            if not (folder/'connected').exists():
                raise SystemExit('SIM が Isaac に接続しませんでした')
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
