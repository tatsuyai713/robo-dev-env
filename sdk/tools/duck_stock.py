"""duck stock: the upstream ("純正") Microduck workflow from the duck command.

Train with the upstream mjlab trainer on the GPU, export ONNX with the upstream exporter, run the
ONNX in this environment's simulated stock robotd (the same session as duck sim), and install it
on a robot with the upstream robotctl. Nothing under dev-env/vendor/ is modified: the trainer runs
with its working directory in workspace/microduck/results/stock/NAME, where its logs land.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time

SDK = Path(__file__).resolve().parents[1]
INSIDE = SDK == Path('/sdk')
DEV = Path('/robo-dev-env/dev-env') if INSIDE else SDK.parent / 'dev-env'
WORK = Path('/robo-dev-env/workspace') if INSIDE else SDK.parent / 'workspace'
RESULTS = WORK / 'microduck/results/stock'
RL = DEV / 'vendor/microduck_rl'
DAEMON = DEV / 'vendor/microduck'
SHIPPED = DEV / 'vendor/microduck-policies'
IMAGE = 'robot-dev-microduck:cuda12.9'
ROBOTD_IMAGE = 'robot-dev-robotd:local'
FAKE_IMAGE = 'robot-dev-duck-fake-robot:trixie'
FAKE = 'robot-dev-duck-fake-robot'
FAKE_BODY = 'robot-dev-duck-fake-body'
FAKE_DIR = DEV / 'artifacts/duck-fake-robot'
FAKE_ALIAS = 'duck-fake-robot'
SESSION = 'robot-dev-robotd-session'
VIEW = 'robot-dev-duck-stock-view'
VIEW_PORT = 8090
SLOTS = ('walk', 'stand', 'sitstand', 'ground_pick', 'kick_left', 'kick_right', 'roulade')
# robotd's two network families: duck-control/src/obs.rs (Family) and policy.rs (open).
FAMILIES = {(61, 14): 'legacy', (65, 15): 'mouth-v1'}
MOUTH_OWNERS = ('robot', 'policy')
REMOTE_DIR = 'policies'
NAME = re.compile('[a-z][a-z0-9_-]{0,48}')


def name(value):
    if not NAME.fullmatch(value):
        raise argparse.ArgumentTypeError('英小文字で始まる 1〜49 文字の英小文字・数字・_・- で指定してください')
    return value


def container(path):
    """The same file as the containers of this Compose project see it."""
    path = Path(path).resolve() if not Path(path).is_absolute() else Path(path)
    for local, inside in ((WORK, '/robo-dev-env/workspace'), (DEV, '/robo-dev-env/dev-env')):
        if path.is_relative_to(local):
            return f'{inside}/{path.relative_to(local)}'.rstrip('/')
    raise ValueError(f'{path} は dev-env/ か workspace/ の下に置いてください (コンテナから見えません)')


def local(path):
    """Inverse of container() for paths printed by a container."""
    for inside, here in (('/robo-dev-env/workspace', WORK), ('/robo-dev-env/dev-env', DEV)):
        if path == inside or path.startswith(inside + '/'):
            return here / path[len(inside):].lstrip('/')
    return Path(path)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, suffix='.tmp') as tmp:
        json.dump(data, tmp, indent=2, ensure_ascii=False)
        tmp.write('\n')
    os.replace(tmp.name, path)


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def git_commit(path):
    try:
        return subprocess.run(['git', '-C', str(path), 'rev-parse', 'HEAD'], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def docker_image(image):
    return subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', image],
                          capture_output=True, text=True).stdout.strip() or None


# ---------------------------------------------------------------- ONNX checks (no dependencies)

def _fields(data):
    """Decode one protobuf message into (field number, wire type, value) triples."""
    i, end = 0, len(data)
    def varint():
        nonlocal i
        shift = result = 0
        while True:
            if i >= end:
                raise ValueError('truncated varint')
            byte = data[i]
            i += 1
            result |= (byte & 0x7f) << shift
            if byte < 0x80:
                return result
            shift += 7
    while i < end:
        key = varint()
        number, wire = key >> 3, key & 7
        if wire == 0:
            yield number, wire, varint()
        elif wire == 1:
            yield number, wire, data[i:i + 8]
            i += 8
        elif wire == 2:
            size = varint()
            if i + size > end:
                raise ValueError('truncated field')
            yield number, wire, data[i:i + size]
            i += size
        elif wire == 5:
            yield number, wire, data[i:i + 4]
            i += 4
        else:
            raise ValueError(f'unsupported wire type {wire}')


def _value_info(raw):
    name, elem, dims = '', None, []
    for number, _, value in _fields(raw):
        if number == 1:
            name = value.decode()
        elif number == 2:                                   # TypeProto
            for n, _, tensor in _fields(value):
                if n != 1:                                  # tensor_type
                    continue
                for m, _, part in _fields(tensor):
                    if m == 1:
                        elem = part
                    elif m == 2:                            # TensorShapeProto
                        for d, _, dim in _fields(part):
                            if d != 1:
                                continue
                            entry = None
                            for k, _, v in _fields(dim):
                                entry = (struct.unpack('<q', struct.pack('<Q', v))[0] if k == 1
                                         else v.decode() if k == 2 else entry)
                            dims.append(-1 if entry is None or isinstance(entry, str) else entry)
    return dict(name=name, float32=elem == 1, shape=dims)


def read_onnx(path):
    """Inputs, outputs and metadata of an ONNX file, read from its protobuf directly."""
    data = Path(path).read_bytes()
    meta, graph = {}, None
    for number, wire, value in _fields(data):
        if number == 7 and wire == 2:
            graph = value
        elif number == 14 and wire == 2:
            entry = dict((n, v.decode()) for n, _, v in _fields(value))
            meta[entry.get(1, '')] = entry.get(2, '')
    if graph is None:
        raise ValueError(f'{path}: ONNX グラフがありません')
    inputs, outputs, initializers = [], [], set()
    for number, wire, value in _fields(graph):
        if number == 5 and wire == 2:
            initializers.update(v.decode() for n, _, v in _fields(value) if n == 8)
        elif number == 11:
            inputs.append(_value_info(value))
        elif number == 12:
            outputs.append(_value_info(value))
    inputs = [t for t in inputs if t['name'] not in initializers]
    return dict(inputs=inputs, outputs=outputs, metadata=meta)


def validate_onnx(path):
    """The checks robotd makes at load (duck-control/src/policy.rs open()), or ValueError."""
    model = read_onnx(path)
    inputs, outputs, meta = model['inputs'], model['outputs'], model['metadata']

    def width(tensor, choices, what):
        shape = tensor['shape']
        if not tensor['float32']:
            raise ValueError(f'{what} {tensor["name"]} が float32 ではありません')
        if len(shape) != 2 or shape[0] not in (1, -1) or shape[1] not in choices:
            raise ValueError(f'{what} {tensor["name"]} の形 {shape} は [1 または可変, '
                             f'{" または ".join(map(str, choices))}] ではありません')
        return shape[1]
    obs = next((t for t in inputs if t['name'] == 'obs'), None)
    if obs is None:
        raise ValueError(f'入力 obs がありません: {[t["name"] for t in inputs]}')
    obs_len = width(obs, (61, 65), '入力')
    if (len(inputs), len(outputs)) == (1, 1):
        recurrent, action = False, outputs[0]
    elif (len(inputs), len(outputs)) == (3, 3):
        recurrent = True
        action = next((t for t in outputs if t['name'] == 'actions'), None)
        if action is None or {t['name'] for t in inputs} != {'obs', 'h_in', 'c_in'} \
                or {t['name'] for t in outputs} != {'actions', 'h_out', 'c_out'}:
            raise ValueError('再帰型は obs/h_in/c_in -> actions/h_out/c_out である必要があります')
        state_shape = None
        for t in inputs + outputs:
            if t['name'] in ('obs', 'actions'):
                continue
            dims = t['shape']
            if (not t['float32'] or len(dims) != 3 or dims[0] <= 0 or dims[1] not in (1, -1)
                    or dims[2] <= 0 or dims[0]*dims[2] > 1048576):
                raise ValueError('再帰状態は float32 [層数, 1 または可変, 幅] が必要です')
            if state_shape and state_shape != (dims[0], dims[2]):
                raise ValueError('再帰状態の入出力の形が一致しません')
            state_shape = dims[0], dims[2]
    else:
        raise ValueError(f'入出力の数 {len(inputs)}/{len(outputs)} は 1/1 (順伝播) か 3/3 (再帰) ではありません')
    action_len = width(action, (14, 15), '出力')
    family = FAMILIES.get((obs_len, action_len))
    if family is None:
        raise ValueError(f'obs[1,{obs_len}] -> actions[1,{action_len}] は robotd の '
                         '61→14 (legacy) にも 65→15 (mouth-v1) にも当たりません')
    layout = meta.get('layout', '')
    if layout and layout != family:
        raise ValueError(f'メタデータ layout={layout!r} が形から決まる {family!r} と一致しません')
    mouth = meta.get('mouth', '') or 'robot'
    if mouth not in MOUTH_OWNERS:
        raise ValueError(f'メタデータ mouth={mouth!r} は robot / policy / なし のどれでもありません')
    if mouth == 'policy' and family != 'mouth-v1':
        raise ValueError('mouth=policy は口の出力を持つ 65→15 のモデルだけに指定できます')
    return dict(family=family, obs=obs_len, actions=action_len, recurrent=recurrent,
                layout=layout or None, mouth=mouth, task_id=meta.get('task_id'),
                checkpoint=meta.get('checkpoint'), sha256=sha256(path),
                metadata={k: v for k, v in meta.items() if len(v) < 200})


# ---------------------------------------------------------------- upstream tasks

def tasks():
    """Task ids registered by the vendored microduck_rl (static parse, no container needed)."""
    source = RL / 'src/mjlab_microduck/tasks/__init__.py'
    if not source.is_file():
        raise RuntimeError('microduck_rl がありません。./dev-env/scripts/prepare-assets microduck を実行してください')
    seen = []
    for task in re.findall(r'"(Mjlab-[A-Za-z0-9-]+)"', source.read_text()):
        if task not in seen:
            seen.append(task)
    return seen


def slot_for(task):
    """Which robotd slot an upstream task's policy is meant for (None: not a robotd slot)."""
    t = task.lower()
    for key, slot in (('velstand', 'walk'), ('velocity-flat-microduck', 'walk'),
                      ('velocity-flat-backlash-microduck', 'walk'), ('velocity-rough', 'walk'),
                      ('sitstand', 'sitstand'), ('groundpick', 'ground_pick'),
                      ('ballkickleft', 'kick_left'), ('roulade', 'roulade')):
        if key in t and not any(word in t for word in ('roller', 'swizzle', 'standup')):
            return slot
    return None


