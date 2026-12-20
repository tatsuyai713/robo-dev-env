"""SIM-only S1 project workflow. Each stage uses the public s1 CLI."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

SDK = Path(__file__).resolve().parents[1]
WORK = (Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent) / 'workspace/s1'
STAGES = ('train', 'evaluate', 'export', 'sim')


def read(path):
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f'{path} は JSON オブジェクトで指定してください')
    return value


def verified_result(result):
    manifest = read(result/'manifest.json')
    files = manifest.get('files')
    if manifest.get('version') != 3 or not isinstance(files, dict):
        raise ValueError('学習結果の形式が違います')
    hooks = ('task.py', 'reward.py') if manifest.get('task_api') or 'task.py' in files or 'reward.py' in files else ()
    if 'isaac_scene.py' in files or (result/'isaac_scene.py').exists():
        hooks += ('isaac_scene.py',)
    if manifest.get('algorithm') == 'bc':
        hooks += ('demonstrations.npz',)
    for name in (*hooks, 'model.onnx', 'model.pt', 'reference.npz', 'train.py', 'model.py', 'io.yaml'):
        if files.get(name) != hashlib.sha256((result/name).read_bytes()).hexdigest():
            raise ValueError(f'{name} が学習結果と一致しません')
    return manifest


def parse(argv):
    p = argparse.ArgumentParser(prog='s1 workflow', description='目標追従の学習から C++ SIM まで。実機は使用しません。')
    p.add_argument('name', help='新しい学習名。推論アプリ名は NAME-app')
    p.add_argument('--algorithm', choices=('ppo', 'sac', 'bc', 'cem'), default='ppo',
                   help='既定の学習環境は ppo、sac、bc が MuJoCo（s1 train と同じ）、cem が planar')
    p.add_argument('--teacher', help='BC の教師となる学習名')
    p.add_argument('--model', choices=('compact', 'wide'), help='学習用の生成モデル')
    p.add_argument('--engine', choices=('isaac', 'mujoco'),
                   help='学習・評価・SIM に使う物理エンジン。既定は mujoco。isaac は NVIDIA の使用条件に同意して ACCEPT_EULA=Y を付けたときだけ')
    p.add_argument('--parallel', type=int)
    p.add_argument('--iterations', type=int, help='学習の反復回数')
    p.add_argument('--device', choices=('cpu', 'gpu', 'auto'))
    p.add_argument('--seed', type=int, help='学習の乱数シード')
    p.add_argument('--until', choices=STAGES, default='sim', help='ここまで実行')
    p.add_argument('--resume', action='store_true', help='既存の学習や生成済みアプリを再利用し、評価と SIM を再実行')
    p.add_argument('--dry-run', action='store_true', help='実行するコマンドを表示するだけ')
    p.add_argument('--min-success', type=float, help='通常・外乱それぞれの合格率下限（0〜1）')
    p.add_argument('--live', action='store_true', help='C++ SIM 実行時に Lichtblick を開く')
    p.add_argument('--x', type=float, default=.2)
    p.add_argument('--y', type=float, default=.1)
    a = p.parse_args(argv)
    if a.name == 'all':
        p.error('all は予約語です')
    if not re.fullmatch('[a-z][a-z0-9_-]{0,44}', a.name):
        p.error('名前は英小文字で始まる 1〜45 文字の英小文字・数字・_・- です')
    if a.teacher and (a.algorithm != 'bc' or not re.fullmatch('[a-z][a-z0-9_-]{0,48}', a.teacher)):
        p.error('--teacher は BC の教師となる学習名です')
    if a.algorithm == 'bc' and not a.resume and not a.teacher:
        p.error('BC の新規作成には --teacher が必要です')
    if a.model and a.algorithm == 'cem':
        p.error('--model は PPO・SAC・BC 専用です')
    if a.iterations is not None and (a.algorithm == 'cem' or a.iterations < 1):
        p.error('--iterations は PPO・SAC・BCで 1 以上です')
    if a.parallel is not None and not 1 <= a.parallel <= 4096:
        p.error('--parallel は 1〜4096 です')
    if a.seed is not None and a.seed < 0:
        p.error('--seed は 0 以上です')
    if not .05 < math.hypot(a.x, a.y) <= .30:
        p.error('目標距離は 5 cm より遠く 30 cm 以内にしてください')
    if a.min_success is not None and (not 0 <= a.min_success <= 1 or a.until == 'train'):
        p.error('--min-success は評価以降に 0〜1 で指定します')
    if a.engine == 'isaac' and a.algorithm == 'cem':
        p.error('--engine は PPO・SAC・BC 専用です（cem は planar で学習します）')
    if a.engine == 'isaac' and os.environ.get('ACCEPT_EULA') != 'Y' and not a.dry_run:
        # Before anything is created: s1 train would stop at the same check after the project is made.
        p.error('Isaac Lab での学習は NVIDIA の使用条件への同意が必要です。読んで同意する場合だけ、'
                'ACCEPT_EULA=Y s1 workflow ... --engine isaac と実行してください（--engine を付けなければ MuJoCo で学習します）')
    return a


def workflow(a):
    key, app = a.name, a.name + '-app'
    source, result, target = WORK/'training'/key, WORK/'results/training'/key, WORK/'app'/app
    # MuJoCo by default, as s1 project new --training and s1 train: it needs no NVIDIA licence.
    example, engine = ('ppo', 'mujoco') if a.algorithm != 'cem' else ('goal', 'planar')
    engine = a.engine or engine

    def command(*args, capture=False):
        print('+', shlex.join(['s1', *args]), flush=True)
        if not a.dry_run:
            done = subprocess.run([SDK/'s1', *args], check=True, text=True, stdout=subprocess.PIPE if capture else None)
            if capture:
                print(done.stdout, end='')
                return json.loads(done.stdout)

    use_app = a.until in ('export', 'sim')
    if not a.resume and (source.exists() or result.exists() or (use_app and target.exists())):
        raise ValueError('既存の名前です。別名を選ぶか --resume を指定してください')
    if a.resume and not source.is_dir():
        raise ValueError('再開する学習プロジェクトがありません')
    if use_app and target.exists() and not result.is_dir():
        raise ValueError(f'{app} は既に存在します。別の学習名を選んでください')
    if a.resume:
        project = read(source/'project.json')
        if a.model and project.get('model', 'compact') != a.model:
            raise ValueError('既存のプロジェクトと --model が違います')
        if project.get('example') != example or (example == 'ppo' and project.get('algorithm', 'ppo') != a.algorithm):
            raise ValueError('既存のサンプルと --algorithm が違います')
    else:
        template = ['--algorithm', a.algorithm, '--model', a.model or 'compact'] if example == 'ppo' else ['--example', example]
        command('project', 'new', key, '--training', *template)
    if a.algorithm == 'bc':
        from robot_demonstrate import prepare_dataset
        prepare_dataset(a.teacher, key, source, result.parent, command)
    overrides = {k: getattr(a, k) for k in ('iterations', 'parallel', 'device', 'seed') if getattr(a, k) is not None}
    reuse = a.resume and result.is_dir()
    if not reuse:
        opts = [v for k, val in overrides.items() for v in ('--'+k, str(val))]
        command('train', key, '--engine', engine, *opts)
    manifest = {} if a.dry_run and not reuse else verified_result(result)
    if reuse:
        hooks = ('task.py', 'reward.py') if project.get('task_api') or 'task.py' in manifest['files'] else ()
        if manifest.get('algorithm', 'ppo') != a.algorithm and example == 'ppo':
            raise ValueError('保存した学習方式が一致しません')
        if a.algorithm == 'bc':
            hooks += ('demonstrations.npz',)
        if manifest.get('engine') == 'isaac' and a.algorithm == 'ppo' and (
                'isaac_scene.py' in manifest['files'] or (source/'isaac_scene.py').exists()):
            if not (source/'isaac_scene.py').is_file():
                raise ValueError('学習時の isaac_scene.py がありません')
            hooks += ('isaac_scene.py',)
        for filename in (*hooks, 'model.py', 'train.py', 'io.yaml'):
            path = source/filename
            if filename in ('task.py', 'reward.py') and not project.get('task_api') and not any(
                    (source/f).exists() for f in ('task.py', 'reward.py')):
                path = SDK/'policy/s1_app/examples/ppo'/filename
            if hashlib.sha256(path.read_bytes()).hexdigest() != manifest['files'].get(filename):
                raise ValueError(f'{filename} が保存済みの学習結果と違います。新しい名前で学習してください')
        if a.engine is None and example == 'ppo':
            engine = manifest.get('engine', engine)  # --resume without --engine: the engine of the saved result
        if manifest.get('engine') != engine or any(
                manifest.get('requested_device' if k == 'device' else k) != val for k, val in overrides.items()):
            raise ValueError('既存の学習結果と指定条件が違います。条件を変えるときは別の名前を使ってください')
        print('保存済みの学習結果を使用', result)
    if a.until == 'train':
        return
    count = min(manifest.get('parallel', a.parallel or 256), 64) if example == 'ppo' else 64
    sim_engine = 'isaac' if engine == 'isaac' else 'mujoco'
    report = command('evaluate', key, '--engine', sim_engine, '--scenario', 'transfer', '--episodes', str(count),
                     '--json', capture=True)
    if not a.dry_run:
        if report['model_sha256'] != manifest['files']['model.onnx']:
            raise ValueError('学習と評価のモデルが一致しません')
        for case in ('nominal', 'stress'):
            rate = report[case]['success_rate']
            # 合格率の下限を省略した場合も、不正な評価値ではアプリを生成しない。
            if type(rate) not in (int, float) or not 0 <= rate <= 1:
                raise ValueError(f'{case} の到達率は 0〜1 の数値である必要があります')
            if a.min_success is not None and rate < a.min_success:
                raise ValueError(f'{case} の到達率 {rate:.1%} が合格基準 {a.min_success:.1%} を満たしません')
    if a.until == 'evaluate':
        return
    if target.exists():
        sys.path.insert(0, str(SDK/'sim/learning/s1'))
        from s1_learning import verify_app
        record = verify_app(target)
        if (not a.resume or read(target/'project.json').get('training') != key
                or record.get('training') != key or record.get('onnx_sha256') != manifest['files']['model.onnx']):
            raise ValueError(f'{app} は別のモデルのアプリです')
        print('既存のアプリを使用', target)
    else:
        command('project', 'new', app, '--from', key)
    if a.until == 'sim':
        command('sim', app, '--engine', sim_engine, '--x', str(a.x), '--y', str(a.y), '--live' if a.live else '--no-live')


def main():
    a = parse(sys.argv[1:])
    try:
        workflow(a)
    except subprocess.CalledProcessError as error:
        print('中断した工程を確認し、再開時は同じ引数に --resume を追加してください。', file=sys.stderr)
        return error.returncode
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f's1 workflow: {error}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    if not a.dry_run:
        print('結果の確認  s1 results', a.name)
    return 0


if __name__ == '__main__':
    sys.exit(main())
