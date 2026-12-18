"""Microduck の学習名から推論アプリを生成し、robotd SIM で検証する。"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess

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
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    path = folder/f"{stamp}-{item['action']}.json"
    project.write(path, item)
    print('検証記録', path)


def trial(args, receipt):
    app = receipt['app']
    command = [DUCK, 'sim', app, '--engine', 'mujoco', '--x', str(args.x), '--y', str(args.y),
               '--seconds', str(args.seconds), '--until-reached', '1', '--live' if args.live else '--no-live']
    bag = None
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
        for line in proc.stdout:
            print(line, end='', flush=True)
            match = re.search(r'MCAP .*/(robotd-sil-[0-9-]+)/[^/]+[.]mcap$', line.rstrip())
            if match:
                bag = RESULTS/'recordings'/match[1]
        code = proc.wait()
    receipt.update(engine='mujoco', goal=[args.x, args.y], seconds=args.seconds, success=False, exit_code=code)
    if bag:
        report = bag.with_suffix('.goal.json')
        receipt.update(mcap=[str(path) for path in sorted(bag.glob('*.mcap'))], report=str(report))
        if report.is_file():
            trial = read(report)
            if trial.get('goal') != receipt['goal']:
                raise ValueError('記録の目標点が指定と異なります')
            receipt.update(report_sha256=digest(report), final_distance=trial.get('final_distance'),
                           reached_seconds=trial.get('reached_seconds'), fallen=trial.get('fallen'),
                           held=trial.get('ended_early'), binary_sha256=digest(binary(app)))
            receipt['success'] = bool(code == 0 and receipt['mcap'] and trial.get('success') is True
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
    p = argparse.ArgumentParser(prog='duck '+action, description=__doc__, allow_abbrev=False)
    p.add_argument('name', type=project.name, metavar='TRAIN', help='学習名。アプリ名は TRAIN-app')
    if action in ('play', 'evaluate'):
        p.add_argument('--engine', choices=['mujoco'], default='mujoco')
        p.add_argument('--x', type=float, default=.8)
        p.add_argument('--y', type=float, default=0.)
        p.add_argument('--seconds', type=float, default=30.)
        p.add_argument('--live', action=argparse.BooleanOptionalAction, default=action == 'play')
    elif action == 'review':
        p.add_argument('--json', action='store_true')
    else:
        p.add_argument('--sim', action='store_true', help='PC の SIM を使用。deploy で省略すると機体に停止状態で登録します')
        if action in ('deploy', 'build'):
            project.cfg.backend_option(p)
        if action == 'deploy':
            p.add_argument('target', nargs='?', metavar='USER@HOST')
    args = p.parse_args(argv[1:])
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