# ---------------------------------------------------------------- containers

def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def train_container(workdir, *command, name=None, publish=None, env=()):
    cmd = [str(DEV / 'scripts/workspace'), '--profile', 'microduck-training', 'run', '--rm', '--no-deps',
           '--pull', 'never', '-T', '-w', container(workdir),
           '-e', 'WANDB_MODE=offline', '-e', 'PYTHONDONTWRITEBYTECODE=1', '-e', 'PYTHONUNBUFFERED=1',
           '-e', 'WARP_CACHE_PATH=/robo-dev-env/dev-env/artifacts/microduck-training-cache/warp']
    for item in env:
        cmd += ['-e', item]
    if name:
        cmd += ['--name', name]
    if publish:
        cmd += ['--publish', publish]
    return cmd + ['microduck-train', 'uv', 'run', '--project', container(RL), '--locked', *command]


def need_training_image():
    if not docker_image(IMAGE):
        raise RuntimeError(f'学習イメージ {IMAGE} がありません。先に duck stock setup を実行してください')
    if not (DEV / 'artifacts/microduck-training-env/bin/python').exists():
        raise RuntimeError('学習用の Python 環境がありません。先に duck stock setup を実行してください')


def gpu_memory(container_name):
    """MiB used on the GPU by the processes of one container (None when unknown)."""
    try:
        top = subprocess.run(['docker', 'top', container_name, '-eo', 'pid'], capture_output=True,
                             text=True, timeout=10)
        pids = {line.strip() for line in top.stdout.splitlines()[1:] if line.strip()}
        apps = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,used_memory',
                               '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if top.returncode or apps.returncode:
        return None
    total = 0
    for line in apps.stdout.splitlines():
        pid, _, used = line.partition(',')
        if pid.strip() in pids:
            total += int(used.strip() or 0)
    return total


def gpu_sampler(container_name, baseline):
    """GPU memory of one training run: the container's processes, or when nvidia-smi lists no process of it
    (it often cannot see into the container), the whole GPU's use above the baseline before the start.
    sampler.whole tells which one was measured."""
    def sampler():
        own = gpu_memory(container_name)
        if own:
            return own
        now = gpu_free()
        if now is None or baseline is None:
            return None
        sampler.whole = True
        return max(0, now['used_mib'] - baseline) or None
    sampler.whole = False
    return sampler


def gpu_free():
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.used,memory.total',
                              '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode or not out.stdout.strip():
        return None
    gpu, used, total = [p.strip() for p in out.stdout.splitlines()[0].split(',')]
    return dict(name=gpu, used_mib=int(used), total_mib=int(total), free_mib=int(total) - int(used))


class Progress:
    """Parse rsl_rl's per-iteration block while the trainer's output is shown unchanged."""
    PATTERNS = {
        'iteration': re.compile(r'Learning iteration (\d+)/(\d+)'),
        'steps_per_s': re.compile(r'(?:Steps per second|Computation):\s*([\d.]+)'),
        'mean_reward': re.compile(r'Mean reward:\s*(-?[\d.]+(?:e[-+]?\d+)?)'),
        'episode_length': re.compile(r'Mean episode length:\s*([\d.]+)'),
        'iteration_s': re.compile(r'Iteration time:\s*([\d.]+)s'),
        'total_steps': re.compile(r'Total steps:\s*(\d+)'),
    }

    def __init__(self, csv):
        self.rows, self.row, self.device, self.gpu, self.log_dir = [], {}, None, None, None
        self.csv = csv

    def feed(self, line):
        if m := re.search(r'\[INFO\] Training with: device=(\S+?),', line):
            self.device = m[1]
        if m := re.search(r'"cuda:0"\s*:\s*"([^"]+)"', line):
            self.gpu = m[1]
        if m := re.search(r'Logging experiment in directory: (\S+)', line):
            self.log_dir = m[1]
        for key, pattern in self.PATTERNS.items():
            if m := pattern.search(line):
                if key == 'iteration':
                    self.flush()
                    self.row = dict(iteration=int(m[1]), of=int(m[2]))
                elif self.row:
                    self.row[key] = float(m[1])
                    if key == 'iteration_s':
                        self.flush()

    def flush(self):
        if self.row and 'iteration_s' in self.row:
            self.rows.append(self.row)
            new = not self.csv.exists()
            with self.csv.open('a') as out:
                keys = ('iteration', 'mean_reward', 'episode_length', 'steps_per_s', 'iteration_s', 'total_steps')
                if new:
                    out.write(','.join(keys) + '\n')
                out.write(','.join(str(self.row.get(k, '')) for k in keys) + '\n')
        self.row = {}

    def summary(self):
        rows = self.rows
        if not rows:
            return {}
        rewards = [r['mean_reward'] for r in rows if 'mean_reward' in r]
        sps = [r['steps_per_s'] for r in rows[1:] or rows if 'steps_per_s' in r]
        its = [r['iteration_s'] for r in rows[1:] or rows]
        return dict(iterations_logged=len(rows), last_iteration=rows[-1]['iteration'],
                    steps_per_s_median=statistics.median(sps) if sps else None,
                    iteration_s_median=round(statistics.median(its), 3),
                    reward_first=rewards[0] if rewards else None,
                    reward_last=rewards[-1] if rewards else None,
                    reward_max=max(rewards) if rewards else None)


