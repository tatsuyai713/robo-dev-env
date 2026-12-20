"""S1 学習結果、独立評価、関連アプリの SIL 記録を読み取ります。"""
import argparse
import hashlib
import io
import subprocess
import sys
import zipfile
import json
from pathlib import Path
import re

SDK = Path(__file__).resolve().parents[1]
ROOT = (Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent)/'workspace/s1'
MATCH = ('engine', 'scenario', 'episodes_per_condition', 'seed', 'dt_s', 'timeout_s',
         'success_radius_m', 'stress_settings')


def read(path):
    try:
        data = json.loads(path.read_text())
        json.dumps(data, allow_nan=False)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def sil(path, name, digest):
    report = read(path/'report.json')
    match = report.get('training') == name and report.get('onnx_sha256') == digest
    if not match and ('training' in report or 'onnx_sha256' in report):
        return None
    return dict(path=str(path), verified=match, success=report.get('success'), distance_m=report.get('distance_m'),
                seconds=report.get('sim_seconds'), mcap=[str(p) for p in sorted(path.glob('recording/*.mcap'))])


def valid(row):
    n = row.get('episodes_per_condition')
    if not (type(n) is int and n > 0 and type(row.get('seed')) is int
            and row.get('engine') in ('mujoco', 'planar', 'isaac') and row.get('scenario') in ('transfer', 'extended')
            and isinstance(row.get('stress_settings'), dict)):
        return False
    for field in ('dt_s', 'timeout_s', 'success_radius_m'):
        if type(row.get(field)) not in (int, float) or row[field] <= 0:
            return False
    for key in ('nominal', 'stress'):
        result = row.get(key)
        if not isinstance(result, dict) or type(result.get('successes')) is not int or not 0 <= result['successes'] <= n:
            return False
        if type(result.get('mean_episode_s')) not in (float, int) or not 0 <= result['mean_episode_s'] <= 1e6:
            return False
    return True


def collect(root, name):
    base = root/'results'
    folder = base/'training'/name
    warnings = []
    manifest = read(folder/'manifest.json')
    legacy = not (folder/'manifest.json').exists() and (folder/'model.json').is_file()
    if legacy:
        manifest = read(folder/'model.json')
    legacy = legacy or manifest.get('version') == 1
    training = {key: manifest.get(key) for key in ('algorithm', 'engine', 'seed', 'device', 'iterations',
                                                     'train_seconds', 'parameters', 'evaluation')}
    digest = None
    if not legacy:
        files = manifest.get('files')
        try:
            actual = hashlib.sha256((folder/'model.onnx').read_bytes()).hexdigest()
            if isinstance(files, dict) and files.get('model.onnx') == actual:
                digest = actual
        except OSError:
            pass
    if not manifest or (not legacy and not digest):
        warnings.append('学習結果が未完成、または ONNX と manifest.json が一致しません')
    evaluations = []
    for path in sorted((base/'evaluation'/name).glob('*')):
        if path.is_dir():
            row = read(path/'summary.json')
            if not valid(row) or not digest or row.get('model_sha256') != digest:
                warnings.append(f'評価の欠損・形式不一致・別モデルのため除外 {path}')
                continue
            evaluations.append(dict(row, path=str(path)))
    verification = []
    for path in sorted((base/'sessions'/name).glob('verify-*/report.json')):
        check = read(path)
        if digest and check.get('model_sha256') == digest and check.get('drive') is False:
            verification.append(dict(check, path=str(path)))
    apps = []
    for path in sorted((root/'app').glob('*/model.json')):
        model = read(path)
        if model.get('training') != name:
            continue
        if not digest or model.get('onnx_sha256') != digest:
            warnings.append(f'アプリの学習元と現在の ONNX が一致しません {path.parent.name}')
            continue
        sessions = sorted((base/'sessions'/path.parent.name).glob('sil-*'))
        apps.append(dict(name=path.parent.name, path=str(path.parent), sil=[s for p in sessions if (s := sil(p, name, digest)) is not None]))
    matched = [t for row in evaluations if (t := transfer(training, row))]
    if (training.get('algorithm') in ('ppo', 'sac', 'bc') and training.get('engine') == 'isaac' and not matched
            and any(row['engine'] == 'mujoco' for row in evaluations)):
        warnings.append('Isaac と条件が一致する MuJoCo transfer の通常評価がありません')
    return dict(name=name, path=str(folder), training=training, transfer=matched[-1] if matched else None, model_sha256=digest, evaluations=evaluations,
                apps=apps, verification=verification, warnings=warnings, legacy=legacy)


