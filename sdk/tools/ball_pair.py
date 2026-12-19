"""s1 project new PROJECT --example ball-follow|ball-drive --from TRAINING.

Makes the project of sdk/examples/s1-ball-follow, the way a user who followed the tutorial would
have it: s1 project new PROJECT, s1 project node add PROJECT vision and plan, the example's
sources in each node, and what comes from the training run, as for any inference app (io.yaml model:):
model.c (that node's trained network, vision.onnx or plan.onnx converted by onnx2c), model.hpp and
model.json; and for the plan node pair_model.hpp (the camera geometry of the floor check, and
PAIR_DRIVE for ball-drive). The sources and io.yaml are the same for every backend: choose it at
s1 project deploy --backend native|zenoh.
"""
import hashlib
import json
from pathlib import Path
import shutil


SDK = Path(__file__).resolve().parents[1]
ROOT = SDK.parent if SDK != Path('/sdk') else Path('/robo-dev-env')
EXAMPLE = SDK/'examples/s1-ball-follow'
WORK = ROOT/'workspace/s1'
# Files of the example that s1 project generate or s1 project node add write. They are in the
# example only to show what the project looks like; the copy gets its own.
GENERATED = {'main.cpp', 'signals.cmake', 'project.json'}


# Version of the export gate (sdk/training/ball-follow/run). Bumped by hand when what the gate checks changes;
# an extra guard beside the digests of the sources below, which catch any edit, bumped or not.
GATE_VERSION = 'ball-follow-gate-6'
# What run writes into the result folder when every check has passed.
RECEIPT = 'gate.json'
# Files the gate checked: the training results and the two networks as the gate exported and tested them.
# s1 project new converts the .onnx files into the nodes' model.c with the same onnx2c path as the gate.
CHECKED = ('vision.json', 'plan.json', 'vision.onnx', 'plan.onnx')
# Everything the gate executes when it passes (run: export.py and the modules it imports, gate.cpp, onnx_c.py
# that converts the networks to C, and this file: the receipt, model.hpp and pair_model.hpp), relative to sdk/.
# advice.py runs only when a check fails. The example's floor.hpp that gate.cpp includes is among
# example_sources(). tests/test_ball_pair_gate.py checks that this list is complete (Python imports, C++ includes).
GATE_SOURCES = tuple('training/ball-follow/' + name for name in (
    'run', 'export.py', 'visual.py', 'image_actor.py', 'backgrounds.py', 'optics.py', 'progress.py', 'gate.cpp')) + (
    'policy/onnx_c.py', 'tools/ball_pair.py')
# The io.yaml model: of the two nodes. The order is the order of the networks' inputs and outputs (image_actor.py
# VisionModel and PlanModel). The vision network takes the whole camera image (.*: every byte of the array).
BALL = ['ball.action', 'ball.position.x', 'ball.position.y', 'ball.scale',
        'ball.fill_color.r', 'ball.fill_color.g', 'ball.fill_color.b']
MODELS = {'vision': dict(inputs=['camera_yuy2.data.*'], outputs=BALL, timeout_ms={'camera_yuy2': 200},
                         trigger='camera_yuy2'),
          'plan': dict(inputs=BALL + ['joints.position.4', 'joints.position.5'],
                       outputs=['follow_rates.twist.linear.x', 'follow_rates.twist.angular.x',
                                'follow_rates.twist.angular.z', 'follow_rates.twist.angular.y',
                                'led_color.r', 'led_color.g', 'led_color.b'],
                       timeout_ms={'ball': 200, 'joints': 200}, trigger='ball')}
TIMERS = {'vision': ('detect', 33), 'plan': ('plan', 33)}
# Files of the example that fill() copies but that do not define behaviour: the node's description, and the
# io.yaml that fill() writes itself.
NOT_SOURCES = {'README.md', 'io.yaml'}


def optics_module():
    """sdk/training/ball-follow/optics.py: the camera model, the result formats and their check."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('ball_follow_optics', SDK/'training/ball-follow/optics.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def example_sources():
    """The example's files that fill() installs and that define behaviour, relative to sdk/ (both nodes)."""
    return sorted(str(path.relative_to(SDK)) for node in ('vision', 'plan') for path in (EXAMPLE/node).iterdir()
                  if path.is_file() and path.name not in GENERATED | NOT_SOURCES)


def read_sources():
    """The bytes of the gate's and the example's sources (None for a missing file), by path relative to sdk/."""
    return {name: (SDK/name).read_bytes() if (SDK/name).is_file() else None
            for name in sorted({*GATE_SOURCES, *example_sources()})}


