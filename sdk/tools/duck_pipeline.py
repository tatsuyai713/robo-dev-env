"""Microduck 目標追従の学習、C++ 推論照合、SIM 評価、記録確認を順に実行します。実機は使いません。"""
import argparse
import math
import os
import shlex
import subprocess

import duck_project as project
from duck_workflow import DUCK, application, digest, read, training


def parse(argv):
    p = argparse.ArgumentParser(prog='duck workflow', description=__doc__, allow_abbrev=False)
    p.add_argument('name', type=project.name, help='学習名。推論アプリは NAME-app')
    p.add_argument('--example', choices=['joints', 'locomotion'], help='座位または立位からの関節学習と SIM 試験（--example joints --algorithm ppo）')
    p.add_argument('--algorithm', choices=['ppo', 'sac', 'bc', 'cem', 'joints'], help='既定は PPO。旧指定 joints は --example joints --algorithm ppo と同じ')
    p.add_argument('--teacher', type=project.name, help='BC の教師モデル名')
    p.add_argument('--model', choices=['compact', 'wide'], help='学習用モデル')
    p.add_argument('--engine', choices=['isaac', 'mujoco'],
                   help='学習と評価に使う物理エンジン。既定は mujoco（duck train と同じ）。isaac は NVIDIA の使用条件に同意して '
                        'ACCEPT_EULA=Y を付けたときだけ')
    p.add_argument('--parallel', type=int)
    p.add_argument('--iterations', type=int, help='学習の反復回数')
    p.add_argument('--device', choices=['auto', 'cpu', 'gpu'])
    p.add_argument('--seed', type=int)
    p.add_argument('--until', choices=['train', 'verify', 'evaluate', 'review'], default='review')
    p.add_argument('--resume', action='store_true', help='既存プロジェクトを使用。学習済みなら保存した結果を照合して使います')
    p.add_argument('--dry-run', action='store_true', help='実行予定を表示するだけ')
    p.add_argument('--live', action='store_true', help='SIM のライブ表示')
    p.add_argument('--x', type=float, default=.8)
    p.add_argument('--y', type=float, default=0.)
    p.add_argument('--seconds', type=float, help='関節の試験は既定 10 秒、目標追従は 30 秒')
    a = p.parse_args(argv)
    if a.algorithm == 'joints':
        a.example, a.algorithm = 'joints', 'ppo'
    if a.example in ('joints', 'locomotion') and a.algorithm not in (None, 'ppo'):
        p.error('関節学習は --algorithm ppo を指定してください')
    if len(a.name) > 45 and a.example not in ('joints', 'locomotion') and not (a.resume and (project.spec_of(a.name) or {}).get('example') == 'joints'):
        p.error('学習名は 45 文字以内です（-app を追加します）')
    if a.parallel is not None and not project.PARALLEL[0] <= a.parallel <= project.PARALLEL[1]:
        p.error(f'--parallel は {project.PARALLEL[0]}〜{project.PARALLEL[1]} です')
    if a.seed is not None and a.seed < 0:
        p.error('--seed は 0 以上です')
    if a.iterations is not None and a.iterations < 1:
        p.error('--iterations は 1 以上です')
    if not .25 < math.hypot(a.x, a.y) < math.inf or (a.seconds is not None and not 1 <= a.seconds <= 3600):
        p.error('目標距離は 0.25 m より遠い有限値、時間は 1〜3600 秒で指定してください')
    if a.engine == 'isaac' and os.environ.get('ACCEPT_EULA') != 'Y' and not a.dry_run:
        # Before anything is created: duck train would stop at the same check after the project is made.
        p.error('Isaac Lab での学習は NVIDIA の使用条件への同意が必要です。読んで同意する場合だけ、'
                'ACCEPT_EULA=Y duck workflow ... --engine isaac と実行してください（--engine を付けなければ MuJoCo で学習します）')
    return a