def transfer(training, row):
    """Only compare nominal first-hit statistics with the same task vectors."""
    record = training.get('evaluation')
    n = row['episodes_per_condition']
    if (training.get('engine') != 'isaac' or training.get('algorithm') not in ('ppo', 'sac', 'bc')
            or not isinstance(record, dict) or record.get('engine') != 'isaac'
            or row['engine'] != 'mujoco' or row['scenario'] != 'transfer'
            # JSON の真偽値を seed や試行回数、計測条件の 0/1 として照合しない。
            or any(type(record.get(k)) is not int for k in ('seed', 'episodes'))
            or any(type(record.get(k)) not in (int, float) for k in ('dt_s', 'timeout_s', 'success_radius_m'))
            or any(record.get(k) != row[k] for k in ('seed', 'scenario', 'dt_s', 'timeout_s', 'success_radius_m'))
            or record.get('episodes') != n or type(record.get('successes')) is not int
            or not 0 <= record['successes'] <= n or type(record.get('mean_seconds')) not in (float, int)
            or not 0 <= record['mean_seconds'] <= row['timeout_s'] + 1e-5):
        return None
    nominal = row['nominal']
    return dict(episodes=n, seed=row['seed'], path=row['path'],
                isaac_successes=record['successes'], mujoco_successes=nominal['successes'],
                delta_successes=nominal['successes'] - record['successes'],
                isaac_mean_episode_s=record['mean_seconds'], mujoco_mean_episode_s=nominal['mean_episode_s'],
                delta_mean_episode_s=nominal['mean_episode_s'] - record['mean_seconds'])


def compare_c(run):
    """Replay the exact observations seen by ONNX, including stress noise, through generated C."""
    engine = 'isaac' if run['training'].get('engine') == 'isaac' else 'mujoco'
    candidates = [r for r in run['evaluations'] if r['engine'] == engine and r.get('trajectory_sha256')]
    if engine == 'isaac' and not candidates:
        # Older Isaac training runs only have cross-engine transfer reports.
        candidates = [r for r in run['evaluations'] if r['engine'] == 'mujoco' and r.get('trajectory_sha256')]
    if not candidates:
        raise ValueError(f"観測記録がありません。s1 evaluate {run['name']} --engine {engine} を実行してください")
    if engine == 'isaac' and candidates[-1]['engine'] != engine and run['training'].get('algorithm') in ('ppo', 'sac', 'bc'):
        pair = run['transfer']
        candidates = [r for r in candidates if pair and r['path'] == pair['path']]
        if not candidates:
            raise ValueError('Isaac と条件が一致する MuJoCo transfer の軌跡が必要です')
    row = candidates[-1]
    blob = (Path(row['path'])/'trajectory.npz').read_bytes()
    if hashlib.sha256(blob).hexdigest() != row['trajectory_sha256']:
        raise ValueError('trajectory.npz のハッシュが一致しません')
    import numpy as np
    sys.path.insert(0, str(SDK/'policy'))
    import app_io
    import onnx_c

    folder = Path(run['path'])
    io_spec = read(folder/'manifest.json').get('io')
    if (not isinstance(io_spec, dict) or io_spec.get('inputs') != app_io.GOAL_INPUTS
            or io_spec.get('outputs') != app_io.GOAL_OUTPUTS):
        raise ValueError('goal モデルの入出力が必要です')
    samples = {}
    n = row['episodes_per_condition']
    with np.load(io.BytesIO(blob), allow_pickle=False) as trace:
        for label in ('nominal', 'stress'):
            x, y, steps = (trace[f'{label}_{key}'] for key in ('observation', 'command', 'steps'))
            if (x.ndim != 3 or x.shape[1:] != (n, 5) or y.shape != (len(x), n, 2)
                    or x.dtype != np.float32 or y.dtype != np.float32 or steps.shape != (n,)
                    or steps.dtype.kind not in 'iu' or steps.min() < 1 or steps.max() != len(x)
                    or not np.isfinite(x).all() or not np.isfinite(y).all()):
                raise ValueError(f'{label} の観測と出力の形式が不正です')
            valid_steps = np.arange(len(x))[:, None] < steps
            samples[label] = x[valid_steps], y[valid_steps]
    # Regenerate from the checked model, never compile arbitrary files found in an app folder.
    source = onnx_c.convert(folder/'model.onnx')
    header = onnx_c.header(app_io.GOAL_INPUTS, app_io.GOAL_OUTPUTS)
    inputs = np.concatenate([x for x, _ in samples.values()])
    actual = onnx_c.run(source, header, inputs, 2).astype(np.float32)
    if not np.isfinite(actual).all():
        raise ValueError('生成した C の出力が有限ではありません')
    result = dict(path=row['path'], scenario=row['scenario'], samples=len(inputs), tolerance=1e-4, passed=True)
    offset = 0
    for label, (_, expected) in samples.items():
        count = len(expected)
        errors = np.abs(actual[offset:offset+count].astype(np.float64) - expected)
        result[label] = dict(samples=count, max_abs_error=float(errors.max()), mean_abs_error=float(errors.mean()))
        result['passed'] &= result[label]['max_abs_error'] <= result['tolerance']
        offset += count
    return result


