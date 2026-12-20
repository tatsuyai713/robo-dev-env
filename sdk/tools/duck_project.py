"""Microduck projects made from io.yaml: the same workflow as S1 projects (sdk/tools/s1-project).

  duck project new NAME --training [--example goal]   training project (model.py, train.py, training.json)
  duck project generate NAME                           code from io.yaml (USER CODE regions stay)
  duck train NAME [--engine mujoco|surrogate|isaac] [--device auto|gpu|cpu] [--parallel N] [--seed S]
  duck project new APP --from NAME                     inference app: the trained model as C code in a ROS 2 node
  duck project new APP --bridge                        app without a model, on duck_bridge topics
  duck project build APP [--yocto]                     simapp_APP (x86_64 SIM) or app_APP (aarch64) from one source
  duck project migrate APP                             CMakeLists.txt and the generated node to the current template
  duck sim APP [--x X --y Y [--until-reached [HOLD]]] [--seconds T] [--live]
                                                       robotd SIM + duck_bridge + the node, recorded as MCAP
  duck project deploy APP --sim | APP [USER@HOST]      managed SIM service, or a robot unit next to duck_bridge

Projects of the earlier form (no project.json, or the CMake apps of duck project new APP) keep their commands:
sdk/duck hands everything this module does not claim back to its own code (route() returns PASS).
"""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime

import robot_config as cfg

SDK = Path(__file__).resolve().parents[1]
INSIDE = SDK == Path('/sdk')
DEV = Path('/robo-dev-env/dev-env') if INSIDE else SDK.parent/'dev-env'
WORK = Path('/robo-dev-env/workspace') if INSIDE else SDK.parent/'workspace'
ART = DEV/'artifacts'
ROOT = WORK/'microduck/app'
TRAINING = WORK/'microduck/training'
RESULTS = WORK/'microduck/results/training'
TEMPLATE = SDK/'policy/duck_app'
IMAGE = 'robot-dev-microduck:cuda12.9'
VENV = 'artifacts/microduck-training-env/bin/python'
SETTINGS = ('engine', 'seed', 'parallel', 'device')
OPTIONS = cfg.OPTIONS['duck']
DEFAULTS = {field: OPTIONS['train.' + field][0] for field in SETTINGS}
ENGINES = ('mujoco', 'surrogate', 'isaac')
DEVICES = OPTIONS['train.device'][1]
PARALLEL = OPTIONS['train.parallel'][1]
OPTIONAL = ('pass', 'randomize')
DEVICE_ACTIONS = ('deploy', 'check', 'start', 'stop', 'restart', 'status', 'installed', 'enable', 'disable',
                  'remove', 'logs')
PASS = object()  # route(): not a project of this module, sdk/duck goes on with its own code
NAME = re.compile('[a-z][a-z0-9_-]{0,48}')


def name(value):
    if not NAME.fullmatch(value):
        raise argparse.ArgumentTypeError('英小文字で始まる 1〜49 文字の英小文字・数字・_・- で指定してください')
    return value


def lines(value):
    try:
        count = int(value)
    except ValueError:
        count = 0
    if not 1 <= count <= 500:
        raise argparse.ArgumentTypeError('行数は 1〜500 で指定してください')
    return count


# Same defaults as s1 project build: the robot by default, --sim for this PC's SIM.
NEW_HELP = ('プロジェクトを作ります。指定なしは io.yaml から作るアプリ（モデルなし。io.yaml で信号を選び、app.hpp に処理を書く。'
            'duck_bridge のトピックを使う）、--training は学習用プロジェクト（--example goal は完成したサンプル、'
            '--example joints は座位から関節を直接制御する PPO 学習、--algorithm ppo は PPO の目標追従）、--from TRAINING は学習結果を使う推論アプリ。'
            '作成済みの名前でもう一度実行すると、自動生成の部分だけを作り直します（USER CODE の区画と io.yaml は残る）')
BUILD_HELP = ('アプリをビルドします。既定は機体用 aarch64（app_NAME、LWRCL Zenoh）、--sim でこの PC の SIM 用 x86_64'
              '（simapp_NAME）。duck sim と duck project deploy --sim は SIM 用を自分でビルドします')


def io():
    sys.path.insert(0, str(SDK/'policy'))
    import duck_app_io
    return duck_app_io


def write(path, obj):
    # Replace atomically: an interrupted write must not leave a truncated project.json.
    temp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    temp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n')
    os.replace(temp, path)


def warn(text):
    print(text, file=sys.stderr, flush=True)


def call(*cmd, **kwargs):
    return subprocess.run(list(map(str, cmd)), check=True, **kwargs)


# ------------------------------------------------------------------ projects

def folder_of(key):
    return TRAINING/key if (TRAINING/key).is_dir() else ROOT/key


def spec_of(key):
    """project.json of a Microduck project of this module, else None (earlier forms, unknown names)."""
    path = folder_of(key)/'project.json'
    if not NAME.fullmatch(key) or not path.is_file() or path.is_symlink():
        return None
    try:
        spec = json.loads(path.read_text())
    except json.JSONDecodeError:
        sys.exit(f'{path} を JSON として読めません')
    if not isinstance(spec, dict) or spec.get('robot') != 'microduck' or spec.get('version') != 2:
        return None
    if spec.get('type') not in ('app', 'training'):
        sys.exit(f'{key}: project.json の type が不正です')
    return spec


def readme(folder, kind, key):
    """README.md of a project, as s1 project new writes one (sdk/policy/duck_app/README-KIND.md)."""
    template = TEMPLATE/f'README-{kind}.md'
    if not template.is_file():
        return
    # 再生成では利用者の追記を残し、リンク先にも書き込まない。
    text = template.read_text().replace('NAME', key).replace('FOLDER', str(folder))
    try:
        with (folder/'README.md').open('x') as output:
            output.write(text)
    except FileExistsError:
        pass


def taken(key):
    return any(p.exists() or p.is_symlink() for p in (ROOT/key, TRAINING/key))


def create(key, kind, source=None, example=None, io_path=None, model=None, algorithm=None):
    existing = spec_of(key)
    if existing:
        if example and existing.get('profile', existing.get('example')) != example:
            sys.exit(f'{key} は別のプロジェクトです。サンプルを変えるには別の名前を指定してください')
        if algorithm and existing.get('algorithm', 'ppo') != algorithm:
            sys.exit(f'{key} は別のアルゴリズムです。別の名前を指定してください')
        if model and existing.get('model', 'compact') != model:
            sys.exit(f'{key} は別のモデルです。モデルを変えるには別の名前を指定してください')
        return regenerate(key, kind, source, io_path)
    if taken(key):
        if (folder_of(key)/'CMakeLists.txt').is_file():
            sys.exit(f'{key} は以前の形式の CMake アプリなので、io.yaml から作り直せません。別の名前を指定してください'
                     '（自分の処理は新しいプロジェクトの app.hpp に移します）')
        sys.exit(f'{key} はすでにあります。別の名前を指定してください（duck project list）')
    if kind == 'training' and (RESULTS/key).exists():
        sys.exit(f'学習結果 {RESULTS/key} がすでにあります。別の名前を指定するか、'
                 f'要らなければ duck project delete {key} --results で消してください')
    folder = (TRAINING if kind == 'training' else ROOT)/key
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir()
    duck = io()
    try:
        spec = dict(type=kind, version=2, robot='microduck')
        if kind == 'training':
            write(folder/'training.json', DEFAULTS)
            readme(folder, example or 'training', key)
            if example:
                if example == 'locomotion':
                    spec['profile'] = example
                    example = 'joints'
                spec['example'] = example
                if example == 'joints':
                    spec['algorithm'] = 'ppo'
                if example == 'ppo':
                    spec['algorithm'] = algorithm or 'ppo'
                    spec['model'] = model or 'compact'
                    goal = TEMPLATE/'examples/goal'
                    shutil.copyfile(goal/'io.yaml', folder/'io.yaml')
                    actor = (goal/'model.py').read_text()
                    if spec['model'] == 'wide':
                        layers = (TEMPLATE/'examples/ppo/wide/layers.py.in').read_text()
                        actor, lost = duck.app_io.keep_user_code(actor, layers)
                        if lost:
                            raise ValueError('goal モデルの layers 区画がありません')
                        actor = actor.replace('HIDDEN = 8\n', '')
                        steering = 'TURN*out[:, 1]'
                        if actor.count(steering) != 1:
                            raise ValueError('goal モデルの旋回指令を確認してください')
                        actor = actor.replace(steering, 'TURN*torch.tanh(2.0*feature[:, 1] + 0.25*out[:, 1])')
                    (folder/'model.py').write_text(actor)
                    # MuJoCo by default: it needs no NVIDIA licence (Isaac is the opt-in, --engine isaac with ACCEPT_EULA=Y).
                    # 64 ducks on the CPU take about 4 s per iteration (measured: 4 iterations 16-19 s).
                    write(folder/'training.json', dict(DEFAULTS, engine='mujoco', parallel=64, iterations=50))
                for path in (TEMPLATE/'examples'/example).iterdir():
                    if path.is_file():
                        shutil.copyfile(path, folder/path.name)
                if spec.get('profile') == 'locomotion':
                    for path in (TEMPLATE/'examples/locomotion').iterdir():
                        if path.is_file():
                            shutil.copyfile(path, folder/path.name)
                if example == 'ppo':
                    duck.generate_training(folder)
                if example == 'ppo':
                    word = {'ppo': 'PPO', 'sac': 'SAC', 'bc': 'BC（教師データの模倣）'}[spec['algorithm']]
                    steps = [f'{word} で目標追従を学習するプロジェクトを作りました。ファイルの説明と手順は {folder}/README.md にあります。',
                             '目標の出し方と成功の条件は task.py、報酬は reward.py、モデルは model.py、設定は training.json'
                             '（engine mujoco、parallel 64、iterations 50）です。',
                             *(['学習の前に、教師データ demonstrations.npz（float32 の x[N,5], y[N,4]）をこのフォルダに置いてください。']
                               if algorithm == 'bc' else []),
                             f'学習: duck train {key}  （MuJoCo。CPU 64 匹で 1 反復およそ 4 秒）',
                             f'短い動作確認だけなら: duck train {key} --iterations 4  （学習結果がこの名前で保存されます。'
                             f'やり直すときは duck project delete {key} --results）',
                             f'Isaac Lab で学習するとき（NVIDIA の使用条件に同意した場合だけ）: ACCEPT_EULA=Y duck train {key} --engine isaac']
                elif spec.get('profile') == 'locomotion':
                    steps = ['立位から速度追従を学ぶ全身 PPO（65 入力、15 関節）です。',
                             f'学習: duck train {key}', f'再生: duck sim {key} --speed .10 --seconds 8']
                elif example == 'joints':
                    steps = ['PPO で座位から 15 関節の目標角を学習します。SIM と実機用ノードで同じ ONNX を使います。model.py、reward.py、train.py を編集できます。',
                             f'学習: duck train {key}', f'再実行: duck sim {key} --stage walk']
                else:
                    steps = ['目標点まで歩くサンプル一式（交差エントロピー法）を作りました。そのまま学習できます。'
                             f'ファイルの説明と手順は {folder}/README.md にあります。',
                             'モデルは model.py（PyTorch）、課題・報酬・学習の方法は train.py、設定は training.json です。',
                             f'学習: duck train {key}']
            else:
                (folder/'io.yaml').write_text(duck.io_template(True))
                steps = [f'1. {folder}/io.yaml で信号を選び、model.inputs と model.outputs を書く',
                         f'2. duck project generate {key}  （model.py と train.py のひな形ができます）',
                         f'3. モデルと報酬を書いて duck train {key}']
        elif source:
            duck.export_app(RESULTS/source, folder, io_path)
            spec.update(template='inference', middleware='lwrcl', training=source)
            readme(folder, 'inference', key)
            steps = [f'自分のコードを書く場所: {folder}/app.hpp（USER CODE の区画）',
                     f'SIM: duck sim {key} --x 1.0 --y 0.5', f'機体: duck project deploy {key} USER@HOST']
        else:
            (folder/'io.yaml').write_text(duck.io_template(False))
            shutil.copyfile(TEMPLATE/'CMakeLists.txt', folder/'CMakeLists.txt')
            spec.update(template='bridge', middleware='lwrcl')
            readme(folder, 'app', key)
            steps = [f'1. {folder}/io.yaml で使う信号を選ぶ',
                     f'2. duck project generate {key}  （app.hpp のひな形と通信のコードができます）',
                     f'3. app.hpp に自分のコードを書いて duck sim {key}']
        write(folder/'project.json', spec)
    except BaseException:
        shutil.rmtree(folder)
        raise
    print(folder)
    print('\n'.join(steps))


