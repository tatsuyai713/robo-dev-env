"""Per-robot defaults shared between WSL and the desktop."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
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
            if isinstance(data, dict) and isinstance(data.get('inputs'), dict) and any(key in data['inputs'] for key in ('camera_gray', 'camera_patches', 'camera_small')):
                parser.error('camera_gray / camera_patches / camera_small には --backend native が必要です')
            if isinstance(data, dict) and 'relay_auth' in data:
                parser.error('relay_auth を使う機体用アプリは --backend native が必要です')
        return None
    if backend != 'native':
        parser.error('Unknown LWRCL backend')
    if sim and args.action == 'deploy':
        parser.error('Native の中継は機体内専用です。SIM は native-test または --backend zenoh を指定してください')
    if not sim:
        sys.path.insert(0, str(SDK/'policy'))
        import app_io
        routes = {}
        app_io.parse_all(folder/'io.yaml', 'microduck' if robot == 'duck' else 's1', relay_out=routes)
        selected = app_io.parse_all(folder/'io.yaml', 's1')[0] if robot == 's1' else None
        grouped = bool(selected and selected.runtime)
        # Errors of the io.yaml, not of the command line: no usage dump before them.
        if selected and 'camera_yuy2' in selected and not grouped and 'camera_yuy2' not in selected.ingress:
            sys.exit(f'{folder}/io.yaml: Native で camera_yuy2 を使うには、runtime: {{ipc_group: 名前}} を書く（中継なしで届く）か、'
                     'relay.zenoh_to_native に camera_yuy2 を書いてください')
        if not routes and not grouped and robot == 'duck':
            parser.error('Native の機体用ビルドには io.yaml の relay に中継する信号名を指定してください')
        if not routes and not grouped:
            sys.exit(f'{folder}/io.yaml: --backend native で機体用にビルドするには、io.yaml に relay（機体内の中継）か '
                     'runtime: ipc_group（Native アプリの組）のどちらかが必要です。書き方の例:\n'
                     '  relay:\n'
                     '    zenoh_to_native: [joints]      # 機体 → アプリ（pose、imu、joints、camera_yuy2 などの標準トピックだけ）\n'
                     '    native_to_zenoh: [led_color]   # アプリ → 機体\n'
                     'または\n'
                     '  runtime:\n'
                     '    ipc_group: グループ名\n'
                     f'中継できない入力（raw など）を使うアプリは --backend zenoh を使います（docs/MD/User/signals.md の 5 章）')
        if selected:
            unreachable(folder, selected, grouped, routes)
        if not routes:
            # An app of an IPC group that talks only to that group has no relay to bundle.
            return [SDK/'tools/native-build', robot, folder]
    return [SDK/'tools/native-build', robot, folder, '--sim' if sim else '--with-relay']


# S1 inputs the relay can carry into Native (policy/signal_io.py relay_routes, zenoh_to_native).
RELAYABLE = ('pose', 'imu', 'joints', 'camera_yuy2', 'camera_gray', 'camera_patches', 'camera_small', 'ball')
# Inputs that reach a Native app of an IPC group without the relay: the camera and the other nodes' outputs.
GROUP_INPUTS = ('camera_yuy2', 'ball')


def unreachable(folder, selected, grouped, routes):
    """S1 Native robot build: refuse inputs that can never arrive, warn about outputs that never leave."""
    missing, impossible, silent, sibling = [], [], [], []
    for name, (group, _, _) in selected.items():
        if group == 'inputs':
            if name in selected.ingress or (grouped and name in GROUP_INPUTS):
                continue
            if grouped and name not in RELAYABLE:
                sibling.append(name)  # may come from another Native app of the same ipc_group
                continue
            (missing if name in RELAYABLE else impossible).append(name)
    if not grouped:
        relayed = {topic for topic, (direction, _) in routes.items() if direction == 'native_to_zenoh'}
        silent = [name for name, (group, topic, _) in selected.items() if group == 'outputs' and topic not in relayed]
    lines = []
    if impossible:
        lines.append(f'入力 {"、".join(impossible)} は機体内の中継（relay）で運べない信号なので、--backend native では届きません。'
                     f'--backend zenoh を使うか、io.yaml の inputs から外してください。')
    if missing:
        lines.append(f'入力 {"、".join(missing)} は中継しないと届きません。io.yaml の relay に'
                     f'  zenoh_to_native: [{", ".join(missing)}]  を書いてください'
                     + ('（runtime: ipc_group のアプリでも、カメラとノード間の信号以外は中継が必要です）。' if grouped else '。'))
    if lines:
        sys.exit(f'{folder}/io.yaml: ' + '\n'.join(lines))
    if sibling:
        print(f'注意: 入力 {"、".join(sibling)} は機体内の中継（relay）で運べません。届くのは、同じ ipc_group の Native アプリが送る場合だけです。',
              file=sys.stderr)
    if silent:
        print(f'注意: 出力 {"、".join(silent)} は relay.native_to_zenoh にないので、機体のほかのプログラムや PC には届きません。',
              file=sys.stderr)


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
        # シェル変数が空でも、キー省略による全件初期化と混同しない。
        if args.op == 'reset' and args.key is not None and args.key not in OPTIONS[robot]:
            parser.error(f'{args.key!r} という設定はありません')
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = read(robot) if args.key is not None else {}
            if args.op == 'set':
                data[args.key] = parse(robot, args.key, args.value)
            elif args.key is not None:
                data.pop(args.key, None)
            tmp = tempfile.NamedTemporaryFile('w', dir=file.parent, delete=False)
            try:
                with tmp:
                    json.dump(data, tmp, indent=2, sort_keys=True)
                    tmp.write('\n')
                os.replace(tmp.name, file)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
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
    print(f'行頭の * は保存した値（* のない行は既定値）。変更の例: {robot} config set KEY VALUE'
          f'（例 {robot} config set sim.live true）  元に戻す: {robot} config reset [KEY]')


def other_sim_warning(robot):
    """observe.other_sim_warning for s1|duck. Never fails: a warning must not stop a SIM."""
    try:
        import sys
        sys.path.insert(1, str(SDK))
        from observation import observe
        return observe.other_sim_warning('microduck' if robot == 'duck' else robot)
    except Exception:
        return None


def simulate(robot, engine, command, interrupt=None, output=None):
    print(f'{robot} SIM: 物理エンジン {"MuJoCo" if engine == "mujoco" else "Isaac Sim" if engine == "isaac" else engine}', flush=True)
    warning = other_sim_warning(robot)
    if warning:
        import sys
        print(warning, file=sys.stderr, flush=True)
    env = os.environ.copy()
    env.pop('ROBOT_ISAAC_SOCKET', None)
    if robot == 's1' and engine == 'isaac':
        print('S1 Isaac Sim: PhysX chassis, roller traction, yaw, contacts and onboard camera', flush=True)
    import cli_guard  # Ctrl-C: one line, exit 130, the session's MCAP path still printed (its stdout)
    if engine == 'mujoco':
        status = cli_guard.child(command, env=env, interrupt=interrupt, output=output)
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
            status = cli_guard.child(command, env=env, interrupt=interrupt, output=output)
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