def sha256(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def digests(folder, files=None):
    """sha256 of the checked files that the folder has (of the given bytes, when files is given)."""
    if files is None:
        files = {name: (folder/name).read_bytes() for name in CHECKED if (folder/name).is_file()}
    return {name: sha256(data) for name, data in files.items()}


def receipt(folder):
    """The receipt run writes after the gate passed: the gate version, the checked files' sha256 and the sha256
    of the sources the gate ran and s1 project new installs (export.py takes it before the first check)."""
    return dict(gate=GATE_VERSION, sha256=digests(folder),
                sources={name: sha256(data) for name, data in read_sources().items()})


class Verified(str):
    """The model ID state() returns, with the bytes it verified (files: CHECKED, sources: read_sources()).
    fill() writes from these bytes and does not read the files again."""

    def __new__(cls, model, files, sources):
        verified = super().__new__(cls, model)
        verified.files, verified.sources = files, sources
        return verified


# Files s1 project new writes per project from the training result. They are not part of the example.
PER_PROJECT = ('model.c', 'model.hpp', 'model.json', 'policy.hpp', 'pair_model.hpp', 'weights.hpp')


def stale_outputs():
    """Files s1 project new and the export write per project that must not be in the example folders.
    A pair_model.hpp there would win over the fresh one: #include "pair_model.hpp" in floor.hpp looks in the
    including file's folder first."""
    return [EXAMPLE/node/name for node in ('vision', 'plan') for name in PER_PROJECT if (EXAMPLE/node/name).exists()]


def model_code(onnx, node):
    """(model.c, model.hpp) of one node's network: onnx2c's C code and the C++ entrance model::forward, the way
    every inference app gets them (policy/onnx_c.py). The gate tests exactly these two files."""
    import sys
    sys.path.insert(0, str(SDK/'policy'))
    import onnx_c
    spec = MODELS[node]
    return onnx_c.convert(onnx), onnx_c.header(spec['inputs'], spec['outputs'], onnx)


def state(folder):
    """The pairing ID of the vision and plan checkpoints of one training run (a Verified: fill() uses the bytes
    checked here).

    Refuses (ValueError, in Japanese) a result that is not a pair, is in an earlier format, was trained with
    another camera model, or has not passed the export gate (sdk/training/ball-follow/run) in its current form:
    the same result files, gate sources and example sources as when it passed."""
    files = {name: (folder/name).read_bytes() for name in CHECKED if (folder/name).is_file()}
    sources = read_sources()
    raw = files.get('vision.json')
    o = optics_module()
    retrain = ('今の SDK で、新しい学習名で学習し直してください: '
               'bash sdk/training/ball-follow/sim.sh train 新しい学習名 --engine mujoco')
    if raw is None or 'plan.json' not in files:
        raise ValueError(f'{folder} に vision.json と plan.json がありません（以前の SDK の学習結果か、学習が終わっていません）。{retrain}')
    vision = json.loads(raw)
    plan = json.loads(files['plan.json'])
    for name, data, current in (('vision.json', vision, o.ENCODER_SCHEMA), ('plan.json', plan, o.PLAN_SCHEMA)):
        if data.get('schema') != current:
            raise ValueError(f'{folder}/{name} の形式 {data.get("schema")} は今の SDK では使えません。{retrain}')
    if hashlib.sha256(raw).hexdigest() != plan.get('encoder_sha256'):
        raise ValueError(f'{folder} の認識（vision.json）と計画（plan.json）の学習結果が組になっていません。'
                         '計画を学習し直してください: bash sdk/training/ball-follow/sim.sh train-plan 学習名')
    reason = o.mismatch(vision.get('optics'))
    if reason:
        raise ValueError(f'{folder} は今の SDK のカメラの模型（optics.py）で学習した結果ではないので使えません。{reason}。{retrain}')
    gate = sdk_relative(SDK/'training/ball-follow/run')
    if 'vision.onnx' not in files or 'plan.onnx' not in files:
        raise ValueError(f'{folder} に vision.onnx と plan.onnx がありません（書き出し前の確認がまだです）。'
                         f'確認を実行してください: {gate} {folder.name}')
    try:
        passed = json.loads((folder/RECEIPT).read_text())
    except (OSError, ValueError):
        passed = None
    why = None
    if not isinstance(passed, dict):
        why = 'まだ確認（書き出し前の試験）に通っていません'
    elif passed.get('gate') != GATE_VERSION:
        why = '前回の確認は古い版の確認です'
    elif passed.get('sha256') != digests(folder, files):
        why = '確認の後で学習結果のファイルが変わりました'
    else:
        recorded = passed.get('sources')
        recorded = recorded if isinstance(recorded, dict) else {}
        changed = sorted(name for name in {*sources, *recorded} if recorded.get(name) != sha256(sources.get(name)))
        if changed:
            shown = '、'.join('sdk/' + name for name in changed[:4]) + (f' ほか {len(changed) - 4} 件' if len(changed) > 4 else '')
            why = f'確認の後で、確認のプログラムか例題のソースが変わりました（{shown}）'
    if why:
        raise ValueError(f'{folder} は{why}。もう一度確認を実行し、通ってからもう一度作成してください: {gate} {folder.name}')
    return Verified(plan['encoder_sha256'], files, sources)


def sdk_relative(path):
    """sdk/... as the user types it from the repository root."""
    return 'sdk/' + str(path.relative_to(SDK))


def io_yaml(vision, group, drive=False):
    """io.yaml of the vision or plan node, with comments for the reader. The same for every backend.
    The plan node selects follow_rates and led_color in both versions; only ball-drive publishes them."""
    node = 'vision' if vision else 'plan'
    spec = MODELS[node]
    if vision:
        lines = ['# 認識ノード（vision）の入出力。s1 project generate がこのファイルから node.hpp と policy.hpp を作ります。',
                 'robot: s1', '', 'inputs:',
                 '  # カメラ画像 640×360 YUY2。カメラ（s1_camera）が共有メモリに書いた画像を受け取る',
                 '  camera_yuy2: /camera/image_yuy2',
                 '', 'outputs:',
                 '  # ボールの検出結果（見えているか、中心、直径、色）。計画ノード（plan）が受け取る',
                 '  ball: /local/ball']
        relay = []
    else:
        lines = ['# 計画ノード（plan）の入出力。s1 project generate がこのファイルから node.hpp と policy.hpp を作ります。',
                 'robot: s1', '', 'inputs:',
                 '  # ジンバルの角度。position[4] が左右、[5] が上下',
                 '  joints: /joint_states',
                 '  # 認識ノード（vision）から届くボールの検出結果',
                 '  ball: /local/ball', '', 'outputs:',
                 '  # LED の色',
                 '  led_color: /leds/color',
                 '  # 車体の速度とジンバルの角速度（時刻付き）。機体側が古さと範囲を確かめてから動かす',
                 '  follow_rates: /local/follow_rates']
        if not drive:
            lines.insert(lines.index('outputs:') + 1, '  # 予測版（ball-follow）は計画をログに出すだけで、この 2 つは送りません（plan.hpp の PAIR_DRIVE）')
        relay = ['  # 機体 → このノード', '  zenoh_to_native: [joints]']
        if drive:
            relay += ['  # このノード → 機体', '  native_to_zenoh: [led_color, follow_rates]']
    timer, ms = TIMERS[node]
    trigger = spec['trigger']
    lines += ['', f'# {timer}() は {trigger} を受信したときに呼ばれます（model.trigger）。{trigger} が届かない間は {ms} ms ごと',
              'timers:', f'  {timer}: {ms}', '',
              '# 学習済みモデル（model.c）の入力と出力。並びはモデルの入力 x と出力 y の順です',
              'model:']
    for part in ('inputs', 'outputs'):
        lines.append(f'  {part}:')
        lines += [f'    - {field}' for field in spec[part]]
    lines += ['  # これより古い入力では推論しません（何も送らない）',
              '  timeout_ms: {' + ', '.join(f'{k}: {v}' for k, v in spec['timeout_ms'].items()) + '}',
              f'  trigger: {trigger}']
    if relay:
        lines += ['', '# --backend native でビルドしたときだけ使う設定です（Zenoh では読まれません）。',
                  '# Native のノードが機体の信号を使うときは、機体内中継（relay）を通します。',
                  'relay:', *relay]
    lines += ['', '# 同じプロジェクトのノードは同じグループにします（s1 project node add が書く）。',
              '# --backend native では、2 つのノードの間の検出結果と、カメラ画像が、中継を通らずに直接届きます。',
              'runtime:', f'  ipc_group: {group}']
    return '\n'.join(lines) + '\n'


CURRENT = object()  # model_hpp without a training result (tests): the current camera model


def camera_model(optics=CURRENT):
    """Camera and ball geometry for the plan node's floor check (plan/floor.hpp on_floor).

    The numbers are sdk/training/ball-follow/optics.py, the camera model the CNN was trained with.
    optics: a training result's recorded "optics" (vision.json). It must be that same camera model;
    a result without it (None), or with another, is refused (ValueError): retrain it with the current SDK.
    """
    o = optics_module()
    reason = None if optics is CURRENT else o.mismatch(optics)
    if reason:
        raise ValueError(f'学習結果は今の SDK のカメラの模型で学習したものではありません。{reason}。今の SDK で学習し直してください')
    return dict(focal=o.FOCAL, pivot=o.PAN_HEIGHT, ahead=o.CAM_FORWARD, above=o.CAM_UP,
                uptilt=o.CAM_UPTILT, radius=o.BALL_RADIUS, stop=o.STOP_DIAMETER)


def _float(value):
    """A C++ float literal: 320.0f, 0.20555f."""
    return repr(round(float(value), 6)) + 'f'


def model_hpp(drive=False, optics=CURRENT):
    c = camera_model(optics)
    out = ['#pragma once',
           '// s1 project new が書き出すファイルです。自分で書き換えるファイルではありません。',
           '// カメラとジンバルの寸法。学習結果（vision.json の optics、sdk/training/ball-follow/optics.py）と同じ値です。',
           '// 計画ノードが、見えたものが床の上のボールとして筋の通る位置と大きさかを確かめるのに使います（floor.hpp）。',
           f'#define PAIR_FOCAL_PX {_float(c["focal"])}  // 焦点距離（画素、640×360）。レンズは未校正',
           f'#define PAIR_PIVOT_HEIGHT_M {_float(c["pivot"])}  // ジンバルの上下の回転軸の、床からの高さ',
           f'#define PAIR_CAMERA_AHEAD_M {_float(c["ahead"])}  // 回転軸からカメラまで、前方向',
           f'#define PAIR_CAMERA_ABOVE_M {_float(c["above"])}  // 回転軸からカメラまで、上方向',
           f'#define PAIR_CAMERA_UPTILT_RAD {_float(c["uptilt"])}  // 光軸がジンバルより上を向く角度',
           f'#define PAIR_BALL_RADIUS_M {_float(c["radius"])}  // 床に置いたボールの半径',
           ]
    if drive:
        out += ['// 駆動版：計画ノードが車体とジンバルの指令（follow_rates）と LED の色を送ります（plan.hpp）。',
                '#define PAIR_DRIVE 1']
    return '\n'.join(out) + '\n'


def fill(app, folder, project, node, model, drive=False):
    """Fill the node folder app (made by s1 project node add) from the example and the training run.

    model: what state(folder) returned. Its verified bytes are written (the result files and the example's
    sources as the gate receipt covers them), not files read again. A plain model ID is verified here first.
    drive: ball-drive (any true value), the plan node then sends follow_rates and the LED colour."""
    import sys
    import tempfile
    vision = node == 'vision'
    stale = stale_outputs()
    if stale:
        raise ValueError('例題のフォルダに、学習結果から書き出すファイルが残っています。削除してからもう一度作成してください: '
                         + ' '.join(map(str, stale)))
    if not isinstance(model, Verified):
        verified = state(folder)
        if verified != model:
            raise ValueError(f'{folder} の学習結果の ID が違います')
        model = verified
    optics = json.loads(model.files['vision.json']).get('optics')
    camera_model(optics)  # refuses a result without the current camera model, before anything is written
    prefix = str((EXAMPLE/node).relative_to(SDK)) + '/'
    for name, data in model.sources.items():
        if name.startswith(prefix) and data is not None:
            (app/name[len(prefix):]).write_bytes(data)
    if (EXAMPLE/node/'README.md').is_file():
        shutil.copy(EXAMPLE/node/'README.md', app/'README.md')
    (app/'io.yaml').write_text(io_yaml(vision, project, bool(drive)))
    onnx = f'{node}.onnx'
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp)/onnx).write_bytes(model.files[onnx])  # the bytes the gate tested
        code, hpp = model_code(Path(tmp)/onnx, node)
    (app/'model.c').write_text(code)
    (app/'model.hpp').write_text(hpp)
    if not vision:
        (app/'pair_model.hpp').write_text(model_hpp(bool(drive), optics))
    # model.json as s1 project new --from writes it: s1 project build checks that model.c and model.hpp are these
    # and that io.yaml's model: is the trained interface (sim/learning/s1/s1_learning.py verify_app).
    sys.path.insert(0, str(SDK/'sim/learning/s1'))
    import s1_learning
    _, spec = s1_learning.app_io.require_model(app/'io.yaml')
    record = dict(version=s1_learning.VERSION, training=folder.name, example='ball-follow', node=node,
                  io=s1_learning.app_io.describe(spec), onnx_sha256=sha256(model.files[onnx]),
                  files={name: sha256((app/name).read_bytes()) for name in s1_learning.MODEL_FILES})
    (app/'model.json').write_text(json.dumps(record, indent=2, ensure_ascii=False) + '\n')