def regenerate(key, kind, source, io_path):
    """duck project new on an existing project: generated parts are replaced, user code and io.yaml stay."""
    spec = spec_of(key)
    if spec['type'] != kind:
        sys.exit(f'{key} はすでにあり、' + ('学習用プロジェクト' if spec['type'] == 'training' else 'アプリ') + 'です')
    if spec.get('example') == 'joints':
        return generate(key)
    trained = spec.get('training')
    if bool(source) != bool(trained):
        sys.exit(f'{key} はすでにあり、' + (f'{trained} から作った推論アプリです。--from {trained} を付けてください'
                                              if trained else '学習済みモデルのないプロジェクトです。--from は付けられません'))
    print(f'{key} は作成済みです。自動生成部分だけを作り直します。USER CODE BEGIN から USER CODE END までの間と io.yaml は残します。')
    folder = folder_of(key)
    readme(folder, 'inference' if source else (spec.get('example') or kind), key)
    if source:
        own = folder/'io.yaml'
        io().check_cmake(folder, f'duck project new {key} --from {source}', out=warn)
        io().export_app(RESULTS/source, folder, io_path or (own if own.is_file() else None))
        if source != trained:
            write(folder/'project.json', dict(spec, training=source))
        return
    if kind == 'training':
        _, model = io().parse(folder/'io.yaml')
        if not model or not (model['inputs'] and model['outputs']):
            print(f'io.yaml の model がまだ空です。書いてから duck project generate {key} を実行してください。')
            return
    generate(key)


def generate(key):
    spec, folder = spec_of(key), folder_of(key)
    if not spec:
        sys.exit(f'{key}: io.yaml から作るプロジェクトではありません（duck project new NAME --training か --bridge で作ったものだけ）')
    if spec.get('example') == 'joints':
        print('関節の学習では model.py、reward.py、train.py を直接編集します。再生成は不要です。')
        return
    duck = io()
    if spec['type'] == 'training':
        changed = duck.generate_training(folder)
        if spec.get('example') == 'ppo':
            for name in ('task.py', 'reward.py'):
                if not (folder/name).exists():
                    shutil.copyfile(TEMPLATE/'examples/ppo'/name, folder/name)
                    changed.append(name)
        _, model = duck.require_model(folder/'io.yaml')
        for prefix, group in (('x', 'inputs'), ('y', 'outputs')):
            for i, field in enumerate(model[group]):
                print(f'  {prefix}[{i}] {field.text}')
        print('更新: ' + ' '.join(changed) if changed else '変更はありません。')
        print('USER CODE BEGIN から USER CODE END までの間（自分のコード）は、そのまま残しています。')
        hooks = 'task.py に課題、reward.py' if spec.get('example') == 'ppo' else 'train.py'
        print(f'次の手順: {folder}/model.py にモデル（PyTorch）、{hooks} に報酬を書く → duck train {key}')
        return
    duck.check_cmake(folder, 'duck project generate', out=warn)
    info = duck.generate_app(folder)
    print('更新: ' + ' '.join(info['changed']) if info['changed'] else '変更はありません。')
    print('USER CODE BEGIN から USER CODE END までの間（自分のコード）は、そのまま残しています。')
    for timer, ms in info['timers'].items():
        print(f'  タイマー {timer}()  {ms:g} ms ごと')
    print(f'次の手順: {folder}/app.hpp の USER CODE 区画に自分のコードを書く → duck sim {key}')


def migrate(key, replace=False, dry_run=False):
    spec = spec_of(key)
    if not spec:
        sys.exit(f'{key}: duck project migrate は io.yaml から作ったアプリ用です')
    if spec['type'] != 'app':
        sys.exit(f'{key} は学習用プロジェクトです。更新するひな形（CMakeLists.txt）はアプリにだけあります')
    if not io().migrate_cmake(folder_of(key), replace=replace, dry_run=dry_run) and not dry_run:
        sys.exit(1)
    if not io().app_io.migrate_trigger(folder_of(key), io().generate_app, 'duck', dry_run=dry_run) and not dry_run:
        sys.exit(1)


def check_generated(key, command):
    folder, duck = folder_of(key), io()
    duck.check_cmake(folder, command, out=warn)
    try:
        info = duck.generate_app(folder, check=True)
    except FileNotFoundError:
        sys.exit(f'io.yaml がありません: {folder}')
    if info['timer_only_template']:
        warn(f'メモ: {key} は以前のひな形で、モデルをタイマーだけで呼びます（このままビルドできます）。'
             f'{info["model"]["trigger"]} の受信で呼ぶ今のひな形にするには duck project migrate {key}（自分のコードは残ります）')
    if info['model']:
        duck.verify_app(folder)
    return info


DELETE_HELP = ('プロジェクトを消します（確認あり）。学習用プロジェクトはフォルダと学習結果、検証記録（results/evaluation）、アプリはフォルダ、ビルドしたプログラム（--backend native のビルド dev-env/artifacts/bin/native/duck/NAME を含む）と、そのビルドの途中のファイル（dev-env/artifacts/cmake）を消します。SIM の記録とログは残します。'
               '--results は学習結果だけを消し、同じ名前で duck train をやり直せるようにします。'
               'SIM や機体に常駐登録しているアプリは、先に duck project remove で登録を消してください。'
               '学習結果から作った推論アプリは、学習結果を消してもそのまま動きます（モデルはアプリの中にあります）')


def robot_registrations(key):
    """Robots this PC deployed the app to (duck project deploy NAME USER@HOST keeps a port file per robot)."""
    import duck_peers
    targets = set()
    for file in (WORK/'settings/duck-targets', WORK/'settings/duck-ssh-target'):
        if file.is_file():
            targets |= {line.strip() for line in file.read_text().splitlines() if line.strip()}
    return sorted(t for t in targets if duck_peers.endpoint(t, key).exists())


