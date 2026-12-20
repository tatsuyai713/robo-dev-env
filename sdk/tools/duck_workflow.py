"""Microduck の学習名から推論アプリを生成し、SIM で検証する。"""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import duck_project as project

DUCK = project.SDK/'duck'
RESULTS = project.RESULTS.parent


def read(path):
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f'{path} の形式が違います')
    json.dumps(value, allow_nan=False)
    return value


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def training(key):
    folder = project.RESULTS/key
    manifest = read(folder/'manifest.json')
    files = manifest.get('files')
    if manifest.get('robot') != 'microduck' or manifest.get('version') != 1 or not isinstance(files, dict):
        raise ValueError(f'{key} の学習結果の形式が違います')
    hooks = ('task.py', 'reward.py') if any(name in files for name in ('task.py', 'reward.py')) else ()
    if manifest.get('algorithm') == 'bc':
        hooks += ('demonstrations.npz',)
    for name in ('model.onnx', 'reference.npz', 'model.pt', 'model.py', 'train.py', 'io.yaml', *hooks):
        if files.get(name) != digest(folder/name):
            raise ValueError(f'{key} の学習結果と {name} が一致しません')
    return manifest


def application(key, expected, create):
    app = key+'-app'
    folder = project.ROOT/app
    if folder.is_symlink() or (project.TRAINING/app).exists():
        raise ValueError(f'{app} の配置先を確認してください')
    if not folder.exists():
        if not create:
            return None
        subprocess.run([DUCK, 'project', 'new', app, '--from', key], check=True)
    spec, model = read(folder/'project.json'), read(folder/'model.json')
    if (spec.get('training') != key or spec.get('type') != 'app' or spec.get('version') != 2
            or model.get('training') != key or model.get('onnx_sha256') != expected):
        raise ValueError(f'{app} は {key} と異なるアプリです。上書きしません')
    files = model.get('files')
    for name in ('model.c', 'model.hpp', 'model_reference.hpp'):
        if not isinstance(files, dict) or files.get(name) != digest(folder/name):
            raise ValueError(f'{app} の {name} が生成時と異なります')
    return app


def record(key, item):
    folder = RESULTS/'evaluation'/key
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime('%Y%m%dT%H%M%S.%f%z')  # the PC's local time, as the SIM's logs and recordings
    path = folder/f"{stamp}-{item['action']}.json"
    project.write(path, item)
    print('検証記録', path)


def trial(args, receipt):
    app = receipt['app']
    command = [DUCK, 'sim', app, '--engine', args.engine, '--x', str(args.x), '--y', str(args.y),
               '--seconds', str(args.seconds), '--until-reached', '1', '--live' if args.live else '--no-live']
    # duck sim writes its result as JSON to DUCK_SIM_RESULT (duck_project.sim_result); its terminal text is for people.
    with tempfile.TemporaryDirectory(prefix='duck-sim-result-') as folder:
        result_file = Path(folder)/'result.json'
        code = subprocess.run(command, env=dict(os.environ, DUCK_SIM_RESULT=str(result_file))).returncode
        result = read(result_file) if result_file.is_file() else {}
    bag = Path(result['recording']) if result.get('recording') else None
    receipt.update(engine=args.engine, goal=[args.x, args.y], seconds=args.seconds, success=False, exit_code=code)
    if bag:
        report = bag.with_suffix('.goal.json')
        receipt.update(mcap=[str(path) for path in sorted(bag.glob('*.mcap')) if path.is_file()], report=str(report))
        if report.is_file():
            trial = read(report)
            if trial.get('goal') != receipt['goal']:
                raise ValueError('記録の目標点が指定と異なります')
            receipt.update(report_sha256=digest(report), final_distance=trial.get('final_distance'),
                           reached_seconds=trial.get('reached_seconds'), fallen=trial.get('fallen'),
                           held=trial.get('ended_early'), binary_sha256=digest(binary(app)))
            # 同じフォルダーの別の記録だけでは今回の SIM の成功を確認できない。
            receipt['success'] = bool(code == 0 and result.get('exit_code') == code
                                      and result.get('app', app) == app and result.get('mcap') in receipt['mcap']
                                      and trial.get('success') is True
                                      and trial.get('ended_early') is True and trial.get('fallen') is False)
    record(args.name, receipt)
    if code:
        raise SystemExit(code)
    if not receipt['success']:
        raise ValueError('目標から 0.25 m 以内で 1 秒間の保持を確認できませんでした。記録を確認してください')


def binary(app):
    return project.ART/'bin/yocto/x86_64'/('simapp_'+app)


def review(args, manifest, app):
    runs = []
    for path in sorted((RESULTS/'evaluation'/args.name).glob('*.json')):
        item = read(path)
        if item.get('onnx_sha256') == manifest['files']['model.onnx'] and item.get('training') == args.name:
            runs.append(dict(item, receipt=str(path)))
    data = dict(training=args.name, app=app, engine=manifest['engine'], seed=manifest['seed'],
                onnx_sha256=manifest['files']['model.onnx'], evaluation=manifest.get('evaluation'), runs=runs)
    data.update({key: manifest[key] for key in ('algorithm', 'parameters', 'iterations', 'parallel', 'train_seconds', 'device') if key in manifest})
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print('学習', args.name, data['engine'], 'seed', data['seed'], 'アプリ', app or '未生成')
    if 'parameters' in data:
        print('  パラメーター数', data['parameters'], '並列数', data.get('parallel'), '学習秒数', data.get('train_seconds'))
    print('学習時評価', json.dumps(data['evaluation'], ensure_ascii=False))
    for run in runs:
        print(run['action'], '合格' if run['success'] else '不合格', run['receipt'])
        if 'goal' in run:
            print('  目標', run['goal'], '最終距離 m', run.get('final_distance'), '転倒', run.get('fallen'))
            for path in run.get('mcap', []):
                print('  MCAP', path)