def check_sources(source, result, manifest):
    files = manifest['files']
    extra = ('demonstrations.npz',) if manifest.get('algorithm') == 'bc' else ()
    for name in (*extra, 'io.yaml', 'model.py', 'train.py', 'task.py', 'reward.py'):
        original, snapshot = source/name, result/name
        if name in ('task.py', 'reward.py') and not original.exists() and not original.is_symlink():
            if name not in files and not snapshot.exists():
                continue
            # Older training projects can use the SDK defaults archived by duck_learning.
            if manifest.get('algorithm') in ('ppo', 'sac', 'bc'):
                original = project.TEMPLATE/'examples/ppo'/name
        if (original.is_symlink() or snapshot.is_symlink() or not original.is_file() or not snapshot.is_file()
                or files.get(name) != digest(original) or files.get(name) != digest(snapshot)
                or (isinstance(manifest.get('sources'), dict) and manifest['sources'].get(name) != files.get(name))):
            raise ValueError(f'{name} が保存済みの学習結果と違います。別の名前で学習してください')


def main(argv):
    a = parse(argv)
    key, app = a.name, a.name+'-app'
    source, result, target = project.TRAINING/key, project.RESULTS/key, project.ROOT/app

    def command(*args):
        print('+', shlex.join(['duck', *args]), flush=True)
        if not a.dry_run:
            subprocess.run([DUCK, *args], check=True)

    for path in (source, result, target, project.ROOT/key, project.TRAINING/app):
        if path.is_symlink():
            raise ValueError(f'{path} はシンボリックリンクです')
    if (project.ROOT/key).exists() or (project.TRAINING/app).exists():
        raise ValueError('学習名または推論アプリの名前が既存のプロジェクトと重複しています')
    if not a.resume and any(p.exists() for p in (source, result, target)):
        raise ValueError('既存の名前です。別の名前か --resume を指定してください')
    if a.resume and not source.is_dir():
        raise ValueError('再開する学習プロジェクトがありません')
    if target.exists() and not result.is_dir():
        raise ValueError(f'{app} の学習結果を確認できません')
    spec = read(source/'project.json') if a.resume else {}
    if a.example in ('joints', 'locomotion') or spec.get('example') == 'joints':
        if a.algorithm not in (None, 'ppo'):
            raise ValueError('関節学習は --algorithm ppo を指定してください')
        if a.teacher or a.model or a.live or a.until == 'verify' or (a.x, a.y) != (.8, 0.):
            raise ValueError('関節学習では教師・モデル種別・目標点・ライブ表示・C++ 照合を指定できません')
        if a.seconds is not None and not 1.1 <= a.seconds <= 60:
            raise ValueError('関節学習の --seconds は 1.1〜60 秒です')
        if a.resume and spec.get('example') != 'joints':
            raise ValueError('関節学習のプロジェクトではありません')
        if a.resume and a.example and spec.get('profile', 'joints') != a.example:
            raise ValueError('立位と座位の学習プロジェクトは別の名前を使用してください')
        if not a.resume:
            command('project', 'new', key, '--training', '--example', a.example, '--algorithm', 'ppo')
        options = {k: getattr(a, k) for k in ('engine', 'parallel', 'iterations', 'device', 'seed')
                   if getattr(a, k) is not None}
        if a.resume and result.exists():
            manifest = read(result/'manifest.json')
            expected = spec.get('algorithm', 'joints')
            if (manifest.get('algorithm') != expected or manifest.get('profile') != spec.get('profile') or
                    (expected == 'ppo' and manifest.get('example') != 'joints')) or any(
                    manifest.get('requested_device' if k == 'device' else k) != v for k, v in options.items()):
                raise ValueError('保存された関節学習の条件と指定が一致しません')
            worlds = [read(path) if path.exists() else {} for path in (source/'world.json', result/'world.json')]
            # No file, an empty blocks array and an empty objects array all mean a flat floor.
            worlds = [{'blocks': [], 'objects': []} | world for world in worlds]
            if worlds[0] != worlds[1]:
                raise ValueError('学習時から world.json が変更されています。別名で学習してください')
            for filename in ('prior.npy', 'initial.onnx', 'isaac_scene.py'):
                original, snapshot = source/filename, result/filename
                if original.is_symlink() or snapshot.is_symlink() or (
                        (original.exists() or snapshot.exists()) and
                        (not original.is_file() or not snapshot.is_file() or digest(original) != digest(snapshot))):
                    raise ValueError(f'学習時から {filename} が変更されています')
            for filename in ('model.py', 'train.py', 'reward.py', 'training.json'):
                if digest(source/filename) != digest(result/filename):
                    raise ValueError(f'学習時から {filename} が変更されています。別名で学習してください')
        else:
            options.setdefault('engine', 'mujoco')
            command('train', key, *(v for k, x in options.items() for v in ('--'+k, str(x))))
        if a.until != 'train':
            for stage in ('zero', 'walk'):
                command('sim', key, '--stage', stage, '--seconds', str(a.seconds or 10.))
            if a.until == 'review':
                command('review', key)
        return
    a.seconds = a.seconds or 30.
    algorithm = a.algorithm or ('cem' if spec.get('example') == 'goal' else spec.get('algorithm', 'ppo'))
    example = 'goal' if algorithm == 'cem' else 'ppo'
    if a.teacher and algorithm != 'bc':
        raise ValueError('--teacher は BC 専用です')
    if algorithm == 'bc' and not a.teacher and not a.resume:
        raise ValueError('BC の新規作成には --teacher が必要です')
    if algorithm == 'cem' and (a.iterations is not None or a.model):
        raise ValueError('--iterations と --model は PPO・SAC・BC 専用です')
    if a.resume:
        if (spec.get('type') != 'training' or spec.get('version') != 2 or spec.get('robot') != 'microduck'
                or spec.get('example') != example or (example == 'ppo' and spec.get('algorithm', 'ppo') != algorithm) or (a.model and a.model != spec.get('model', 'compact'))):
            raise ValueError('プロジェクトの種類、学習方式またはモデルが一致しません')
    else:
        template = ['--algorithm', algorithm, '--model', a.model or 'compact'] if algorithm != 'cem' else ['--example', 'goal']
        command('project', 'new', key, '--training', *template)
    if algorithm == 'bc':
        from robot_demonstrate import prepare_dataset
        prepare_dataset(a.teacher, key, source, result.parent, command)
    overrides = {k: getattr(a, k) for k in ('engine', 'parallel', 'iterations', 'device', 'seed')
                 if getattr(a, k) is not None}
    reuse = a.resume and result.exists()
    if not reuse:
        # MuJoCo by default, as duck project new --training and duck train: it needs no NVIDIA licence.
        overrides.setdefault('engine', 'mujoco')
        command('train', key, *(arg for k, v in overrides.items() for arg in ('--'+k, str(v))))
    engine = overrides.get('engine', 'mujoco')
    if reuse or not a.dry_run:
        manifest = training(key)
        check_sources(source, result, manifest)
        engine = manifest['engine']
        if (manifest.get('algorithm', 'cem') != algorithm
                or any(manifest.get('requested_device' if k == 'device' else k) != v for k, v in overrides.items())):
            raise ValueError('保存された学習条件と指定が一致しません')
        if reuse:
            print('検証した学習結果を使用', result, flush=True)
        if target.exists():
            application(key, manifest['files']['model.onnx'], create=False)
    if a.until == 'train':
        return
    command('verify', key, '--sim')
    if a.until == 'verify':
        return
    try:
        command('evaluate', key, '--engine', engine, '--x', str(a.x), '--y', str(a.y),
                '--seconds', str(a.seconds), '--live' if a.live else '--no-live')
    finally:
        if a.until == 'review':
            command('review', key)