def delete(key, results_only, parser):
    spec = spec_of(key)
    if not spec:
        if taken(key) or (RESULTS/key).exists():
            parser.error(f'{key} は以前の形式のプロジェクトなので、duck project delete では消せません。'
                         f'{folder_of(key)} を自分で確かめてから消してください')
        parser.error(f'{key} というプロジェクトはありません。duck project list で名前を確認してください')
    folder = folder_of(key)
    training = spec['type'] == 'training'
    if results_only and not training:
        parser.error(f'{key} はアプリです。--results は学習用プロジェクトだけに使えます')
    held = None
    if training:
        # Held by duck train while it runs. This command keeps it until it returns, so a training run cannot
        # start between the list below, the confirmation and the removal.
        held = (ART/'.duck-train.lock').open('a') if ART.is_dir() else open(os.devnull)
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('duck train が実行中です。終わってからもう一度実行してください')
    else:
        import duck_sim_units
        if key in duck_sim_units.registered():
            parser.error(f'{key} は PC の SIM に常駐登録されています。先に duck project remove {key} --sim を実行してください')
        robots = robot_registrations(key)
        if robots:
            parser.error(f'{key} は機体 {"、".join(robots)} に登録されています。先に duck project remove {key} USER@HOST'
                         'で機体から消してください（機体に届かないまま消すと、機体にアプリが残ります）')
    # Training results belong to the training project of that name only, never to an app called the same.
    targets = (sorted(p for p in [RESULTS/key, *RESULTS.glob(f'{key}.failed-*')] if p.exists() or p.is_symlink())
               if training else [])
    if not results_only:
        targets.insert(0, folder)
        if training:
            evaluation = RESULTS.parent/'evaluation'/key
            if evaluation.exists():
                targets.append(evaluation)
        else:
            import build_caches
            for directory, name in (('bin/yocto/x86_64', f'simapp_{key}'), ('bin/lwrcl/zenoh', f'app_{key}'),
                                    ('bin/duck-nodes', key)):
                parent = build_caches.artifact_dir(ART, directory)
                if parent is not None and ((parent/name).exists() or (parent/name).is_symlink()):
                    targets.append(parent/name)
            # The CMake build folders (artifacts/cmake/KEY/sil-zenoh, yocto-zenoh): their CMakeCache.txt names the program.
            targets += build_caches.cmake_builds(ART, programs={f'simapp_{key}', f'app_{key}', f'bench_{key}'})
            # The Native builds (duck project build --backend native, deploy --backend native): bin/native/duck/KEY.
            targets += [f for f in [build_caches.native_folder(ART, 'duck', key)] if f]
            targets += build_caches.native_cmake_builds(ART, 'duck', [key])
    if not targets:
        print(f'{key} の学習結果はありません。消すものはありません')
        return
    print('次のものを消します。元に戻せません。')
    for path in targets:
        note = '（ビルドの途中のファイル）' if path.parent.parent.name == 'cmake' else ''
        print(f'  {shown_folder(path)}{note}')
    if training and not results_only:
        print('（このプロジェクトから作った推論アプリは消しません。そのまま動きます）')
    try:
        answer = input('消すには Yes と入力してください [デフォルト No] > ')
    except EOFError:
        answer = ''
    if answer.strip() != 'Yes':
        print('中止しました。何も消していません')
        return
    if not training:
        targets = build_caches.checked_targets(ART, targets)
    for path in targets:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    if not results_only and not training:
        build_caches.remove_empty_keys(targets)
    if results_only:
        print(f'学習結果を消しました。duck train {key} で学習し直せます')
    else:
        print(f'{key} を消しました')
    if held is not None:
        held.close()  # releases the training lock


def selected_has_target(folder):
    try:
        return 'target' in io().parse(folder/'io.yaml')[0]
    except (OSError, ValueError):
        return False


def info(key):
    """A summary: kind, folder, chosen signals, timers, model interface and settings. Files stay in the folder."""
    spec, folder = spec_of(key), folder_of(key)
    kind = ('学習用プロジェクト' if spec['type'] == 'training' else
            f'推論アプリ（学習 {spec.get("training")} から作成）' if spec.get('template') == 'inference' else 'アプリ（モデルなし）')
    extra = [f'{field} {spec[field]}' for field in ('example', 'algorithm', 'model') if spec.get(field)]
    print(f'{key}: {kind}' + (f'（{"、".join(extra)}）' if extra else ''))
    print('場所:', folder)
    if spec.get('example') == 'joints':
        print('立位から全身 PPO（locomotion）' if spec.get('profile') else '座位から 15 関節を直接制御', (folder/'training.json').read_text())
        result = RESULTS/key/'manifest.json'
        print(result.read_text() if result.exists() else f'学習: duck train {key}')
        return
    try:
        selected, model, timers = io().app_io.parse_all(folder/'io.yaml', io().ROBOT)
    except FileNotFoundError:
        print('io.yaml: ありません')
    except ValueError as error:
        print(f'io.yaml: 読めません（{error}）')
    else:
        for group, word in (('inputs', '入力'), ('outputs', '出力')):
            names = [f'{name}（{topic}）' for name, (g, topic, _) in selected.items() if g == group]
            print(f'{word}の信号:', '、'.join(names) or 'なし')
        print('タイマー:', '、'.join(f'{name}() {ms:g} ms ごと' for name, ms in timers.items()) or 'なし')
        if model:
            print(f'モデルの入力 x（{len(model["inputs"])} 個）:', ', '.join(f.text for f in model['inputs']))
            print(f'モデルの出力 y（{len(model["outputs"])} 個）:', ', '.join(f.text for f in model['outputs']))
    if (folder/'training.json').is_file():
        print('training.json:', ' '.join((folder/'training.json').read_text().split()))
    if (folder/'model.json').is_file():
        record = json.loads((folder/'model.json').read_text())
        print(f'モデル: 学習 {record.get("training")}、重み {record.get("parameters")} 個、'
              f'C と PyTorch の最大差 {record.get("pytorch_c_max_difference", 0):.2g}')
    print(f'ファイルの中身は {folder} で確かめてください（io.yaml、README.md など）')
    if spec['type'] == 'app':
        print(f'次の手順: duck sim {key}' + (' --x 1.0 --y 0.5' if selected_has_target(folder) else ''))
    if spec['type'] == 'training':
        manifest = RESULTS/key/'manifest.json'
        failed = sorted(RESULTS.glob(f'{key}.failed-*'))
        print('学習結果:', RESULTS/key if manifest.is_file() else
              f'まだありません（duck train {key}）' if not failed else
              f'使えるものはありません。前回の学習 {failed[-1]} は training.json の pass（合格基準）を満たしませんでした'
              f'（train.py か training.json を直して duck train {key}）')
        if manifest.is_file():
            data = json.loads(manifest.read_text())
            for field in ('engine', 'device', 'gpu', 'parallel', 'seed', 'train_seconds', 'throughput',
                          'evaluation'):
                print(f'  {field}: {json.dumps(data.get(field), ensure_ascii=False)}')
            print(f'次の手順: duck project new APP --from {key}')


# ------------------------------------------------------------------ training

def nvidia_docker():
    """True when Docker can give containers an NVIDIA GPU (the check of dev-env/scripts/workspace)."""
    try:
        devices = subprocess.run(['docker', 'info', '--format', '{{json .DiscoveredDevices}}'],
                                 capture_output=True, text=True, timeout=20).stdout
        runtimes = subprocess.run(['docker', 'info', '--format',
                                   '{{range $name, $runtime := .Runtimes}}{{$name}}{{println}}{{end}}'],
                                  capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return 'nvidia.com/gpu=' in devices or 'nvidia' in runtimes.split()


def host_dev():
    """dev-env as the Docker daemon sees it (the desktop container passes it in ROBOT_HOST_WORKSPACE)."""
    return Path(os.environ.get('ROBOT_HOST_WORKSPACE') or DEV) if INSIDE or DEV == Path('/robo-dev-env/dev-env') else DEV


def inside(path):
    """The same path in a container of this Compose project."""
    for here, there in ((WORK, '/robo-dev-env/workspace'), (DEV, '/robo-dev-env/dev-env')):
        if Path(path).is_relative_to(here):
            return f'{there}/{Path(path).relative_to(here)}'
    raise ValueError(f'{path} は workspace/ か dev-env/ の下に置いてください')


# The CUDA driver's JIT cache. Warp caches PTX, which the driver compiles for the GPU at every process start
# (about 5.5 s per duck train); under HOME=/tmp of a --rm container its own cache was thrown away each time.
# The driver keys the entries by driver version and GPU itself.
CUDA_CACHE = ('CUDA_CACHE_PATH=/robo-dev-env/dev-env/artifacts/microduck-training-cache/cuda',
              'CUDA_CACHE_MAXSIZE=1073741824')


# Load this pure Python wheel only for PPO. The stock mjlab environment keeps its own RSL-RL.
PPO_WHEEL = ART/'microduck-training-cache/rsl_rl_lib-3.0.1-py3-none-any.whl'
PPO_HASH = '89ac8b1792cf542b4ade9487b4fd44d6b42112a852fa59c903704b180ae08adc'


def prepare_ppo():
    if not PPO_WHEEL.is_file():
        PPO_WHEEL.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=PPO_WHEEL.parent) as tmp:
            host = host_dev()/Path(tmp).relative_to(DEV)
            call('docker', 'run', '--rm', '--pull', 'never', '--user', f'{os.getuid()}:{os.getgid()}',
                 '-v', f'{host}:/wheel', '--entrypoint', '/opt/uv/bin/pip', IMAGE,
                 'download', '--disable-pip-version-check', '--no-cache-dir', '--dest', '/wheel', '--no-deps',
                 '--only-binary=:all:', 'rsl-rl-lib==3.0.1')
            downloaded = Path(tmp)/PPO_WHEEL.name
            if hashlib.sha256(downloaded.read_bytes()).hexdigest() != PPO_HASH:
                raise ValueError('RSL-RL wheel SHA-256 mismatch')
            downloaded.replace(PPO_WHEEL)
    if hashlib.sha256(PPO_WHEEL.read_bytes()).hexdigest() != PPO_HASH:
        raise ValueError(f'{PPO_WHEEL}: RSL-RL wheel SHA-256 mismatch')


