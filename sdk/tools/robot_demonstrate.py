"""保存した目標追従 ONNX に合成した姿勢と目標を与え、教師の入出力を保存します。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import cli_guard

SDK = Path(__file__).resolve().parents[1]
WORK = (Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent)/'workspace'
sys.path.insert(0, str(SDK/'policy'))


def observations(robot, count, seed):
    """Half task-like inputs, plus wide bearings and approaches inside the stopping region."""
    import numpy as np

    rng = np.random.default_rng(seed)
    xy = rng.uniform(-.75, .75, (count, 2))
    yaw = rng.uniform(-np.pi, np.pi, count)
    bearing = rng.uniform(-np.pi, np.pi, count)
    radius = rng.uniform(.05, .85 if robot == 's1' else 1.8, count)
    near = slice(3, None, 4)
    radius[near] = rng.uniform(0, .08 if robot == 's1' else .25, len(radius[near]))
    typical = slice(None, None, 2)
    size = len(radius[typical])
    xy[typical] = 0.
    if robot == 's1':
        radius[typical] = rng.uniform(.10, .30, size)
    else:
        forward = rng.uniform(.4, .8, size)
        left = rng.uniform(-.25, .25, size)
        radius[typical] = np.hypot(forward, left)
        bearing[typical] = np.arctan2(left, forward)
    angle = yaw + bearing
    target = xy + radius[:, None]*np.column_stack((np.cos(angle), np.sin(angle)))
    if robot == 'microduck':
        xy *= rng.uniform(1., 1.1, (count, 1))
    return np.column_stack((xy, yaw, target)).astype(np.float32)


def infer(blob, x, outputs):
    import numpy as np
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    try:
        session = ort.InferenceSession(blob, options, providers=['CPUExecutionProvider'])
        for fields, width in ((session.get_inputs(), 5), (session.get_outputs(), outputs)):
            if len(fields) != 1 or fields[0].type != 'tensor(float)' or fields[0].shape != [1, width]:
                raise ValueError(f'float32 [1, {width}] の ONNX 入出力を指定してください')
        key = session.get_inputs()[0].name
        y = np.empty((len(x), outputs), dtype=np.float32)
        for i, row in enumerate(x):
            y[i] = session.run(None, {key: row[None]})[0][0]
    except Exception as exc:
        raise ValueError(f'教師 ONNX の推論に失敗しました。{exc}') from exc
    if not np.isfinite(y).all():
        raise ValueError('教師 ONNX の出力に NaN または無限大があります')
    return y


def generate(root, robot, teacher, student, count, seed):
    import app_io
    import numpy as np

    source = root/'results/training'/teacher
    dest = root/'training'/student
    output = dest/'demonstrations.npz'
    if teacher == student or (root/'results/training'/student).exists():
        raise ValueError('生徒には教師と異なる未学習のプロジェクトを指定してください')
    if dest.is_symlink() or source.is_symlink():
        raise ValueError('学習ディレクトリのシンボリックリンクは使えません')
    if output.exists() or output.is_symlink():
        raise ValueError(f'{output} は既にあります。別の生徒名を指定してください')
    spec = cli_guard.read_json(dest/'project.json')
    if (not isinstance(spec, dict) or spec.get('type') != 'training' or spec.get('version') != 2
            or spec.get('robot', 's1') != robot):
        raise ValueError('生徒は同じ機種の学習用プロジェクトを指定してください')
    manifest = cli_guard.read_json(source/'manifest.json')
    if (not isinstance(manifest, dict) or manifest.get('robot', 's1') != robot
            or manifest.get('version') != (3 if robot == 's1' else 1)
            or not isinstance(manifest.get('files'), dict)):
        raise ValueError('教師の学習結果の形式が違います')
    blob = (source/'model.onnx').read_bytes()
    digest = sha256(blob).hexdigest()
    if (manifest['files'].get('model.onnx') != digest
            or manifest['files'].get('io.yaml') != sha256((source/'io.yaml').read_bytes()).hexdigest()):
        raise ValueError('教師の model.onnx または io.yaml が manifest.json と一致しません')
    interface = app_io.describe(app_io.require_model(source/'io.yaml', robot)[1])
    student_io = app_io.describe(app_io.require_model(dest/'io.yaml', robot)[1])
    inputs = app_io.GOAL_INPUTS
    outputs = app_io.GOAL_OUTPUTS
    if robot == 'microduck':
        inputs = [field.replace('pose.', 'odom.', 1) for field in inputs]
        outputs = ['velocity.linear.x', 'velocity.angular.z', 'head.data.2', 'mouth.data']
    if (manifest.get('io') != interface or interface['inputs'] != inputs or interface['outputs'] != outputs
            or student_io['inputs'] != inputs or student_io['outputs'] != outputs):
        raise ValueError('教師と生徒の入出力を同じ機種の目標追従サンプルに合わせてください')
    x = observations(robot, count, seed)
    y = infer(blob, x, len(outputs))
    # Atomic publication without replacing a concurrently generated dataset.
    with tempfile.NamedTemporaryFile(dir=dest) as tmp:
        np.savez(tmp, x=x, y=y, teacher_sha256=digest, seed=np.int64(seed))
        tmp.flush()
        os.link(tmp.name, output)
    return output, digest


def prepare_dataset(teacher, student, source, results, command):
    path = source/'demonstrations.npz'
    if not path.exists():
        if not teacher:
            raise ValueError('BC には --teacher または demonstrations.npz が必要です')
        command('demonstrate', teacher, student)
    elif teacher:
        import numpy as np
        with np.load(path, allow_pickle=False) as dataset:
            digest = sha256((results/teacher/'model.onnx').read_bytes()).hexdigest()
            if 'teacher_sha256' not in dataset or dataset['teacher_sha256'].item() != digest:
                raise ValueError('教師データと指定した教師モデルが一致しません')


def main(argv):
    robot, *args = argv
    p = argparse.ArgumentParser(prog=robot+' demonstrate', description=__doc__)
    p.add_argument('teacher', metavar='TEACHER')
    p.add_argument('student', metavar='STUDENT')
    p.add_argument('--samples', type=int, default=4096, help='教師に与える入力数（既定 4096）')
    p.add_argument('--seed', type=int, default=43)
    a = p.parse_args(args)
    if not all(re.fullmatch('[a-z][a-z0-9_-]{0,48}', v) for v in (a.teacher, a.student)):
        p.error('英小文字で始まる 1〜49 文字の英小文字・数字・_・- で指定してください')
    if not 2 <= a.samples <= 1_000_000 or not 0 <= a.seed < 2**63:
        p.error('--samples は 2〜1000000、--seed は 0〜2^63-1 です')
    kind = 'microduck' if robot == 'duck' else robot
    try:
        path, digest = generate(WORK/kind, kind, a.teacher, a.student, a.samples, a.seed)
    except ImportError as exc:
        raise ValueError(f'開発デスクトップの Python（numpy、onnxruntime、PyYAML）を使用してください。{exc}') from exc
    print(json.dumps(dict(path=str(path), samples=a.samples, teacher_sha256=digest, seed=a.seed), indent=2))


if __name__ == '__main__':
    if sys.argv[1:2] not in (['duck'], ['s1']):
        sys.exit('usage: robot_demonstrate.py s1|duck TEACHER STUDENT [--samples N] [--seed S]')
    cli_guard.main(main, sys.argv[1:])