def main(argv):
    action = argv[0]
    descriptions = {
        'play': 'TRAIN の推論アプリ（TRAIN-app）を SIMで動かし、Lichtblick で表示して記録します',
        'evaluate': 'TRAIN の推論アプリを SIMで 1 回試し、目標から 0.25 m 以内に 1 秒とどまれば合格とします',
        'build': 'TRAIN の推論アプリ（TRAIN-app）を作ってビルドします（--sim は PC の SIM 用）',
        'deploy': 'TRAIN の推論アプリを停止状態で常駐登録します（--sim は PC の SIM。省略すると機体）',
        'verify': 'TRAIN の推論アプリを PC 用にビルドし、C++ の推論が学習時の PyTorch の出力と一致するか照合します（--sim）',
        'review': 'TRAIN の学習時の評価と、evaluate・play の記録（workspace/microduck/results/evaluation/TRAIN/）を表示します'}
    p = argparse.ArgumentParser(prog='duck '+action, description=descriptions.get(action, __doc__), allow_abbrev=False)
    p.add_argument('name', type=project.name, metavar='TRAIN', help='学習名。アプリ名は TRAIN-app')
    if action in ('play', 'evaluate'):
        p.add_argument('--engine', choices=['mujoco', 'isaac'],
                       help='省略時は sim.engine の設定、次に学習時の物理エンジンを使います')
        p.add_argument('--x', type=float, default=.8)
        p.add_argument('--y', type=float, default=0.)
        p.add_argument('--seconds', type=float, default=30.)
        p.add_argument('--live', action=argparse.BooleanOptionalAction, default=action == 'play')
    elif action == 'review':
        p.add_argument('--json', action='store_true')
    else:
        sim_help = {'build': 'PC の SIM 用（x86_64）にビルドします。省略すると機体用（aarch64）にビルドします',
                    'verify': 'PC 用にビルドして照合します（必須。機体の上での照合には対応していません）',
                    'deploy': 'PC の SIM を使用。省略すると機体に停止状態で登録します'}
        p.add_argument('--sim', action='store_true', help=sim_help.get(action))
        if action in ('deploy', 'build'):
            project.cfg.backend_option(p)
        if action == 'deploy':
            p.add_argument('target', nargs='?', metavar='USER@HOST')
    args = p.parse_args(argv[1:])
    if (project.spec_of(args.name) or {}).get('example') == 'joints':
        if action == 'review':
            if args.json:
                print(json.dumps(read(project.RESULTS/args.name/'manifest.json'), ensure_ascii=False))
                return
            return project.info(args.name)
        p.error(f'関節モデルは速度指令 APP 用のワークフローに対応していません。duck sim {args.name} --stage walk で試験してください')
    if len(args.name) > 45:
        p.error('学習名は 45 文字以内です（-app を追加します）')
    if action == 'verify' and not args.sim:
        p.error('機体の静止推論には対応していません。duck verify TRAIN --sim を使ってください')
    if action == 'deploy' and args.sim and args.target:
        p.error('--sim と USER@HOST は一緒に指定できません')
    if action in ('play', 'evaluate') and (not .25 < math.hypot(args.x, args.y) < math.inf
                                          or not 1 <= args.seconds <= 3600):
        p.error('目標距離は 0.25 m より遠い有限値、時間は 1〜3600 秒で指定してください')
    manifest = training(args.name)
    expected = manifest['files']['model.onnx']
    app = application(args.name, expected, action != 'review')
    if action == 'review':
        return review(args, manifest, app)
    receipt = dict(training=args.name, app=app, action=action, onnx_sha256=expected)
    if action in ('play', 'evaluate'):
        trained = 'isaac' if manifest.get('engine') == 'isaac' else 'mujoco'
        args.engine = args.engine or project.cfg.read('duck').get('sim.engine', trained)
        return trial(args, receipt)
    if action == 'verify':
        # The SIM build runs the CMake self_test inside the build container, where LWRCL is available.
        command = [DUCK, 'project', 'build', app, '--sim']
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        print(completed.stdout, end='')
        passed = bool(re.search(r'Test #\d+: self_test .*Passed', completed.stdout))
        receipt.update(success=completed.returncode == 0 and passed, exit_code=completed.returncode, self_test=passed)
        if receipt['success']:
            receipt['binary_sha256'] = digest(binary(app))
        record(args.name, receipt)
        completed.check_returncode()
        if not passed:
            raise ValueError('C++ の self_test 成功を確認できませんでした')
        return
    command = [DUCK, 'project', action, app]
    if args.sim:
        command.append('--sim')
    elif action == 'deploy' and args.target:
        command.append(args.target)
    if getattr(args, 'backend', None):
        command += ['--backend', args.backend]
    subprocess.run(command, check=True)