# Isaac Sim 5.1 の Python 3.11 用。標準イメージは変更せず、検証した CPU 版だけをマウントする。
ISAAC_ORT = Path('artifacts/microduck-training-cache/ort-1.24.4-cp311')
ORT_URL = ('https://files.pythonhosted.org/packages/d5/b6/7a4df417cdd01e8f067a509e123ac8b31af450a719fa7ed81787dd6057ec/'
           'onnxruntime-1.24.4-cp311-cp311-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl')
ORT_SHA = 'e54ad52e61d2d4618dcff8fa1480ac66b24ee2eab73331322db1049f11ccf330'


def prepare_isaac_ort():
    import urllib.request
    import zipfile
    target = DEV/ISAAC_ORT
    if (target/'onnxruntime/__init__.py').is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        wheel = Path(tmp)/'runtime.whl'
        with urllib.request.urlopen(ORT_URL, timeout=90) as response, wheel.open('wb') as stream:
            shutil.copyfileobj(response, stream)
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != ORT_SHA:
            raise ValueError('ONNX Runtime wheel SHA-256 mismatch')
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(Path(tmp)/'runtime')
        try:
            (Path(tmp)/'runtime').rename(target)
        except OSError:
            if not (target/'onnxruntime/__init__.py').is_file():
                raise


def train_command(key, output, settings, gpu):
    dev = host_dev()
    host_work = Path(os.environ.get('ROBOT_USER_WORKSPACE') or dev.parent/'workspace')
    options = [v for k in SETTINGS for v in ('--' + k, str(settings[k]))]
    joints = settings.get('example') == 'joints'
    folder = RESULTS/key if settings.get('replay') else folder_of(key)
    script = 'joint_train.py' if joints else ('isaac_train.py' if settings['engine'] == 'isaac' else 'duck_learning.py')
    if settings.get('replay'):
        options += ['--replay', settings['replay'], '--seconds', str(settings['seconds']), '--speed', str(settings['speed'])]
        if settings.get('profile') == 'locomotion':
            if settings.get('hold_heading'):
                options.append('--hold-heading')
            options += ['--lateral', str(settings['lateral']), '--yaw-rate', str(settings['yaw_rate'])]
        if settings.get('capture_camera') or os.environ.get('DUCK_CAPTURE_CAMERA') == '1':
            options.append('--capture-camera')
    elif joints:
        options += ['--iterations', str(settings['iterations'])]
    elif 'iterations' in settings:
        options += ['--algorithm', settings.get('algorithm', 'ppo'), '--iterations', str(settings['iterations'])]
    if settings['engine'] == 'isaac':
        host = Path(os.environ.get('ROBOT_HOST_WORKSPACE') or dev)
        return [str(DEV/'scripts/workspace'), 'run', '--rm', '-T', '--no-deps', '--pull', 'never',
                '--name', f'robot-dev-duck-train-{key}-{os.getpid()}',
                '-v', f'{host.parent}/sdk:/sdk:ro',
                *(['-v', f'{host/ISAAC_ORT}:/duck-ort:ro'] if joints and settings.get('algorithm') == 'ppo' else []),
                *([] if joints else ['-v', f'{host}/vendor/microduck-policies:/robo-dev-env/dev-env/vendor/microduck-policies:ro']),
                '-v', f'{host_work}/{folder.relative_to(WORK)}:{inside(folder)}:ro',
                '-v', f'{host_work}/{output.parent.relative_to(WORK)}:/result',
                'isaac', './isaaclab.sh', '-p', f'/sdk/sim/learning/microduck/{script}',
                inside(folder), '--output', '/result/output',
                *options]
    cmd = ['docker', 'run', '--rm', '--name', f'robot-dev-duck-train-{key}-{os.getpid()}', '--pull', 'never',
           '--user', f'{os.getuid()}:{os.getgid()}', '--shm-size', '1g',
           '-e', 'HOME=/tmp', '-e', 'PYTHONDONTWRITEBYTECODE=1', '-e', 'PYTHONUNBUFFERED=1',
           '-e', 'WARP_CACHE_PATH=/robo-dev-env/dev-env/artifacts/microduck-training-cache/warp',
           *(v for item in CUDA_CACHE for v in ('-e', item)),
           '-v', f'{dev}:/robo-dev-env/dev-env', '-v', f'{dev.parent}/sdk:/sdk',
           '-v', f'{host_work}:/robo-dev-env/workspace', '-w', '/robo-dev-env/dev-env']
    if not joints and 'iterations' in settings and settings.get('algorithm', 'ppo') == 'ppo':
        cmd += ['-e', 'PYTHONPATH=' + inside(PPO_WHEEL)]
    if gpu:
        cmd += ['--gpus', 'all']
    # The venv's Python directly: the image's NVIDIA entrypoint only prints a banner and the licence text
    # (and, with --device cpu, a "driver not detected" warning) before every training.
    return cmd + ['--entrypoint', f'/robo-dev-env/dev-env/{VENV}', IMAGE,
                  '-B', f'/sdk/sim/learning/microduck/{script}',
                  inside(folder), '--output', inside(output),
                  *options]


def check_criteria(value):
    """The pass section of training.json (same form as S1's)."""
    if not isinstance(value, dict) or not value or set(value) - {'min', 'max'} or any(
            not isinstance(group, dict) or not group or any(
                isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(bound)
                for bound in group.values()) for group in value.values()):
        return ('training.json の pass は {"min": {"成績の名前": 下限}, "max": {"成績の名前": 上限}} の形で書きます'
                '（例 {"min": {"success_rate": 0.9}}。成績の名前は evaluate() が返す dict のキー）')
    return None


def judge(evaluation, criteria):
    if not isinstance(evaluation, dict):
        return ['evaluate(model, run) が成績の dict を返していません（train.py の evaluate を書いてください）']
    failed = []
    for group, word, ok in (('min', '以上', lambda v, b: v >= b), ('max', '以下', lambda v, b: v <= b)):
        for field, bound in criteria.get(group, {}).items():
            value = evaluation.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                failed.append(f'{field}: evaluate() の結果に数値の {field} がありません（ある成績: '
                              + ('、'.join(evaluation) or 'なし') + '）')
            elif not ok(value, bound):
                failed.append(f'{field} = {value:g}（合格は {bound:g} {word}）')
    return failed


def settings_of(key, args, parser):
    path = folder_of(key)/'training.json'
    try:
        config = json.loads(path.read_text())
    except FileNotFoundError:
        parser.error(f'{path} がありません')
    except json.JSONDecodeError as error:
        parser.error(f'{path} を JSON として読めません（{error}）')
    spec = spec_of(key) or {}
    ppo = spec.get('example') == 'ppo'
    joints = spec.get('example') == 'joints'
    if joints and isinstance(config, dict) and set(config).intersection(OPTIONAL):
        parser.error('関節学習は pass と randomize に対応していません')
    if (ppo or joints) and isinstance(config, dict):
        iterations = config.pop('iterations', 50)
        if getattr(args, 'iterations', None) is not None:
            iterations = args.iterations
        if type(iterations) is not int or iterations < 1:
            parser.error('iterations は 1 以上の整数を指定してください')
    elif getattr(args, 'iterations', None) is not None:
        parser.error('--iterations は --algorithm ppo/sac/bc または --example joints 用です')
    if not isinstance(config, dict) or not config.keys() <= {*DEFAULTS, *OPTIONAL}:
        parser.error('training.json に書けるのは ' + '、'.join((*DEFAULTS, *OPTIONAL)) + ' です')
    criteria = config.pop('pass', None)
    config.pop('randomize', None)  # read and checked by the training runtime itself
    if criteria is not None and check_criteria(criteria):
        parser.error(check_criteria(criteria))
    config = {**DEFAULTS, **config}
    saved = cfg.read('duck')
    for field in SETTINGS:
        config[field] = saved.get('train.' + field, config[field])
        if getattr(args, field, None) is not None:
            config[field] = getattr(args, field)
    if (config['engine'] not in ENGINES or type(config['seed']) is not int or config['seed'] < 0
            or type(config['parallel']) is not int or not PARALLEL[0] <= config['parallel'] <= PARALLEL[1]
            or config['device'] not in DEVICES):
        parser.error(f'engine は {" か ".join(ENGINES)}、seed は 0 以上、parallel は {PARALLEL[0]}〜{PARALLEL[1]} の整数、'
                     f'device は {" か ".join(DEVICES)} にしてください')
    if joints:
        if config['engine'] == 'surrogate' or config['parallel'] < 2:
            parser.error('関節学習は mujoco または isaac、parallel は 2 以上を指定してください')
        if config['engine'] == 'mujoco':
            if config['device'] == 'gpu':
                parser.error('関節学習の MuJoCo は --device cpu を使用してください')
            config['device'] = 'cpu'
        config.update(example='joints', algorithm=spec.get('algorithm', 'joints'), iterations=iterations)
    if ppo:
        if config['engine'] not in ('isaac', 'mujoco'):
            parser.error('目標追従の学習は --engine isaac または --engine mujoco を指定してください')
        config['algorithm'] = spec.get('algorithm', 'ppo')
        if config['algorithm'] not in ('ppo', 'sac', 'bc'):
            parser.error('project.json の algorithm は ppo, sac, bc のいずれかです')
        if config['algorithm'] == 'bc' and not (folder_of(key)/'demonstrations.npz').is_file():
            parser.error(f"BC には {folder_of(key)/'demonstrations.npz'} が必要です")
        config['iterations'] = iterations
    return config, criteria