def stream(cmd, log, on_line=None, sampler=None):
    """Run cmd, echo its output and keep it in log. Ctrl+C reaches the container (trainer saves)."""
    peak = [0]
    stop = threading.Event()
    def sample():
        while not stop.wait(3):
            value = sampler()
            if value:
                peak[0] = max(peak[0], value)
    thread = threading.Thread(target=sample, daemon=True) if sampler else None
    with log.open('a') as out, subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                stdin=subprocess.DEVNULL, text=True, errors='replace',
                                                bufsize=1) as proc:
        if thread:
            thread.start()
        try:
            for line in proc.stdout:
                print(line, end='', flush=True)
                out.write(line)
                if on_line:
                    on_line(line)
        except KeyboardInterrupt:
            print('\n中断しています。コンテナの終了を待ちます…', flush=True)
            proc.send_signal(signal.SIGINT)
            for line in proc.stdout:
                print(line, end='', flush=True)
                out.write(line)
        finally:
            stop.set()
        code = proc.wait()
    return code, peak[0] or None


# ---------------------------------------------------------------- results

def folder(key):
    return RESULTS / key


def manifest(key):
    path = folder(key) / 'manifest.json'
    if not path.is_file():
        raise RuntimeError(f'{key} の学習結果がありません。duck stock train {key} --task TASK で作ります')
    return json.loads(path.read_text())


def checkpoints(key):
    found = []
    for path in (folder(key) / 'logs/rsl_rl').glob('*/*/model_*.pt'):
        m = re.fullmatch(r'model_(\d+)\.pt', path.name)
        if m:
            found.append((int(m[1]), path.stat().st_mtime, path))
    return sorted(found)


def checkpoint(key, number=None):
    found = checkpoints(key)
    if not found:
        raise RuntimeError(f'{key} にチェックポイント (model_N.pt) がありません')
    if number is None:
        return found[-1][2]
    matches = [p for n, _, p in found if n == number]
    if not matches:
        raise RuntimeError(f'model_{number}.pt がありません。候補: ' + ' '.join(str(n) for n, _, _ in found))
    return max(matches, key=lambda p: p.stat().st_mtime)


def policy_file(key):
    """The ONNX for a results name, or a shipped policy of the same name (e.g. velstand)."""
    own = folder(key) / f'{key}.onnx'
    if own.is_file():
        return own, 'trained'
    shipped = SHIPPED / f'{key}.onnx'
    if not folder(key).exists() and shipped.is_file():
        return shipped, 'shipped'
    raise RuntimeError(f'{own} がありません。duck stock export {key} で作ります'
                       + (f' (同梱モデルは {", ".join(sorted(p.stem for p in SHIPPED.glob("*.onnx")))})'
                          if SHIPPED.is_dir() else ''))


def list_results(names=False, shipped=False):
    if names:
        found = [p.parent.name for p in sorted(RESULTS.glob('*/manifest.json'))]
        if shipped:
            found += [p.stem for p in sorted(SHIPPED.glob('*.onnx')) if p.stem not in found]
        print(*found, sep='\n')
        return
    for path in sorted(RESULTS.glob('*/manifest.json')):
        data = json.loads(path.read_text())
        onnx = path.parent / f'{path.parent.name}.onnx'
        print(f'{path.parent.name:24} {data.get("task", "?"):40} '
              f'iter={data.get("progress", {}).get("last_iteration", "-")} '
              f'{"onnx" if onnx.is_file() else "-"}')


# ---------------------------------------------------------------- commands

def cmd_tasks(args):
    for task in tasks():
        slot = slot_for(task)
        print(f'{task:52} {slot or "-"}')
    print(f'\n右列は robotd のスロット (- は robotd が持たない動作)。出典: {RL}/src/mjlab_microduck/tasks/__init__.py '
          f'({(git_commit(RL) or "?")[:8]})', file=sys.stderr)


def cmd_setup(args):
    call = lambda what, *c: (print(what, flush=True), subprocess.run(c, check=True))
    if not RL.is_dir():
        call('純正の学習コード（microduck_rl）を取得します', str(DEV / 'scripts/prepare-assets'), 'microduck')
    if args.rebuild or not docker_image(IMAGE):
        call(f'学習イメージ {IMAGE} を作ります', str(DEV / 'scripts/workspace'), '--profile', 'microduck-training', 'build', 'microduck-train')
    call('学習用の Python 環境を uv sync で用意します', str(DEV / 'scripts/workspace'), '--profile', 'microduck-training', 'run', '--rm', '--no-deps',
         '--pull', 'never', '-T', 'microduck-train', 'uv', 'sync', '--locked')
    print('学習環境の準備ができました。io.yaml の学習用プロジェクトは duck train NAME で、'
          '純正の学習は duck stock train NAME --task Mjlab-Velocity-Flat-MicroDuck で学習します')