def compare(left, right):
    """Latest matching pair per evaluation protocol. Do not compare training-set numbers."""
    def index(run):
        return {json.dumps([r.get(k) for k in (*MATCH, 'mujoco', 'onnxruntime', 'onnx_reference')], sort_keys=True): r
                for r in run['evaluations']}
    a, b = index(left), index(right)
    pairs = []
    for key in sorted(a.keys() & b.keys()):
        row = {k: a[key][k] for k in MATCH}
        for label in ('nominal', 'stress'):
            row[label] = [r[key][label] for r in (a, b)]
        row['paths'] = [r[key]['path'] for r in (a, b)]
        pairs.append(row)
    return dict(pairs=pairs, unmatched=len(a.keys() ^ b.keys()))


def label(row):
    return f"{row['engine']}/{row['scenario']} seed={row['seed']} n={row['episodes_per_condition']}"


def score(result):
    return f"{result['successes']}件成功 平均{result['mean_episode_s']:.3f}s"


def display(data, detail):
    for run in data['runs']:
        t = run['training']
        record = t['evaluation'] if isinstance(t['evaluation'], dict) else {}
        algorithm = t['algorithm'] or ('legacy' if run['legacy'] else '-')
        print(f"{run['name']}  {algorithm} {t['engine'] or '-'} seed={t['seed']}  "
              f"学習時評価 {record.get('successes','-')}/{record.get('episodes','-')}  "
              f"独立評価 {len(run['evaluations'])}  アプリ {len(run['apps'])}")
        if detail and not run['legacy']:
            print(f"  device={t['device']} iterations={t['iterations']} train_s={t['train_seconds']} parameters={t['parameters']}")
        for warning in run['warnings']:
            print('  注意', warning)
        if not detail:
            continue
        print(' ', run['path'])
        for row in run['evaluations']:
            print(' ', label(row), '通常', score(row['nominal']), '外乱', score(row['stress']))
            print('   ', row['path'])
        pair = run['transfer']
        if pair:
            print(f"  通常条件の比較（物理モデルは異なります） n={pair['episodes']} seed={pair['seed']}")
            print(f"    Isaac → MuJoCo 成功 {pair['isaac_successes']} → {pair['mujoco_successes']}件 "
                  f"平均試行時間 {pair['isaac_mean_episode_s']:.4f} → {pair['mujoco_mean_episode_s']:.4f}s "
                  f"差 {pair['delta_mean_episode_s']:+.4f}s")
        c = run.get('c_parity')
        if c:
            print('  ONNX と生成 C の出力照合', '合格' if c['passed'] else '不合格', c['path'])
            for key in ('nominal', 'stress'):
                print(f"    {key} {c[key]['samples']}入力 最大絶対差 {c[key]['max_abs_error']:.3g} m/s")
        for check in run['verification']:
            print('  静止推論', check.get('mode'), '最大絶対差', check.get('max_error'), check['path'])
        for app in run['apps']:
            print('  アプリ', app['name'], '（SIL 履歴）')
            for result in app['sil']:
                status = 'モデル一致' if result['verified'] else 'モデル未確認'
                print(f"    SIL {status} success={result['success']} distance_m={result['distance_m']} {result['path']}")
                for path in result['mcap']:
                    print('      MCAP', path)
    if 'comparison' in data:
        comparison = data['comparison']
        print('比較', ' / '.join(r['name'] for r in data['runs']))
        for row in comparison['pairs']:
            print(' ', label(row))
            for key in ('nominal', 'stress'):
                print('   ', key, ' / '.join(map(score, row[key])))
        if comparison['unmatched'] or not comparison['pairs']:
            print('  注意 共通の評価条件だけを比較します。条件が一致しないか評価がない結果があります。')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='s1 results', description=__doc__)
    parser.add_argument('name', nargs='?')
    parser.add_argument('--compare', metavar='OTHER')
    parser.add_argument('--compare-c', action='store_true', help='SIM の観測を使い ONNX と生成 C の出力を比較')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    if args.compare is not None and not args.name:
        parser.error('--compare には学習名が必要です')
    if args.compare_c and not args.name:
        parser.error('--compare-c には学習名が必要です')
    directory = ROOT/'results/training'
    pattern = '[a-z][a-z0-9_-]{0,48}'
    names = ([p.name for p in sorted(directory.glob('*')) if p.is_dir() and re.fullmatch(pattern, p.name)]
             if args.name is None else [args.name])
    if args.compare is not None:
        names.append(args.compare)
    for name in names:
        if not re.fullmatch(pattern, name) or not (directory/name).is_dir():
            parser.error(f'学習結果がありません {name}')
    data = dict(runs=[collect(ROOT, name) for name in names])
    if args.compare:
        data['comparison'] = compare(*data['runs'])
    failed = False
    if args.compare_c:
        for run in data['runs']:
            try:
                run['c_parity'] = compare_c(run)
                failed |= not run['c_parity']['passed']
            except (ImportError, KeyError, OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
                run['c_parity'] = None
                run['warnings'].append(f'生成 C の照合を実施できません {error}')
                failed = True
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif names:
        display(data, args.name is not None)
    else:
        print('学習結果がありません')
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