def require_unused(run, key, parser):
    if run.exists() or run.is_symlink():
        if (spec_of(key) or {}).get('example') == 'joints':
            parser.error(f'{run} は作成済みです。duck sim {key} で再実行するか、別名で学習してください')
        parser.error(f'学習結果 {run} がすでにあります。duck project new APP --from {key} で使うか、'
                     f'学習し直すなら duck project delete {key} --results で学習結果を消してから実行してください')


@contextmanager
def training_output(final, parser):
    # Publish only a validated result. A killed container cannot clean its own partial files.
    with (ART/'.duck-train.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('ほかの duck train が実行中です。終わるのを待っています…', file=sys.stderr, flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        require_unused(final, final.name, parser)
        with tempfile.TemporaryDirectory(dir=final.parent, prefix=f'.{final.name}-') as staging:
            run = Path(staging)/'output'
            yield run
            run.rename(final)


def train(key, args, parser, replay=False):
    spec = spec_of(key)
    if spec['type'] != 'training':
        parser.error(f'{key} はアプリです。学習するのは duck project new NAME --training で作ったプロジェクトです')
    folder, final = folder_of(key), RESULTS/key
    joints = spec.get('example') == 'joints'
    if replay:
        if not (final/'manifest.json').is_file():
            parser.error(f'先に duck train {key} を実行してください')
        if not 1.1 <= args.seconds <= 60:
            parser.error('--seconds は 1.1〜60 秒にしてください')
        if args.hold_heading and (spec.get('profile') != 'locomotion' or args.yaw_rate):
            parser.error('--hold-heading は立位モデルで --yaw-rate が 0 の場合のみ使えます')
        if spec.get('profile') == 'locomotion':
            if not (abs(args.speed) <= .1 and abs(args.lateral) <= .05 and abs(args.yaw_rate) <= .3):
                parser.error('--speed ±0.10、--lateral ±0.05、--yaw-rate ±0.30 の範囲です')
        elif not 0 <= args.speed <= .15 or args.lateral or args.yaw_rate:
            parser.error('--speed は 0〜0.15 m/s にしてください')
        saved = json.loads((final/'manifest.json').read_text())
        engine = args.engine or saved['engine']
        settings = dict(engine=engine, seed=saved['seed'], parallel=1, example='joints',
                        profile=spec.get('profile'), hold_heading=args.hold_heading, lateral=args.lateral, yaw_rate=args.yaw_rate,
                        algorithm=saved.get('algorithm', 'joints'), speed=args.speed,
                        device='cpu' if engine == 'mujoco' or saved['device'] == 'cpu' else 'auto', replay=args.stage,
                        seconds=args.seconds, capture_camera=args.capture_camera)
        criteria = None
        final = RESULTS.parent/'sessions'/key/datetime.now().strftime('joints-%Y%m%d-%H%M%S-%f')
    else:
        settings, criteria = settings_of(key, args, parser)
    if joints:
        if not replay and any(not (folder/file).is_file() for file in ('model.py', 'train.py', 'reward.py')):
            parser.error('関節学習には model.py、train.py、reward.py が必要です')
    else:
        if any(not (folder/file).is_file() for file in ('model.py', 'train.py', 'io.yaml')):
            parser.error(f'io.yaml を編集してから duck project generate {key} を実行してください')
        duck = io()
        try:
            duck.check_training(*duck.require_model(folder/'io.yaml'))
        except ValueError as error:
            parser.error(str(error))
    require_unused(final, key, parser)
    import cli_guard
    # The daemon first: an unreachable daemon is not a missing image.
    isaac = settings['engine'] == 'isaac'
    if isaac:
        if os.environ.get('ACCEPT_EULA') != 'Y':
            parser.error('NVIDIA の使用条件を確認し、同意する場合に ACCEPT_EULA=Y を指定してください')
        policy = DEV/'vendor/microduck-policies/velstand.onnx'
        if not joints and (not policy.is_file() or not policy.stat().st_size):
            parser.error('velstand.onnx がありません。先に ./dev-env/scripts/prepare-assets microduck を実行してください')
        if not (ART/'isaac/microduck/microduck.usd').is_file():
            parser.error('先に ACCEPT_EULA=Y ./dev-env/scripts/isaac import-microduck を実行してください')
        cli_guard.docker_ready()
    else:
        cli_guard.docker_ready(IMAGE, f'学習イメージ {IMAGE} がありません。先に duck stock setup を実行してください')
    if not isaac and not (DEV/VENV).exists():
        sys.exit('学習用の Python 環境がありません。先に duck stock setup を実行してください')
    gpu = isaac or (settings['device'] != 'cpu' and nvidia_docker())
    if settings['device'] == 'gpu' and not gpu:
        print('この環境の Docker は NVIDIA GPU を渡せません。CPU で学習します', flush=True)
    final.parent.mkdir(parents=True, exist_ok=True)
    ART.mkdir(parents=True, exist_ok=True)
    with training_output(final, parser) as run:
        if not isaac and not joints and settings.get('algorithm') == 'ppo':
            prepare_ppo()
        if isaac and joints and settings.get('algorithm') == 'ppo':
            prepare_isaac_ort()
        cmd = train_command(key, run, settings, gpu)
        print('再実行:' if replay else '学習:', ' '.join(f'{k}={settings[k]}' for k in SETTINGS), '（GPU を渡す）' if gpu else '', flush=True)
        container = cmd[cmd.index('--name') + 1]
        stop = lambda: subprocess.run(['docker', 'stop', '-t', '5', container], capture_output=True)  # noqa: E731
        # Ctrl-C stops the container quietly; a traceback through the user's train.py or model.py is kept and summarised.
        status = cli_guard.child(cmd, stdin=subprocess.DEVNULL, stop=stop,
                                 user=rf'/microduck/(training|app)/{re.escape(key)}/[^/]+\.py$',
                                 summary='{file} の {line} 行目（自分のコード）でエラーになりました: {error}。'
                                         f'上の Traceback で場所を確かめて直し、もう一度 duck train {key} を実行してください')
        if status == cli_guard.INTERRUPTED:
            stop()
        if status:
            sys.exit(status)
        manifest = json.loads((run/'manifest.json').read_text())
        if joints:
            print('評価:', json.dumps(manifest['evaluation']))
            print(f'記録: {final}/trajectory.csv\nグラフ: {final}/trajectory.svg')
            if (run/'camera.npz').is_file():
                print(f'頭部カメラ: {final}/camera.npz')
            if not replay:
                print(f'次の手順: duck sim {key} --stage walk')
            return
        try:
            error = duck.convert(run)[3]
        except ValueError as problem:
            sys.exit(f'{problem}\nmodel.py を直してから、もう一度 duck train {key} を実行してください。')
        print(f'model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 {error:.2g}）')
        print(f'エンジン {manifest["engine"]}、装置 {manifest["device"]}' + (f'（{manifest["gpu"]}）' if manifest['device'] == 'gpu' else '')
              + f'、学習 {manifest["train_seconds"]} 秒')
        for line in throughput_lines(manifest):
            print(line)
        if manifest.get('evaluation') is not None:
            print('評価:', json.dumps(manifest['evaluation'], ensure_ascii=False))
        if criteria is not None:
            failed = judge(manifest.get('evaluation'), criteria)
            if failed:
                kept = final.with_name(f'{final.name}.failed-{datetime.now():%Y%m%d-%H%M%S}')
                run.rename(kept)
                sys.exit('評価が training.json の pass（合格基準）を満たしませんでした。\n' + ''.join(f'  {line}\n' for line in failed)
                         + f'学習結果は {kept} に移しました。train.py や training.json を直して、もう一度 duck train {key} を実行してください。')
            print('評価は training.json の pass（合格基準）を満たしています。')
    print(f'学習結果: {final}\n次の手順: duck project new APP --from {key}  （APP は新しい名前）')


def throughput_lines(manifest):
    """One line per engine: env-steps/s inside envs.step. The surrogate is not physics, so never one blended rate."""
    lines = []
    for engine, stat in (manifest.get('throughput') or {}).items():
        if not stat.get('env_steps_per_second'):
            continue
        devices = '・'.join(d.upper() for d in stat['devices'])
        counts = '・'.join(str(c) for c in stat['counts'])
        lines.append(f'  {engine}: {stat["env_steps_per_second"]:,} env-steps/s（{devices}、{counts} 匹、'
                     f'{stat["env_steps"]:,} env-steps を {stat["step_seconds"]} 秒）')
    return lines


# ------------------------------------------------------------------ build, SIM, deploy

COMPILER_MESSAGE = re.compile(r'^(?:In file included from )?(/project/[^:\s]+):(\d+)(?::(\d+))?:?\s*(?:(error|fatal error|warning):\s*(.*))?')


def shown_folder(folder):
    """The project folder as the user finds it: workspace/microduck/app/NAME (relative to the repository root)."""
    try:
        return str(Path(folder).relative_to(WORK.parent))
    except ValueError:
        return str(folder)


def compile_project(key, cmd, log=None, verbose=False):
    """Run sdk/build for a project and relay its output with the user's paths.

    The compiler runs in a container that mounts the project at /project, so its messages name
    /project/app.hpp. Those paths become workspace/microduck/app/NAME/app.hpp, and after a failed build one
    Japanese line names the first error (file and line) and where to look.
    log (duck sim): the whole output goes to that file and the terminal shows only the compiler's warnings
    and errors; after a failed build the whole output is shown as without log."""
    folder = shown_folder(folder_of(key))
    first = None
    started = time.monotonic()
    if log:
        import duck_sim_output
        relay, kept = duck_sim_output.build_filter(log, verbose)
    else:
        relay, kept = (lambda line: (sys.stdout.write(line), sys.stdout.flush())), None
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for raw in iter(proc.stdout.readline, b''):
            line = raw.decode(errors='replace')
            match = COMPILER_MESSAGE.match(line)
            if match and match[4] in ('error', 'fatal error') and first is None:
                first = (match[1][len('/project/'):], match[2], (match[5] or '').strip())
            relay(line.replace('/project/', folder + '/'))
        status = proc.wait()
        if log:
            relay.close()
            if status and not verbose:  # a failed build: all of its output, as without log
                sys.stdout.write(f'--- ビルドの出力（全部。{log} にもあります）\n' + ''.join(kept) + '---\n')
                sys.stdout.flush()
            elif not status:
                print(f'ビルドしました（{time.monotonic() - started:.0f} 秒）', flush=True)
    except KeyboardInterrupt:
        # sdk/build stops its container on the same Ctrl-C (its trap); wait for it, then end quietly.
        try:
            proc.wait(timeout=30)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            proc.kill()
        print('\n中断しました', file=sys.stderr, flush=True)
        sys.exit(130)
    if status:
        if first:
            file, line, error = first
            warn(f'ビルドに失敗しました: {folder}/{file} の {line} 行目でコンパイルエラーです（{error}）。'
                 f'上の出力の「error:」の行と、その前後の行で原因を確かめて直してください。'
                 f'自分で書く場所は app.hpp と node.hpp の USER CODE 区画です。自動生成のファイルにエラーが出たときは、'
                 f'io.yaml を見直して duck project generate {key} を実行し直してください')
        else:
            warn(f'ビルドに失敗しました（終了コード {status}）。原因は上の出力にあります（{folder}）')
        sys.exit(status)


def build(key, yocto=False, service=True, log=None, verbose=False):
    """One source, two programs: simapp_KEY (x86_64, SIM) and app_KEY (aarch64 LWRCL Zenoh, robot)."""
    check_generated(key, 'duck project build')
    import cli_guard
    cli_guard.docker_ready()  # an unreachable daemon in Japanese, before the build container
    binary = ('app_' if yocto else 'simapp_') + key
    target = ['yocto', '--backend', 'zenoh'] if yocto else ['sil']
    if log:  # duck sim: after the checks above, which print their own errors
        log.parent.mkdir(parents=True, exist_ok=True)
        if not verbose:
            print(f'{"ビルド" if yocto else "ビルド、SIM、記録"}の細かい出力は {log} に保存します（端末に全部出すには --verbose）',
                  flush=True)
    print(f'ビルド: {binary}（' + ('機体用 aarch64' if yocto else 'SIM 用 x86_64') + '）', flush=True)
    compile_project(key, [SDK/'build', folder_of(key), '--target', *target, '--', '-DDUCK_NAME=' + binary],
                    log, verbose)
    return binary


# The status line (robot_units.status) is also read by tools, so it stays as it is; this explains it.
STATUS_LEGEND = ('見かた: 名前  状態（active 動作中 / inactive 停止 / failed 異常終了）  '
                 '自動起動（enabled する / disabled しない。duck project enable|disable で切り替え）  '
                 'pid=プロセス番号  port=待ち受けポート（- はなし）  revision=配布した回数')
GOAL_RADIUS = 0.25  # m, robotd_session.GoalTrial.ARRIVED: the goal verdict's radius


def sim(key, args, parser):
    spec = spec_of(key)
    if spec['type'] != 'app':
        parser.error(f'学習用プロジェクトです。duck train {key} のあと duck project new APP --from {key} で推論アプリを作ってください')
    goal = None
    if args.x is not None or args.y is not None:
        if 'target' not in io().parse(folder_of(key)/'io.yaml')[0]:
            parser.error('--x と --y は io.yaml で target（/microduck/goal）を選んだアプリだけで使えます')
        goal = (args.x or 0., args.y or 0.)
    seconds = args.seconds if args.seconds is not None else (60. if goal else 10.)
    if not 1 <= seconds <= 3600:
        parser.error('--seconds は 1〜3600 で指定してください')
    if args.until_reached is not None and (not goal or not 0 <= args.until_reached <= 600):
        parser.error('--until-reached は --x と --y と一緒に、0〜600 秒で指定してください')
    saved = cfg.read('duck')
    engine = args.engine or saved.get('sim.engine', 'mujoco')
    backend = 'isaac' if engine == 'isaac' else 'robotd'
    verbose = getattr(args, 'verbose', False)
    log = WORK/'microduck/results/sessions'/key/f'sim-{datetime.now():%Y%m%d-%H%M%S-%f}.log'
    binary = build(key, log=log, verbose=verbose)
    live = saved.get('sim.live', False) if args.live is None else args.live
    os.environ['ROBOTD_NO_VIEW'] = '0' if live else '1'
    command = [str(SDK/'microduck'), 'sil', binary, '--backend', backend, '--steps', str(round(seconds*50))]
    if goal:
        command += ['--goal', repr(goal[0]), repr(goal[1])]
    if args.until_reached is not None:
        command += ['--until-reached', repr(args.until_reached)]
    print(f'duck sim {key}: {engine} SIM + duck_bridge + {binary}（{seconds:g} 秒）'
          + (f'、目標 x={goal[0]:g} y={goal[1]:g} m（odom 座標。出発点が原点）' if goal else '')
          + (f'。目標から {GOAL_RADIUS:g} m 以内に {args.until_reached:g} 秒とどまったら終える' if args.until_reached is not None
             else ''), flush=True)
    node = 'app_' + key.replace('-', '_')
    print(f'ノード名: /sim/{node}（ログの [ ] の中では sim.{node}）。機体では名前空間だけが /duck_機体ID に変わり、'
          f'ノード名 {node} は同じになる設計です（実機ではまだ確かめていません）', flush=True)
    if live:
        print('表示: Lichtblick を KDE のデスクトップ（ブラウザで開いた https://127.0.0.1:6443/ 。'
              '実際の URL は ./dev-env/scripts/run-dev urls）に開きます。KDE を開いていないと画面は出ませんが、記録は続けます。'
              '終わった後は MCAP Navigator（https://127.0.0.1:8081/）で記録を再生できます', flush=True)
    else:
        print('画面は開きません（--live で Lichtblick を開きます）。記録は終了後に MCAP Navigator で再生できます', flush=True)
    import duck_sim_output
    output = duck_sim_output.SimOutput(log, verbose)
    status = 0
    try:
        cfg.simulate('duck', engine, command, interrupt=session_interrupt(), output=output)
    except SystemExit as stop:
        status = stop.code if isinstance(stop.code, int) else 1
        raise
    finally:
        output.close()
        if status and status != 130 and not verbose:
            tail = output.tail()
            warn(f'--- {log} の最後の {len(tail)} 行\n' + '\n'.join(tail) + '\n---')
        if status:
            head = f'duck sim {key}: ' + ('中断しました。' if status == 130 else f'失敗しました（終了コード {status}）。')
            warn(head + (f'記録（MCAP）: {output.mcap}。' if output.mcap else '') + f'全部の出力: {log}')
            sim_result(key, status, output.mcap, log)
    sim_result(key, 0 if output.mcap else 1, output.mcap, log)
    if output.mcap:
        print(f'SIM OK  duck sim {key}: 終わりました。記録（MCAP）: {output.mcap}', flush=True)
    else:
        # No recording: the run did not produce what duck sim promises, so it does not report success.
        sys.exit(f'duck sim {key}: 終わりましたが、記録（MCAP）ができませんでした（出力に記録の場所がありません）。'
                 f'全部の出力 {log} で原因を確かめてください')
    if not verbose:
        print(f'全部の出力: {log}', flush=True)


def sim_result(key, status, mcap, log):
    """DUCK_SIM_RESULT=FILE: the machine-readable result of duck sim for the tools that run it (duck evaluate,
    duck play, duck workflow). They read this JSON instead of the terminal text, which is for people."""
    target = os.environ.get('DUCK_SIM_RESULT')
    if not target:
        return
    recording = Path(mcap).parent if mcap else None
    report = recording.with_suffix('.goal.json') if recording else None
    write(Path(target), dict(version=1, app=key, exit_code=status, mcap=str(mcap) if mcap else None,
                             recording=str(recording) if recording else None,
                             goal_report=str(report) if report and report.is_file() else None, log=str(log)))


def session_interrupt():
    """Ctrl-C during duck sim: SIGINT to the robotd session container (dev-env/scripts/run-dev names it), whose
    run ends like --steps and finishes the MCAP; its CLI stays attached and relays the MCAP path."""
    name = os.environ.get('ROBOTD_SESSION') or 'robot-dev-robotd-session'
    return lambda: subprocess.run(['docker', 'kill', '--signal', 'INT', name], capture_output=True, timeout=20)


def deploy_sim(key):
    import duck_sim_units
    check_generated(key, 'duck project deploy --sim')
    import cli_guard
    cli_guard.docker_ready()
    binary = 'simapp_' + key
    print(f'ビルド: {binary}（SIM 用 x86_64）', flush=True)
    compile_project(key, [SDK/'build', folder_of(key), '--target', 'sil', '--', '-DDUCK_NAME=' + binary])
    return duck_sim_units.operation('deploy', key)


def bundle(key):
    """The aarch64 node with its runtime libraries, in duck_bridge's bundle format."""
    import duck_bridge
    binary = build(key, yocto=True)
    out = ART/'bin/duck-nodes'/key
    call('docker', 'run', '--rm', '--pull', 'never', '--user', f'{os.getuid()}:{os.getgid()}',
         '-v', f'{duck_bridge.host_path(ART)}:/artifacts', '-v', f'{duck_bridge.host_path(SDK)}:/sdk:ro',
         'robot-dev-lwrcl-cross:local', 'bash', '/sdk/tools/duck-bridge-bundle',
         f'/artifacts/bin/lwrcl/zenoh/{binary}', f'/artifacts/bin/duck-nodes/{key}', '2.41', binary)
    return out, binary


def node_tar(folder, binary):
    import io as stdio
    import tarfile
    data = stdio.BytesIO()
    names = ['GLIBC', 'SHA256SUMS', f'bin/{binary}', *(f'lib/{p.name}' for p in sorted((folder/'lib').iterdir()))]
    for entry in names:
        path = folder/entry
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+/-]*', entry):
            raise ValueError(f'Invalid bundle file: {path}')
    program = (folder/'bin'/binary).read_bytes()
    if program[:6] != b'\x7fELF\x02\x01' or program[18:20] != b'\xb7\x00':
        raise ValueError('Expected an AArch64 program')
    with tarfile.open(fileobj=data, mode='w', format=tarfile.PAX_FORMAT) as tar:
        for entry in names:
            info = tar.gettarinfo(str(folder/entry), arcname=entry)
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            info.mtime = 0
            with open(folder/entry, 'rb') as f:
                tar.addfile(info, f)
    return data.getvalue()