def cmd_train(args):
    need_training_image()
    if args.task not in tasks():
        raise RuntimeError(f'不明なタスク {args.task}。duck stock tasks で一覧を見られます')
    out = folder(args.name)
    previous = None
    if (out / 'manifest.json').is_file():
        previous = json.loads((out / 'manifest.json').read_text())
        if not args.resume:
            raise RuntimeError(f'{out} は既にあります。続きから学習するには --resume、新しく始めるには別の名前を使います')
        if previous['task'] != args.task:
            raise RuntimeError(f'{args.name} は {previous["task"]} の学習です。--task を合わせてください')
    elif args.resume:
        raise RuntimeError(f'{args.name} にはまだ学習結果がありません。--resume を外してください')
    out.mkdir(parents=True, exist_ok=True)
    extra = ['--env.scene.num-envs', str(args.envs), '--agent.max-iterations', str(args.iterations),
             '--agent.seed', str(args.seed), '--agent.run-name', args.name]
    extra += ['--agent.logger', 'wandb' if args.wandb else 'tensorboard']
    if args.save_every:
        extra += ['--agent.save-interval', str(args.save_every)]
    elif args.iterations < 250:
        extra += ['--agent.save-interval', str(max(1, args.iterations // 5))]
    if args.device == 'cpu':
        extra += ['--gpu-ids', 'None']
    resumed = None
    if args.resume:
        resumed = checkpoint(args.name)
        extra += ['--agent.resume', 'True', '--agent.load-run', re.escape(resumed.parent.name),
                  '--agent.load-checkpoint', re.escape(resumed.name)]
    free = gpu_free()
    if args.device == 'gpu' and free:
        print(f'GPU: {free["name"]}  使用中 {free["used_mib"]} / {free["total_mib"]} MiB  '
              f'(空き {free["free_mib"]} MiB, 並列環境 {args.envs})', flush=True)
    name = f'robot-dev-duck-stock-{args.name}'
    if subprocess.run(['docker', 'ps', '-q', '--filter', f'name=^/{name}$'], capture_output=True,
                      text=True).stdout.strip():
        raise RuntimeError(f'{args.name} の学習は既に実行中です (コンテナ {name})')
    cmd = train_container(out, 'train', args.task, *extra, name=name,
                          env=() if args.device == 'gpu' else ('CUDA_VISIBLE_DEVICES=',))
    run = dict(started=now(), task=args.task, envs=args.envs, iterations=args.iterations,
               seed=args.seed, device=args.device, resume_from=str(resumed.relative_to(out)) if resumed else None,
               command=cmd[cmd.index('uv'):])
    data = previous or dict(name=args.name, task=args.task, upstream=dict(
        microduck_rl=git_commit(RL), microduck=git_commit(DAEMON)), runs=[])
    data.update(image=docker_image(IMAGE), slot=slot_for(args.task))
    progress = Progress(out / 'progress.csv')
    start = time.monotonic()
    sampler = gpu_sampler(name, (free or {}).get('used_mib')) if args.device == 'gpu' else None
    code, peak = stream(cmd, out / 'train.log', progress.feed, sampler)
    progress.flush()
    run.update(finished=now(), exit_code=code, wall_s=round(time.monotonic() - start, 1),
               device_reported=progress.device,
               gpu=(progress.gpu or (free or {}).get('name')) if args.device == 'gpu' else None,
               gpu_peak_mib=peak, log_dir=progress.log_dir, progress=progress.summary())
    data['runs'].append(run)
    data['progress'] = run['progress'] or data.get('progress', {})
    data['checkpoints'] = [str(p.relative_to(out)) for _, _, p in checkpoints(args.name)]
    save_json(out / 'manifest.json', data)
    summary = run['progress']
    print(f'\n結果: {out}\n  終了コード {code}  経過 {run["wall_s"]} s  装置 {progress.device or "?"} '
          f'({run["gpu"] or "-"})  GPU 使用量 最大 '
          + ('-（CPU で学習）' if not sampler else
             f'{peak} MiB（GPU 全体の使用量の増加分。nvidia-smi がこの学習のプロセスの値を出さないため）'
             if peak and sampler.whole else f'{peak} MiB' if peak else '不明（nvidia-smi から読めませんでした）'))
    if summary:
        print(f'  今回 {summary["iterations_logged"]} 反復（最終番号 {summary["last_iteration"]}）  steps/s 中央値 {summary["steps_per_s_median"]}  '
              f'1 反復 {summary["iteration_s_median"]} s  報酬 {summary["reward_first"]} → {summary["reward_last"]}')
    if code:
        raise SystemExit(code)
    print(f'次: duck stock export {args.name}')
    if args.view:
        cmd_play(argparse.Namespace(name=args.name, checkpoint=None, envs=4, viewer='viser'))


def cmd_export(args):
    need_training_image()
    data = manifest(args.name)
    out = folder(args.name)
    ckpt = checkpoint(args.name, args.checkpoint)
    onnx = out / f'{args.name}.onnx'
    tmp = out / f'.{args.name}.export.onnx'
    tmp.unlink(missing_ok=True)
    cmd = train_container(out, 'python', container(RL / 'scripts/export.py'), data['task'],
                          '--checkpoint-file', container(ckpt), '--onnx-file', container(tmp),
                          '--num-envs', '1', '--mouth', args.mouth,
                          *(['--device', 'cpu'] if args.device == 'cpu' else []),
                          env=() if args.device == 'gpu' else ('CUDA_VISIBLE_DEVICES=',))
    code, _ = stream(cmd, out / 'export.log')
    if code or not tmp.is_file():
        raise RuntimeError(f'エクスポートに失敗しました (終了コード {code})。{out / "export.log"} を見てください')
    try:
        report = validate_onnx(tmp)
    except ValueError as exc:
        raise RuntimeError(f'robotd が受け付けない ONNX です: {exc}') from None
    if report['task_id'] != data['task']:
        raise RuntimeError(f'メタデータ task_id={report["task_id"]} が学習タスク {data["task"]} と違います')
    os.replace(tmp, onnx)
    report.update(exported=now(), checkpoint_file=str(ckpt.relative_to(out)),
                  checkpoint_sha256=sha256(ckpt), onnx=onnx.name)
    save_json(out / 'export.json', report)
    print(f'\n{onnx}\n  {report["family"]}: obs[1,{report["obs"]}] -> actions[1,{report["actions"]}]  '
          f'layout={report["layout"]} mouth={report["mouth"]}  task={report["task_id"]}  '
          f'checkpoint={report["checkpoint"]}\n  SHA-256 {report["sha256"]}')
    print(f'次: duck stock sim {args.name}')


def cmd_check(args):
    path = Path(args.onnx)
    if not path.is_file():
        path, _ = policy_file(args.onnx)
    report = validate_onnx(path)
    print(json.dumps(report, indent=2, ensure_ascii=False))


def params_for(policy, slot, base):
    """dev-env/config/robotd.toml with one [policy] slot pointed at policy (a container path)."""
    lines = base.read_text().splitlines()
    out, section, done = [], None, False
    for line in lines:
        header = re.fullmatch(r'\s*\[([^\]]+)\]\s*(#.*)?', line)
        if header:
            if section == 'policy' and not done:
                out.append(f'{slot} = "{policy}"')
                done = True
            section = header[1].strip()
        elif section == 'policy' and re.match(rf'\s*{slot}\s*=', line):
            line, done = f'{slot} = "{policy}"', True
        out.append(line)
    if not done:
        if section != 'policy':
            out.append('[policy]')
        out.append(f'{slot} = "{policy}"')
    return '\n'.join(out) + '\n'


def parse_session(text, policy):
    text = re.sub(r'\x1b\[[0-9;]*m', '', text)
    loaded = [line for line in text.splitlines() if 'policy network loaded' in line]
    refused = [line for line in text.splitlines() if 'will not load' in line or 'falling back' in line]
    ours = [line for line in loaded if policy in line]
    bag = re.findall(r'Recording (/\S+)', text)
    mcap = re.findall(r'^MCAP (\S+)', text, re.M)
    family = re.search(r'layout="([^"]+)"', ours[0]) if ours else None
    return dict(accepted=bool(ours) and not any(policy in line for line in refused),
                loaded_lines=ours, refused_lines=refused, loaded_layout=family[1] if family else None,
                bag=bag[-1] if bag else None, mcap=mcap[-1] if mcap else None)


def cmd_sim(args):
    if not docker_image(ROBOTD_IMAGE):
        raise RuntimeError(f'{ROBOTD_IMAGE} がありません。./dev-env/scripts/run-dev setup で作ります')
    if subprocess.run(['docker', 'ps', '-q', '--filter', f'name=^/{SESSION}$'], capture_output=True,
                      text=True).stdout.strip():
        raise RuntimeError('別の robotd SIM (duck sim) が実行中です。終了してから実行してください')
    policy, kind = (Path(args.onnx).resolve(), 'file') if args.onnx else policy_file(args.name)
    report = validate_onnx(policy)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    trial = DEV / 'artifacts/duck-stock' / f'{args.name}-{stamp}'
    trial.mkdir(parents=True)
    params = trial / 'robotd.toml'
    params.write_text(params_for(container(policy), args.slot, DEV / 'config/robotd.toml'))
    if args.also_sitstand:
        # 1 つの方策を座位保持・起立・歩行に通して使う。純正の設定ファイルは更新しない。
        params.write_text(params_for(container(policy), 'sitstand', params))
    steps = round(args.seconds * 50)
    import robot_config
    live = robot_config.read('duck').get('sim.live', False) if args.live is None else args.live
    print('MCAP を自動記録します。' + ('Lichtblick で /sim/microduck を表示します。' if live else
          '実行中の表示は別端末で duck live --sim を実行してください。'), flush=True)
    env = dict(os.environ, ROBOTD_PARAMS=str(params.relative_to(DEV)), ROBOTD_NO_VIEW='0' if live else '1')
    print(f'{policy} ({kind}, {report["family"]}) を robotd SIM の {args.slot} スロットに入れて '
          f'{args.seconds} s 実行します。前進指令 vx={args.vx} m/s は開始約 7 s 後から', flush=True)
    log = trial / 'session.log'
    cmd = [str(DEV / 'scripts/run-dev'), 'robotd', '--monitor', '--vx', str(args.vx), '--steps', str(steps)]
    print('+ ROBOTD_PARAMS=' + env['ROBOTD_PARAMS'], shlex.join(cmd), flush=True)
    interrupted = False
    with log.open('w') as out, subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                stdin=subprocess.DEVNULL, text=True, errors='replace') as proc:
        try:
            for line in proc.stdout:
                print(line, end='', flush=True)
                out.write(line)
        except KeyboardInterrupt:
            interrupted = True
            proc.send_signal(signal.SIGINT)
            for line in proc.stdout:
                out.write(line)
        code = proc.wait()
    session = parse_session(log.read_text(), container(policy))
    if args.also_sitstand and len(session['loaded_lines']) < 2:
        session['accepted'] = False
    verdict = dict(name=args.name, policy=str(policy), kind=kind, policy_sha256=report['sha256'],
                   family=report['family'], also_sitstand=args.also_sitstand, slot=args.slot, vx=args.vx, seconds=args.seconds,
                   live_requested=live, interrupted=interrupted, session_exit=code, started=stamp, params=str(params), log=str(log),
                   robotd_image=docker_image(ROBOTD_IMAGE), **session)
    if session['bag']:
        bag = session['bag']
        analysis = subprocess.run([str(DEV / 'scripts/workspace'), 'run', '--rm', '--no-deps', '--pull', 'never',
                                   '-T', 'robotd', 'python3', '-m', 'tools.duck_stock_verdict', bag,
                                   '--slot', args.slot, '--vx', str(args.vx)], capture_output=True, text=True)
        try:
            verdict['motion'] = json.loads(analysis.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            verdict['motion_error'] = (analysis.stderr or analysis.stdout)[-2000:]
        verdict['bag'] = str(local(bag))
        if session['mcap']:
            verdict['mcap'] = str(local(session['mcap']))
    # MCAP を読み戻して確認する。終了ログにファイル名があってもデータが空なら失敗。
    topics = verdict.get('motion', {}).get('topics', {})
    required = ('robot_state', 'ground_truth', 'imu', 'joint_states', 'joint_targets', 'odom')
    verdict['missing_topics'] = [t for t in required if not topics.get('/sim/microduck/' + t)]
    verdict['recording_ok'] = bool(verdict.get('mcap') and Path(verdict['mcap']).is_file()
                                   and not verdict['missing_topics'])
    target = folder(args.name) / 'sims' if kind != 'file' and folder(args.name).exists() else trial
    save_json(target / f'sim-{stamp}.json', verdict)
    print_verdict(verdict)
    print(f'記録: {target / f"sim-{stamp}.json"}')
    if interrupted:
        raise SystemExit(130)
    if not code and session['accepted'] and not verdict.get('recording_ok'):
        raise RuntimeError('MCAP の確定か必須トピックの受信に失敗しました。session.log と判定 JSON を確認してください')
    if code or not session['accepted']:
        raise SystemExit(code or 1)


def print_verdict(v):
    m = v.get('motion', {})
    print('\n=== SIM2SIM 判定 ===')
    print(f'robotd の受け入れ  {"OK" if v["accepted"] else "NG"}  ({v.get("loaded_layout") or v.get("family") or "-"}, スロット {v["slot"]})')
    for line in v.get('refused_lines', [])[:3]:
        print('  拒否:', line.strip()[-300:])
    if m:
        print(f'{v["slot"]} で動いた通知  {m.get("slot_samples")} / {m.get("samples")} 件  '
              f'(policy 別 {m.get("policy_samples")})')
        print(f'転倒              {"なし" if m.get("stayed_up") else "あり"}  (fallen 通知 {m.get("fallen_samples")} 件, '
              f'胴体高さ {m.get("trunk_z_start_m")} → 最小 {m.get("trunk_z_min_m")} → 最後 {m.get("trunk_z_end_m")} m)')
        if 'commanded_distance_m' in m:
            print(f'前進              指令 {m["commanded_distance_m"]} m ({v["vx"]} m/s × '
                  f'{round(m["command_window_s"][1] - m["command_window_s"][0], 2)} s) に対し '
                  f'真値 {m.get("walked_dx_m")} m (直線距離 {m.get("walked_distance_m")} m)')
        else:
            print(f'前進              {v["slot"]} での前進指令区間がありません (真値 dx {m.get("truth_dx_m")} m)')
    elif v.get('motion_error'):
        print('MCAP の解析に失敗:', v['motion_error'][-500:])
    if v.get('missing_topics'):
        print('未収録             ' + ', '.join(v['missing_topics']))
    if m.get('topics'):
        print(f"MCAP 受信          {len(m['topics'])} トピック、{sum(m['topics'].values())} 件")
    if v.get('mcap'):
        print(f'MCAP              {v["mcap"]}')
        print('再生              ' + shlex.join([str(SDK / 'observe'), 'replay', v['mcap'], '--open']))


# ---------------------------------------------------------------- viewer

def cmd_play(args):
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    need_training_image()
    data = manifest(args.name)
    ckpt = checkpoint(args.name, args.checkpoint)
    subprocess.run(['docker', 'rm', '-f', VIEW], capture_output=True)
    cmd = train_container(folder(args.name), 'play', data['task'], '--checkpoint-file', container(ckpt),
                          '--num-envs', str(args.envs), '--viewer', 'viser', name=VIEW,
                          publish=f'127.0.0.1:{VIEW_PORT}:8080')
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
    url = f'http://{VIEW}:8080/'
    for _ in range(240):
        if proc.poll() is not None:
            raise SystemExit(proc.returncode or 1)
        probe = subprocess.run(['docker', 'exec', VIEW, 'bash', '-c', 'exec 3<>/dev/tcp/127.0.0.1/8080'],
                               capture_output=True)
        if probe.returncode == 0:
            break
        time.sleep(1)
    opened = open_in_desktop(url)
    print(f'\nViser ビューア: KDE の Chrome で {url} ' + ('を開きました' if opened else '(デスクトップが起動していません)')
          + f'\nホストのブラウザからは http://127.0.0.1:{VIEW_PORT}/  終了は Ctrl+C', flush=True)
    try:
        proc.wait()
    except KeyboardInterrupt:
        subprocess.run(['docker', 'stop', '-t', '5', VIEW], capture_output=True)
        proc.wait()


def open_in_desktop(url):
    launch = ['/usr/local/bin/robot-desktop-launch', 'chrome', '--new-window', url]
    if INSIDE and Path(launch[0]).exists():
        return subprocess.run(launch).returncode == 0
    ws = str(DEV / 'scripts/workspace')
    if not subprocess.run([ws, 'ps', '-q', 'desktop'], capture_output=True, text=True).stdout.strip():
        return False
    user = os.environ.get('USER') or 'root'
    return subprocess.run([ws, 'exec', '-T', '--user', user, 'desktop', *launch]).returncode == 0


# ---------------------------------------------------------------- robot over SSH

def ssh_base(target, parser):
    """The same SSH options as duck status / duck policies (sdk/duck remote())."""
    from duck_peers import selected_target
    target = target or selected_target(WORK)
    if not target or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*', target):
        parser.error('USER@HOST を指定するか、先に duck select USER@HOST を実行してください')
    port = os.environ.get('MICRODUCK_PORT', '22')
    if not re.fullmatch('[0-9]{1,5}', port) or not 1 <= int(port) <= 65535:
        parser.error('MICRODUCK_PORT は 1〜65535 で指定してください')
    home = Path.home() / 'host_home' if INSIDE else Path.home()
    def file(variable, filename):
        path = Path(os.environ.get(variable, home / '.ssh' / filename))
        host = os.environ.get('ROBOT_HOST_HOME')
        if INSIDE and host and path.is_relative_to(host) and not path.is_relative_to(home):
            path = home / path.relative_to(host)
        if not path.is_file():
            parser.error(f'{path} がありません。{variable} を確認してください')
        return str(path)
    key, known = file('MICRODUCK_KEY', 'id_ed25519'), file('MICRODUCK_KNOWN_HOSTS', 'known_hosts')
    options = ['-F', '/dev/null', '-i', key, '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'ConnectTimeout=8', '-o', 'UserKnownHostsFile=' + known]
    return target, port, options


def ssh(target, port, options, command, *, data=None, tty=False, check=True, capture=False):
    cmd = ['ssh', *options, '-p', port, '-t' if tty else '-T', *([] if tty else ['-o', 'BatchMode=yes']),
           target, command]
    return subprocess.run(cmd, input=data, check=check, capture_output=capture,
                          text=data is None or not isinstance(data, bytes))


def remote_policies(target, port, options):
    out = ssh(target, port, options, 'robotctl policy list --json', capture=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def slot_state(listing, slot):
    policies = listing.get('policies', listing)
    for state in policies.get('slots', []):
        if state.get('slot') == slot:
            return state
    return None


def sudo(command):
    """sudo without a password prompt when there is no terminal to type one into."""
    return ('sudo ' if interactive() else 'sudo -n ') + command


def check_sim_report(path, digest, slot):
    """使用者が指定したファイルと純正 SIM の結果を、機体に接続する前に照合する。"""
    result = json.loads(path.read_text())
    if result.get('policy_sha256') != digest:
        raise ValueError('SIM で確認した ONNX と SHA-256 が異なります')
    motion = result.get('motion') or {}
    if (result.get('interrupted') or not result.get('accepted') or result.get('session_exit') != 0
            or not result.get('recording_ok') or not motion.get('stayed_up')):
        raise ValueError('SIM の読み込み、終了、MCAP、転倒の判定を確認してください')
    slots = {result.get('slot')}
    if result.get('also_sitstand'):
        slots.add('sitstand')
    labels = ('sit', 'rise') if slot == 'sitstand' else (slot,)
    if slot not in slots or not all(motion.get('policy_samples', {}).get(k, 0) for k in labels):
        raise ValueError(f'{slot} の実行を確認できない SIM 記録です')


def cmd_deploy(args, parser):
    policy, kind = (args.onnx, 'file') if args.onnx else policy_file(args.name)
    report = validate_onnx(policy)
    payload = policy.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != report['sha256']:
        raise ValueError('検査中に ONNX が変更されました')
    if args.from_sim:
        check_sim_report(args.from_sim, digest, args.slot)
        print(f'SIM の試験記録と SHA-256 が一致しました。{digest}')
    target, port, options = ssh_base(args.target, parser)
    filename = f'{args.name}-{digest}.onnx'
    print(f'{policy} ({report["family"]}, SHA-256 {digest[:16]}…) を {target}:~/{REMOTE_DIR}/{filename} に送ります',
          flush=True)
    upload = (f'set -eu; test "$(uname -m)" = aarch64 || test -e /etc/duck-fake-robot || '
              f'{{ echo "aarch64 ではありません: $(uname -m)" >&2; exit 1; }}; '
              f'command -v robotctl >/dev/null || {{ echo "robotctl がありません" >&2; exit 1; }}; '
              f'mkdir -p "$HOME/{REMOTE_DIR}"; chmod 755 "$HOME/{REMOTE_DIR}"; cd "$HOME/{REMOTE_DIR}"; '
              f'tmp=$(mktemp .upload.XXXXXX); trap \'rm -f "$tmp"\' EXIT; cat > "$tmp"; '
              f'echo "{digest}  $tmp" | sha256sum -c --quiet -; chmod 644 "$tmp"; mv -f "$tmp" {filename}; '
              f'echo "$HOME/{REMOTE_DIR}/{filename}"')
    remote = ssh(target, port, options, upload, data=payload, capture=True).stdout.decode().strip().splitlines()[-1]
    print(f'転送しました: {remote} (ハッシュ一致)', flush=True)
    before = slot_state(remote_policies(target, port, options), args.slot)
    print(f'変更前の {args.slot}: {(before or {}).get("path", "?")}', flush=True)
    record = dict(deployed=now(), target=target, port=port, slot=args.slot, remote=remote, sha256=digest,
                  family=report['family'], kind=kind, before=before, verified=True, activated=False)
    if args.from_sim:
        record['sim_report'] = str(args.from_sim.resolve())
    if kind == 'file':
        save_json(DEV / 'artifacts/duck-stock' / 'deploys' / f'{args.name}-{args.slot}-{datetime.now():%Y%m%d-%H%M%S-%f}.json', record)
    elif folder(args.name).exists():
        save_json(folder(args.name) / 'deploys' / f'{datetime.now():%Y%m%d-%H%M%S}.json', record)
    command = f'sudo robotctl policy load {args.slot} {shlex.quote(remote)}'
    print('転送完了。スロットに適用するときだけ次を実行してください。')
    print(shlex.join(['ssh', *options, '-p', str(port), '-t', target, command]))


def cmd_reset(args, parser):
    target, port, options = ssh_base(args.target, parser)
    command = sudo('robotctl policy reset' + (f' {args.slot}' if args.slot else ''))
    print(f'+ ssh {target} {command}', flush=True)
    result = ssh(target, port, options, command, tty=interactive(), check=False)
    if result.returncode:
        raise RuntimeError(f'robotctl policy reset が失敗しました (終了コード {result.returncode})')
    ssh(target, port, options, 'robotctl policy list', check=False)


# ---------------------------------------------------------------- whole-daemon dev push

PUSH_DIR = DEV / 'artifacts/microduck-dev-push'


def push_checks(args, parser):
    """Each precondition of upstream scripts/dev-push.sh, explained before anything is sent."""
    checks = []
    def check(ok, label, fix=''):
        checks.append((bool(ok), label, fix))
        return bool(ok)
    home = Path.home() / 'host_home' if INSIDE else Path.home()
    key = Path(os.environ.get('DUCK_DEV_SECRET_KEY', home / '.duck-keys/team.dev.key'))
    check(key.is_file(), f'開発用署名鍵 {key}',
          'Pollen のチームから team.dev.key (CI がブランチ版に署名する秘密鍵) を受け取り、'
          '~/.duck-keys/team.dev.key に置くか DUCK_DEV_SECRET_KEY で場所を指定します。'
          '鍵がなければ機体は署名を検証できず、更新を拒否します')
    source = Path(args.source).resolve() if args.source else PUSH_DIR / 'microduck'
    check((DAEMON / 'scripts/dev-push.sh').is_file() if not args.source else (source / 'scripts/dev-push.sh').is_file(),
          f'デーモンのソース {source if args.source else DAEMON}', './dev-env/scripts/prepare-assets microduck')
    check(shutil.which('cargo'), 'cargo (パッケージ化と署名に xtask を使います)',
          'ホストに Rust を入れます: https://rustup.rs 。KDE の端末ではなくホストの端末で実行してください')
    if args.docker:
        emulated = Path('/proc/sys/fs/binfmt_misc/qemu-aarch64').exists() or os.uname().machine == 'aarch64'
        check(shutil.which('docker') and emulated, 'Docker と arm64 エミュレーション (--docker)',
              'sudo apt install qemu-user-static binfmt-support 。--docker はエミュレーションで遅くなります')
        check(not INSIDE, 'ホストで実行 (--docker はカレントディレクトリをバインドします)',
              'KDE のコンテナ内ではパスがホストと違うため、ホストの端末で実行してください')
    else:
        check(shutil.which('cargo-zigbuild') and shutil.which('zig'), 'cargo-zigbuild と zig',
              'cargo install cargo-zigbuild --locked と zig を入れるか、--docker を付けます')
    target, port, options = ssh_base(args.target, parser)
    probe = subprocess.run(['ssh', *options, '-p', port, '-T', '-o', 'BatchMode=yes', target, (
        'echo arch=$(uname -m); command -v robotctl >/dev/null && echo robotctl=yes; '
        'robotctl update apply --help 2>/dev/null | grep -q -- --from && echo from=yes; '
        'c=/etc/robot/updater.toml; if [ -r $c ]; then echo updater=yes; '
        'sd=$(sed -n \'s/^state_dir *= *"\\(.*\\)"/\\1/p\' $c); [ -n "$sd" ] && [ -e "$sd/allow-dev-builds" ] && echo dev=yes; '
        "grep -Eq '^allow_dev_keys *= *true' $c && echo dev=yes; fi; sudo -n true 2>/dev/null && echo sudo=yes; true")],
        capture_output=True, text=True, timeout=30)
    facts = dict(line.split('=', 1) for line in probe.stdout.split() if '=' in line)
    if check(probe.returncode == 0, f'SSH で {target}:{port} に接続',
             f'duck setup {target} で接続を確かめます ({probe.stderr.strip()[-200:]})'):
        check(facts.get('arch') == 'aarch64', f'機体が aarch64 (実際: {facts.get("arch")})',
              'dev-push は Microduck のボード (aarch64) 用のビルドです')
        check(facts.get('robotctl') == 'yes', '機体に robotctl がある', '純正 OS のボードではありません')
        check(facts.get('from') == 'yes', 'robotctl update apply --from が使える',
              '古いリリースです。一度だけ upstream の scripts/dev-push.sh --bootstrap で入れます (docs/robot/dev-push.md)')
        check(facts.get('dev') == 'yes', '開発ボード (allow-dev-builds が有効)',
              f'機体で sudo robotctl configure --allow-dev-daemon on を実行します。'
              '顧客向けの機体は開発鍵の署名を拒否します')
        check(facts.get('sudo') == 'yes' or interactive(), 'sudo を実行できる (パスワード入力用の端末)',
              '端末から実行するか、機体の sudo をパスワードなしにします')
    return checks, target, port, options, source


def ssh_shims(folder, options, port):
    """dev-push.sh calls plain ssh and scp; give them the same key, port and known_hosts as duck."""
    quoted = ' '.join(shlex.quote(o) for o in options)
    for tool, flag in (('ssh', '-p'), ('scp', '-P')):
        real = shutil.which(tool) or f'/usr/bin/{tool}'
        path = folder / tool
        path.write_text(f'#!/bin/sh\nexec {shlex.quote(real)} {quoted} {flag} {port} "$@"\n')
        path.chmod(0o755)


def cmd_push(args, parser):
    checks, target, port, options, source = push_checks(args, parser)
    print('dev-push の前提条件 (何も送る前に確認します)')
    for ok, label, fix in checks:
        print(f'  [{"OK" if ok else "NG"}] {label}')
        if not ok and fix:
            print(f'        → {fix}')
    if not all(ok for ok, _, _ in checks):
        raise SystemExit('前提条件を満たしていないため、ビルドも転送もしていません')
    if args.check:
        print('すべて満たしています。--check を外すとビルドして機体に入れます')
        return
    if not args.source:
        # Build in a copy so that target/, staged/ and dist/ never land in dev-env/vendor/.
        PUSH_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run(['rsync', '-a', '--delete', '--exclude', '/target/', '--exclude', '/staged/',
                        '--exclude', '/dist/', f'{DAEMON}/', f'{source}/'], check=True)
    with tempfile.TemporaryDirectory(prefix='duck-push-') as tmp:
        ssh_shims(Path(tmp), options, port)
        env = dict(os.environ, PATH=f'{tmp}:{os.environ["PATH"]}')
        cmd = ['sh', str(source / 'scripts/dev-push.sh'), *(['--docker'] if args.docker else []),
               *(['--dry-run'] if args.dry_run else []), target]
        print(f'純正の dev-push.sh で {target} に送ります', flush=True)
        raise SystemExit(subprocess.run(cmd, cwd=source, env=env).returncode)


# ---------------------------------------------------------------- fake robot

def host_path(path):
    """Where a dev-env path is on the Docker host (differs inside the KDE container)."""
    host = os.environ.get('ROBOT_HOST_WORKSPACE')
    return str(Path(host) / path.relative_to(DEV)) if INSIDE and host else str(path)


def fake_up(args):
    if not docker_image(ROBOTD_IMAGE):
        raise RuntimeError(f'{ROBOTD_IMAGE} がありません')
    if args.rebuild or not docker_image(FAKE_IMAGE):
        empty = tempfile.mkdtemp(prefix='duck-fake-')
        subprocess.run(['docker', 'build', '-t', FAKE_IMAGE, '-f',
                        str(DEV / 'containers/MicroduckFakeRobot.Dockerfile'), empty], check=True)
        os.rmdir(empty)
    # Never replace a running fake robot silently: someone may be deploying to it (--rebuild replaces it).
    running = [name for name in (FAKE, FAKE_BODY) if subprocess.run(
        ['docker', 'inspect', '-f', '{{.State.Running}}', name], capture_output=True, text=True).stdout.strip() == 'true']
    if running and not args.rebuild:
        raise RuntimeError(f'疑似機体はすでに起動しています（{", ".join(running)}）。'
                           '作り直すときは duck stock fake-robot down のあとで up するか、--rebuild を付けてください')
    fake_down(None)
    FAKE_DIR.mkdir(parents=True, exist_ok=True)
    key = FAKE_DIR / 'id_ed25519'
    host_key = FAKE_DIR / 'ssh_host_ed25519_key'
    for path, comment in ((key, 'duck-stock-fake-client'), (host_key, 'duck-fake-robot')):
        if not path.exists():
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', comment, '-f', str(path)], check=True)
    shutil.copy(key.with_suffix('.pub'), FAKE_DIR / 'authorized_keys')
    # The board's own config, with policies where a provisioned board keeps them.
    shutil.copy(DAEMON / 'deploy/robotd.toml', FAKE_DIR / 'robotd.toml')
    public = ' '.join(host_key.with_suffix('.pub').read_text().split()[:2])
    network = FAKE_ALIAS and subprocess.run(['docker', 'network', 'ls', '-q', '--filter',
                                             'name=^robot-dev-env_default$'], capture_output=True, text=True).stdout.strip()
    rl = host_path(RL)
    # --port 0 lets Docker choose a free port, read back below (parallel test runs use it).
    publish = f'127.0.0.1:{args.port}:22' if args.port else '127.0.0.1::22'
    try:
        subprocess.run(['docker', 'run', '-d', '--name', FAKE_BODY, '--hostname', 'duck-fake',
                        '--label', 'robot-dev.duck-stock=fake-robot',
                        *(['--network', 'robot-dev-env_default', '--network-alias', FAKE_ALIAS] if network else []),
                        '-p', publish, '-v', f'{rl}:/robo-dev-env/dev-env/vendor/microduck_rl:ro',
                        '-e', 'PYTHONPATH=/robo-dev-env/dev-env/vendor/microduck_rl/src', '-e', 'PYTHONDONTWRITEBYTECODE=1',
                        '--entrypoint', 'python3', ROBOTD_IMAGE, '-m', 'mjlab_microduck.sim.body_server', '--headless',
                        '--scene', '/robo-dev-env/dev-env/vendor/microduck_rl/src/mjlab_microduck/robot/microduck/scene_backlash.xml',
                        '--keyframe', 'SIT'], check=True, stdout=subprocess.DEVNULL)
        bound = subprocess.run(['docker', 'port', FAKE_BODY, '22/tcp'], capture_output=True, text=True,
                               check=True).stdout.split()[0]
        port = int(bound.rsplit(':', 1)[1])
        (FAKE_DIR / 'known_hosts').write_text(f'[127.0.0.1]:{port} {public}\n'
                                              + (f'{FAKE_ALIAS} {public}\n' if FAKE_ALIAS else ''))
        subprocess.run(['docker', 'run', '-d', '--name', FAKE, '--label', 'robot-dev.duck-stock=fake-robot',
                        '--network', f'container:{FAKE_BODY}',
                        '-v', f'{host_path(FAKE_DIR)}:/keys:ro',
                        '-v', f'{host_path(SHIPPED)}:/opt/robot/policies/current:ro', FAKE_IMAGE],
                       check=True, stdout=subprocess.DEVNULL)
        deadline = time.monotonic() + 90
        while not subprocess.run(['docker', 'exec', FAKE, 'test', '-S', '/run/robotd.sock'],
                                 capture_output=True).returncode == 0:
            running = subprocess.run(['docker', 'inspect', '-f', '{{.State.Running}}', FAKE], capture_output=True,
                                     text=True).stdout.strip() == 'true'
            if not running or time.monotonic() > deadline:
                print(subprocess.run(['docker', 'exec', FAKE, 'cat', '/var/log/robotd.log'], capture_output=True,
                                     text=True).stdout[-3000:])
                raise RuntimeError('疑似機体の robotd が起動しませんでした')
            time.sleep(1)
    except BaseException:
        fake_down(None)
        raise
    host = FAKE_ALIAS if INSIDE else '127.0.0.1'
    shown = '22' if INSIDE else str(port)
    print(f'疑似機体を起動しました (Debian 13, robotd --sim, robotctl)。次の環境変数で duck から使えます:\n'
          f'  export MICRODUCK_KEY={key} MICRODUCK_KNOWN_HOSTS={FAKE_DIR / "known_hosts"} MICRODUCK_PORT={shown}\n'
          f'  duck policies microduck@{host}\n'
          f'  duck stock deploy NAME microduck@{host}\n'
          f'これは練習用です。モーター、updaterd、configd はなく、dev-push の更新は試せません')
    return port


def fake_down(args):
    for name in (FAKE, FAKE_BODY):
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
    if args is not None:
        print('疑似機体を止めました')


def fake_logs(args):
    subprocess.run(['docker', 'exec', FAKE, 'tail', '-n', '80', '/var/log/robotd.log'])


# ---------------------------------------------------------------- CLI

def build_parser():
    parser = argparse.ArgumentParser(prog='duck stock', description=
        '純正 (upstream) の Microduck ワークフロー: 学習 → ONNX → robotd SIM での SIM2SIM → 実機。'
        '学習は upstream の microduck_rl (mjlab) を GPU コンテナで、配布は upstream の robotctl を使います。')
    sub = parser.add_subparsers(dest='op', required=True, metavar='COMMAND')
    sub.add_parser('tasks', help='upstream の学習タスクと対応する robotd スロットを表示')
    listing = sub.add_parser('list', help='workspace/microduck/results/stock の学習結果を表示')
    listing.add_argument('--names', action='store_true', help=argparse.SUPPRESS)
    listing.add_argument('--shipped', action='store_true', help=argparse.SUPPRESS)
    setup = sub.add_parser('setup', help='学習イメージを作り、upstream の Python 環境を uv で同期')
    setup.add_argument('--rebuild', action='store_true', help='学習イメージを作り直す')
    train = sub.add_parser('train', help='upstream の学習器を GPU コンテナで実行')
    train.add_argument('name', type=name, metavar='NAME')
    train.add_argument('--task', required=True, metavar='TASK', help='duck stock tasks の名前')
    train.add_argument('--envs', type=int, default=256, metavar='N', help='並列環境数 (既定 256)')
    train.add_argument('--iterations', type=int, default=100, metavar='M', help='学習反復数 (既定 100)')
    train.add_argument('--seed', type=int, default=42, metavar='S')
    train.add_argument('--resume', action='store_true', help='NAME の最新チェックポイントから続ける')
    train.add_argument('--device', choices=('gpu', 'cpu'), default='gpu')
    train.add_argument('--save-every', type=int, metavar='K', help='K 反復ごとに model_N.pt を保存')
    train.add_argument('--wandb', action='store_true', help='TensorBoard ではなく W&B 形式で記録 (オフライン)')
    train.add_argument('--view', action='store_true', help='学習後に Viser ビューアを KDE で開く')
    export = sub.add_parser('export', help='チェックポイントを upstream の exporter で ONNX にして検証')
    export.add_argument('name', type=name, metavar='NAME')
    export.add_argument('--checkpoint', type=int, metavar='N', help='model_N.pt (既定は最新)')
    export.add_argument('--mouth', choices=MOUTH_OWNERS, default='robot', help='メタデータ mouth (既定 robot)')
    export.add_argument('--device', choices=('gpu', 'cpu'), default='gpu')
    check = sub.add_parser('check', help='ONNX を robotd と同じ規則で検査 (ファイルか NAME)')
    check.add_argument('onnx', metavar='FILE|NAME')
    play = sub.add_parser('play', help='upstream の Viser ビューアで学習結果を KDE に表示')
    play.add_argument('name', type=name, metavar='NAME')
    play.add_argument('--checkpoint', type=int, metavar='N')
    play.add_argument('--envs', type=int, default=4, metavar='N')
    sim = sub.add_parser('sim', help='ONNX を robotd SIM のスロットに入れて歩かせ、MCAP と判定を残す')
    sim.add_argument('name', type=name, metavar='NAME', help='学習結果の名前、または同梱モデル名 (velstand など)')
    sim.add_argument('--also-sitstand', action='store_true', help='同じ ONNX を walk と sitstand に登録する SIM 試験')
    sim.add_argument('--slot', choices=SLOTS, default='walk')
    sim.add_argument('--seconds', type=float, default=20., metavar='T', help='記録する秒数 (既定 20)')
    sim.add_argument('--vx', type=float, default=.2, help='前進指令 m/s (-0.2〜0.2, 既定 0.2)')
    sim.add_argument('--onnx', metavar='FILE', help='NAME の代わりにこのファイルを使う')
    sim.add_argument('--live', action=argparse.BooleanOptionalAction, default=None, help='Lichtblick を KDE で開く（省略時は sim.live、MCAP は常時記録）')
    deploy = sub.add_parser('deploy', help='ONNX を機体に転送して照合し、適用コマンドを表示')
    deploy.add_argument('name', type=name, metavar='NAME')
    deploy.add_argument('target', nargs='?', metavar='USER@HOST', help='既定は duck select の接続先')
    deploy.add_argument('--onnx', type=Path, metavar='FILE', help='指定した ONNX を転送する。NAME は転送先のファイル名に使う')
    deploy.add_argument('--from-sim', type=Path, metavar='JSON', help='純正 SIM の判定、スロットと ONNX の SHA-256 を転送前に照合する')
    deploy.add_argument('--slot', choices=SLOTS, default='walk')
    reset = sub.add_parser('reset', help='実機のスロットを出荷時のモデルに戻す (robotctl policy reset)')
    reset.add_argument('target', nargs='?', metavar='USER@HOST')
    reset.add_argument('--slot', choices=SLOTS, help='省略するとすべてのスロット')
    push = sub.add_parser('push', help='upstream の scripts/dev-push.sh でデーモン全体を開発ボードに入れる')
    push.add_argument('target', nargs='?', metavar='USER@HOST')
    push.add_argument('--check', action='store_true', help='前提条件の確認だけ行う')
    push.add_argument('--docker', action='store_true', help='zigbuild の代わりに arm64 コンテナでビルド')
    push.add_argument('--dry-run', action='store_true', help='機体での apply を --dry-run にする')
    push.add_argument('--source', metavar='DIR', help='自分で変更したデーモンのチェックアウト (既定は固定版の複製)')
    fake = sub.add_parser('fake-robot', help='配布の練習用の疑似機体 (Debian 13 + robotd --sim) を操作')
    fake.add_argument('action', choices=('up', 'down', 'logs'))
    fake.add_argument('--port', type=int, default=2222, help='0 で空いているポートを Docker に選ばせる')
    fake.add_argument('--rebuild', action='store_true')
    return parser


def main(argv):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.op in ('train',) and not (1 <= args.envs <= 65536 and 1 <= args.iterations <= 10**6 and args.seed >= 0):
        parser.error('--envs、--iterations、--seed の値を確認してください')
    if args.op == 'sim' and args.also_sitstand and args.slot != 'walk':
        parser.error('--also-sitstand は walk スロット用です')
    if args.op == 'sim' and (not -.2 <= args.vx <= .2 or not 1 <= args.seconds <= 600):
        parser.error('--vx は -0.2〜0.2、--seconds は 1〜600 で指定してください')
    handlers = dict(tasks=cmd_tasks, list=lambda a: list_results(a.names, a.shipped), setup=cmd_setup, train=cmd_train,
                    export=cmd_export, check=cmd_check, play=cmd_play, sim=cmd_sim)
    if args.op in handlers:
        return handlers[args.op](args)
    if args.op == 'fake-robot':
        return dict(up=fake_up, down=fake_down, logs=fake_logs)[args.action](args)
    return dict(deploy=cmd_deploy, reset=cmd_reset, push=cmd_push)[args.op](args, parser)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode or 1)
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