def node_script():
    return (SDK/'tools/duck-node-unit').read_text().replace('# INSERT_PEER', (SDK/'tools/duck-peer').read_text())


def robot(key, action, target, args, parser):
    """duck project ACTION APP [USER@HOST] for an io.yaml app: the node unit next to duck_bridge."""
    import duck_bridge
    import duck_peers
    ssh = duck_bridge.ssh_command(target, parser)
    script = node_script()
    if action != 'deploy':
        option = str(getattr(args, 'lines', 100)) if action == 'logs' else ('now' if getattr(args, 'now', False) else '-')
        subprocess.run([*ssh, shlex.join(['sh', '-c', script, 'duck-node', action, key, option])], check=True)
        if action == 'remove':
            duck_peers.endpoint(target, key).unlink(missing_ok=True)
        return
    if getattr(args, 'native', None):
        built = subprocess.run(args.native, stdout=subprocess.PIPE, text=True)
        if built.returncode:
            sys.stdout.write(built.stdout)
            import cli_guard
            sys.exit(cli_guard.build_failed(key, '機体用 Native', built.returncode) + '。機体には何も送っていません')
        folder = Path(built.stdout.splitlines()[-1])
        import build_caches
        build_caches.hold(folder)  # a later Native build of this app keeps this folder until the deploy ends
        binary = 'app_' + key
        if not (folder/'lib/onboard_relay').is_file() or not (folder/'bin'/binary).is_file():
            raise ValueError('Native の配布用アプリまたは中継プログラムがありません')
    else:
        folder, binary = bundle(key)
    # duck_bridge first: installed when missing, updated when the robot's differs from this PC's bundle.
    # The bridge's command mode is part of what must match (--remote-commands, see duck bridge).
    mode = duck_bridge.commands_mode(args)
    local = (duck_bridge.build_robot(False)/'SHA256SUMS').read_text() + ('# commands=network\n' if mode == 'network' else '')
    installed = subprocess.run([*ssh, shlex.join(['sh', '-c', script, 'duck-node', 'bridge-sum', key])],
                               capture_output=True, text=True, check=True).stdout
    if installed != local:
        print('duck_bridge を' + ('更新' if installed else 'インストール') + 'します（アプリはブリッジのトピックだけを使うため）', flush=True)
        duck_bridge.robot(argparse.Namespace(action='deploy', rebuild=False, lines=100,
                                             remote_commands=mode == 'network'), target, parser)
    else:
        print('duck_bridge は最新です', flush=True)
    payload = node_tar(folder, binary)
    digest = hashlib.sha256(payload).hexdigest()
    print('deploy', binary, 'SHA256=' + digest, f'({len(payload)//1024} KiB)', flush=True)
    address, port, previous = duck_peers.reserve(target, key, False)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        subprocess.run([*ssh, shlex.join(['sh', '-c', script, 'duck-node', 'deploy', key, digest, str(port)])],
                       input=payload, check=True)
    except subprocess.CalledProcessError:
        if previous:
            duck_peers.write(address, previous.splitlines()[0], target)
        else:
            address.unlink(missing_ok=True)
        raise
    except BaseException:  # interrupted: the robot may have finished installing it
        duck_bridge.settle_port(ssh, f'microduck-node-{key}.service', address, port, previous, target)
        raise


# ------------------------------------------------------------------ command line

def train_options(parser):
    parser.add_argument('--iterations', type=int, help='学習の反復回数')
    parser.add_argument('--engine', choices=ENGINES,
                        help='isaac: Isaac Lab の PhysX / mujoco: MuJoCo の 2 足の物理と純正の歩行ポリシー / surrogate: robotd SIM に合わせた近似モデル')
    parser.add_argument('--device', choices=DEVICES, help='計算に使う装置。gpu は NVIDIA GPU（使えない環境では自動で CPU）')
    parser.add_argument('--parallel', type=int, help='同時に歩かせるダックの数（run.envs()）')
    parser.add_argument('--seed', type=int, help='乱数の初期値')


def route(argv, resolve_target):
    """Handle argv when it names a project of this module (or creates one). Else PASS."""
    if not argv:
        return PASS
    if argv[0] == 'project' and len(argv) > 1:
        return project(argv[1:], resolve_target)
    if argv[0] == 'train' and len(argv) > 1 and spec_of(argv[1]):
        parser = argparse.ArgumentParser(prog='duck train', description='io.yaml から作った学習用プロジェクトを学習します')
        parser.add_argument('name', type=name)
        train_options(parser)
        args = parser.parse_args(argv[1:])
        return train(args.name, args, parser)
    if argv[0] == 'sim' and len(argv) > 1 and spec_of(argv[1]):
        if spec_of(argv[1]).get('example') == 'joints':
            parser = argparse.ArgumentParser(prog='duck sim', description='関節モデルを SIM で再実行します')
            parser.add_argument('name', type=name)
            parser.add_argument('--stage', choices=['zero', 'rise', 'balance', 'steps', 'stride', 'walk'], default='walk')
            parser.add_argument('--speed', type=float, default=.1 if spec_of(argv[1]).get('profile') == 'locomotion' else .05,
                                help='前進速度 m/s（立位の既定 0.10、座位は 0.05）')
            parser.add_argument('--hold-heading', action='store_true', help='IMU の初期方位を保つよう旋回指令を補正する')
            parser.add_argument('--lateral', type=float, default=0., help='locomotion の左向き速度 m/s')
            parser.add_argument('--yaw-rate', type=float, default=0., help='locomotion の左旋回速度 rad/s')
            parser.add_argument('--seconds', type=float, default=8. if spec_of(argv[1]).get('profile') == 'locomotion' else 4.6)
            parser.add_argument('--capture-camera', action='store_true',
                                help='頭部カメラの RGB 画像（160×90、10 Hz）、撮影時刻、姿勢を camera.npz に保存します')
            parser.add_argument('--engine', choices=['mujoco', 'isaac'])
            args = parser.parse_args(argv[1:])
            return train(args.name, args, parser, replay=True)
        parser = argparse.ArgumentParser(prog='duck sim', description='SIM + duck_bridge + アプリのノードを動かして MCAP に記録します')
        parser.add_argument('name', type=name)
        parser.add_argument('--x', type=float, help='目標点 X m（odom 座標。robotd SIM では出発点が原点。io.yaml に target があるアプリ）')
        parser.add_argument('--y', type=float, help='目標点 Y m')
        parser.add_argument('--seconds', type=float, help='実行時間 秒（目標ありは 60、なしは 10）')
        parser.add_argument('--until-reached', type=float, nargs='?', const=3.0, metavar='HOLD',
                            help=f'目標から {GOAL_RADIUS:g} m 以内に HOLD 秒（省略時 3）とどまったら、--seconds より前に終える')
        parser.add_argument('--live', action=argparse.BooleanOptionalAction, help='Lichtblick で見る')
        parser.add_argument('--verbose', action='store_true',
                            help='ビルド、SIM、記録、robotd の出力も全部端末に出す（既定はアプリのログと結果だけを出し、'
                                 '全部を workspace/microduck/results/sessions/NAME/sim-日時.log に保存）')
        parser.add_argument('--engine', choices=cfg.ENGINES,
                            help='mujoco（robotd SIM）または isaac（PhysX）。省略時は sim.engine')
        args = parser.parse_args(argv[1:])
        return sim(args.name, args, parser)
    return PASS


def project(argv, resolve_target):
    operation = argv[0]
    if operation == 'export':  # same as s1 project export TRAINING APP [--io FILE]
        parser = argparse.ArgumentParser(prog='duck project export',
                                         description='学習結果から推論アプリを作ります（duck project new APP --from TRAINING と同じ）')
        parser.add_argument('training', type=name, metavar='TRAINING')
        parser.add_argument('app', type=name, metavar='APP')
        parser.add_argument('--io', type=Path, help='推論アプリの io.yaml（model は学習時と同じ）')
        args = parser.parse_args(argv[1:])
        argv = ['new', args.app, '--from', args.training, *(['--io', str(args.io)] if args.io else [])]
        operation = 'new'
    if operation == 'new':
        parser = argparse.ArgumentParser(prog='duck project new', description=NEW_HELP)
        parser.add_argument('name', type=name, metavar='NAME')
        parser.add_argument('--training', action='store_true', help='学習用プロジェクト（io.yaml、model.py、train.py）')
        parser.add_argument('--model', choices=['compact', 'wide'], help='目標追従モデルのひな形。既定は compact')
        parser.add_argument('--algorithm', choices=['ppo', 'sac', 'bc'], help='目標追従の学習手法。--example joints では ppo のみ')
        parser.add_argument('--example', choices=['goal', 'ppo', 'joints', 'locomotion'], help='--training と一緒に: locomotion は立位から速度追従を学習')
        parser.add_argument('--from', dest='source', type=name, help='学習結果から推論アプリを作る')
        parser.add_argument('--io', type=Path, help='--from と一緒に: 推論アプリの io.yaml（model は学習時と同じ）')
        parser.add_argument('--bridge', action='store_true', help=argparse.SUPPRESS)  # former spelling of the default
        parser.add_argument('--cmake', action='store_true',
                            help='以前の SDK の CMake アプリ（src/behavior.cpp。io.yaml、generate、duck_bridge は使わない）')
        if len(argv) == 2 and argv[1] in ('training', 'app', 'inference'):
            parser.error('種類の後ろにプロジェクト名を指定してください')
        if len(argv) == 3 and argv[1] in ('training', 'app') and NAME.fullmatch(argv[2]):
            argv = ['new', argv[2], *(['--training'] if argv[1] == 'training' else [])]  # the former positional type
        if '--cmake' in argv[1:]:
            if any(a.split('=')[0] in {'--training', '--example', '--algorithm', '--model', '--from', '--bridge', '--io'} for a in argv[1:]):
                parser.error('--cmake はほかのオプションと一緒に指定できません')
            if len(argv) > 1 and spec_of(argv[1]):
                parser.error(f'{argv[1]} は io.yaml から作ったプロジェクトです。--cmake を付けずに実行すると作り直せます')
            return PASS  # duck project new APP --cmake: the CMake app of the earlier SDK (sdk/duck)
        args = parser.parse_args(argv[1:])
        if args.algorithm and args.example in ('joints', 'locomotion'):
            if args.algorithm != 'ppo':
                parser.error('関節指令の学習には --algorithm ppo を指定してください')
        elif args.algorithm:
            if args.example == 'goal':
                parser.error('--algorithm は --example goal と併用できません')
            args.example = 'ppo'
        if args.model and args.example != 'ppo':
            parser.error('--model は --training --algorithm ppo/sac/bc と一緒に指定します')
        if args.example and not args.training:
            parser.error('--example は --training と一緒に指定します')
        if args.io and not args.source:
            parser.error('--io は --from TRAINING と一緒に指定します')
        if args.training and (args.source or args.bridge):
            parser.error('--training と --from／--bridge は同時に指定できません')
        if args.source:
            source = spec_of(args.source)
            if not source or source['type'] != 'training':
                parser.error(f'{args.source} は io.yaml から作った学習用プロジェクトではありません')
            if source.get('example') == 'joints':
                parser.error(f'関節モデルは速度指令 APP に変換できません。実機と共通の duck_policy で検証するには duck sim {args.source} を実行してください')
            if not (RESULTS/args.source/'manifest.json').is_file():
                failed = sorted(RESULTS.glob(f'{args.source}.failed-*'))
                parser.error(f'{args.source} には使える学習結果がありません。前回の学習 {failed[-1].name} は training.json の pass'
                             f'（合格基準）を満たさなかったので使えません。train.py か training.json を直して duck train {args.source} を'
                             'やり直してください' if failed else f'先に duck train {args.source} を実行してください')
            return create(args.name, 'app', source=args.source, io_path=args.io)
        if args.training:
            return create(args.name, 'training', example=args.example, model=args.model, algorithm=args.algorithm)
        return create(args.name, 'app')
    if operation in ('generate', 'migrate'):
        parser = argparse.ArgumentParser(prog='duck project ' + operation)
        parser.add_argument('name', type=name)
        if operation == 'migrate':
            parser.add_argument('--dry-run', action='store_true', help='書き込まずに変更を表示')
            parser.add_argument('--replace', action='store_true', help='自動で更新できないファイルをひな形に置き換える（.bak に残す）')
        args = parser.parse_args(argv[1:])
        return generate(args.name) if operation == 'generate' else migrate(args.name, args.replace, args.dry_run)
    if operation == 'delete':
        parser = argparse.ArgumentParser(prog='duck project delete', description=DELETE_HELP)
        parser.add_argument('name', type=name)
        parser.add_argument('--results', action='store_true',
                            help='学習用プロジェクトの学習結果だけを消す（同じ名前で duck train をやり直すとき）')
        args = parser.parse_args(argv[1:])
        return delete(args.name, args.results, parser)
    if len(argv) < 2 or not spec_of(argv[1]):
        return PASS
    key, spec = argv[1], spec_of(argv[1])
    if operation == 'info':
        return info(key)
    if operation == 'build':
        parser = argparse.ArgumentParser(prog='duck project build', description=BUILD_HELP)
        parser.add_argument('name', type=name)
        group = parser.add_mutually_exclusive_group()
        cfg.backend_option(parser)
        group.add_argument('--sim', action='store_true', help='この PC の SIM 用 x86_64（simapp_NAME）')
        group.add_argument('--yocto', action='store_true', help='既定と同じ（機体用。以前の書き方）')
        parser.add_argument('--verbose', action='store_true',
                            help='機体用のビルドの出力を全部端末に出す（既定は警告とエラーだけを出し、全部を '
                                 'workspace/microduck/results/sessions/NAME/build-日時.log に保存）')
        args = parser.parse_args(argv[1:])
        if spec['type'] != 'app':
            parser.error(f'duck train {key} を使ってください（学習用プロジェクト）')
        args.action = operation
        native = cfg.native_command('duck', folder_of(key), args, parser)
        if native:
            status = subprocess.run(native).returncode
            if status:
                import cli_guard
                sys.exit(cli_guard.interrupted() if status in (130, -2) else cli_guard.build_failed(key, '機体用 Native', status))
            return
        if args.sim:  # duck verify reads the ctest lines of this output (self_test): it stays complete
            print(ART/'bin/yocto/x86_64'/build(key))
            return
        # The robot build: compact like duck sim (the compiler's warnings and errors on the terminal, all in the log).
        log = WORK/'microduck/results/sessions'/key/f'build-{datetime.now():%Y%m%d-%H%M%S-%f}.log'
        binary = build(key, yocto=True, log=log, verbose=args.verbose)
        if not args.verbose:
            print(f'全部の出力: {log}', flush=True)
        print(ART/'bin/lwrcl/zenoh'/binary)
        return
    if operation in DEVICE_ACTIONS:
        parser = argparse.ArgumentParser(prog='duck project ' + operation)
        parser.add_argument('name', type=name)
        parser.add_argument('target', nargs='?', metavar='USER@HOST', help='省略時は duck select で選んだ機体')
        parser.add_argument('--sim', action='store_true', help='この PC の SIM だけを使う')
        if operation in ('enable', 'disable'):
            parser.add_argument('--now', action='store_true', help='すぐに起動か停止もする')
        if operation == 'logs':
            parser.add_argument('-n', '--lines', type=lines, default=100, help='表示する行数 1〜500（既定 100）')
        if operation == 'deploy':
            cfg.backend_option(parser)
            parser.add_argument('--remote-commands', action='store_true',
                                help='duck_bridge がネットワーク上の PC からの指令も受け付ける（既定は機体の上のプロセスだけ。認証なし）')
        args = parser.parse_intermixed_args(argv[1:])  # USER@HOST may also come after the options
        if spec['type'] != 'app':
            parser.error(f'{key} は学習用プロジェクトです。duck project new APP --from {key} でアプリを作ってください')
        if operation == 'deploy':
            args.action = operation
            args.native = cfg.native_command('duck', folder_of(key), args, parser)
            if args.native and args.remote_commands:
                parser.error('Native では --remote-commands を指定できません')
        if args.sim:
            if args.target:
                parser.error('--sim のときは機体（USER@HOST）を指定しません')
            if getattr(args, 'remote_commands', False):
                parser.error('--remote-commands は機体への deploy にだけ指定できます')
            if operation == 'deploy':
                return deploy_sim(key)
            import duck_sim_units
            result = duck_sim_units.operation(operation, key, now=getattr(args, 'now', False),
                                              lines=getattr(args, 'lines', 100))
            if operation == 'status':
                warn(STATUS_LEGEND)
            return result
        try:
            target = resolve_target(args.target)
        except ValueError as exc:
            parser.error(str(exc))
        result = robot(key, operation, target, args, parser)
        if operation == 'status':
            warn(STATUS_LEGEND)
        return result
    return PASS
