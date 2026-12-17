"""Microduck projects: io.yaml selects duck_bridge signals, this module writes the code around the user's files.

The generator is the one of S1 projects (app_io.py, robot='microduck'): node.hpp, app.hpp, policy.hpp,
signals.cmake and main.cpp, with the same USER CODE regions. What is Microduck's own:
  * the catalog is signals.yaml `microduck` (duck_bridge topics; the node never opens robotd's socket),
  * main.cpp reads DUCK_NAMESPACE / DUCK_PROJECT_NODE and has --self-test (model check, no network),
  * cmd_head always carries 4 values (duck_bridge refuses other lengths),
  * the CMake template (duck_app/CMakeLists.txt, marker `# duck-app-template N`) names the program
    with DUCK_NAME so one source builds simapp_NAME (SIM, x86_64) and app_NAME (robot, aarch64).
"""
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil

import app_io

ROBOT = 'microduck'
CLI = 'duck'
TEMPLATE = Path(__file__).resolve().parent/'duck_app'
VERSION = 1             # model.json of Microduck apps
TOLERANCE = 1e-4        # PyTorch vs generated C
REFERENCE_ROWS = 16     # reference samples compiled into --self-test
MODEL_FILES = ('model.c', 'model.hpp', 'model_reference.hpp')
ARRAY_SIZES = {'head': 4}
OUTPUTS = {'velocity': ('linear.x', 'linear.y', 'angular.z'), 'head': ('data',), 'mouth': ('data',)}
SIM_ONLY = ('ground_truth',)

MODEL_HELP = '''
# モデル（NN）の入出力。モデルの入力 x と出力 y は、ここに書いた順に並びます。
# 書式は「信号名.メッセージのフィールド」。上で選んだ信号だけ使えます。
#   例  odom.pose.pose.position.x          duck_bridge のオドメトリの位置 x m
#       odom.pose.pose.orientation.yaw     姿勢の四元数から求めたヨー角 rad（yaw は SDK が計算）
#       odom.twist.twist.linear.x          前後の速度 m/s（機体座標）
#       target.x                           /microduck/goal の x（目標点。train.py の envs.set で与える）
#       imu.angular_velocity.z             角速度 rad/s
#       joints.position.7                  関節角 rad。配列は最後に .番号（7 は head_yaw）
#       velocity.linear.x                  出力: 前後の速度指令 m/s（duck_bridge が ±0.4 に制限）
#       head.data.2                        出力: 頭のヨー rad（cmd_head の 4 値のうち 3 番目。ほかは 0 を送る）
#       mouth.data                         出力: 口の開き 0〜1
# 学習用 SIM が値を作る入力は odom、pose、imu、joints、applied です。target などほかの入力は train.py から envs.set() で与えます。
# 学習用 SIM を動かせる出力は velocity、head、mouth です（どれも duck_bridge 経由。robotd の安全機能はそのまま働きます）。
'''

TRAIN_HELP = """学習の方法を書くファイル。課題、報酬、重みの探し方をここで決めます。

duck train NAME が train(run) を呼びます。train(run) は学習した Model（model.py）を返します。
SDK はそれを model.onnx に書き出して保存します。
evaluate(model, run) を書くと、戻り値（dict）が manifest.json の evaluation に記録されます。
  run.envs()              選んだシミュレーター（training.json の engine）のダックを、並列数ぶん同時に進める環境
  run.envs('surrogate')   robotd SIM の速度応答に合わせた軽いモデル（物理ではない）。速いので最初の学習に向きます
  run.envs('mujoco')      MuJoCo の 2 足の物理と純正の歩行ポリシー。GPU があれば GPU でまとめて計算
  run.parallel            並列数（training.json の parallel、または duck train --parallel N）
  run.device              'cpu' か 'gpu'。実際に使う装置（gpu を指定しても GPU が使えない環境では 'cpu'）
  run.torch_device        GPU で計算するときの torch.device。大きなモデルを Model().to(run.torch_device) のように置くとき
  run.seed                乱数の初期値
  run.log(...)            metrics.jsonl に 1 行記録
envs の使い方。値はどれも、ダックごとに 1 行の配列です（envs.count 行）
  envs.reset(x, y, yaw)   立った姿勢で試行を始める位置 m と向き rad。数値 1 個か、長さ envs.count の配列
  envs.set('target', x=..., y=...)  学習用 SIM が作らない入力（odom、pose、imu、joints、applied 以外）を与える
  envs.observe()          モデルの入力 x。形 (envs.count, 入力数)（numpy の float32。io.yaml の model.inputs の順）
  envs.act(y)             モデルの出力 y（形 (envs.count, 出力数)）を duck_bridge 経由で送る（0.3 秒以上送らないと止まる）
  envs.step(dt)           全部のダックを dt 秒進める（robotd の 20 ms 周期の整数倍）
  envs.stop()             停止（速度 0）
  envs.x、envs.y、envs.yaw  真の位置 m と向き rad。報酬に使えます
  envs.vx、envs.wz        前後の速度 m/s とヨー角速度 rad/s
  envs.fallen             転んだダックが True の配列（surrogate では転びません）
  envs.head_yaw           頭のヨー角 rad（関節の実際の角度）
  envs.mouth              送った口の開き 0〜1
"""

TRAIN_BODY = """    torch.manual_seed(run.seed)  # 同じ seed なら最初の重みも同じ
    model = Model()  # 小さなモデルは CPU に置く（入力と出力は numpy。SIM が GPU でも、このほうが速い）
    rng = np.random.default_rng(run.seed)
    population = 24
    search(run, model, run.envs('surrogate', population*TRIALS), generations=20, population=population, sigma=0.6, rng=rng)
    if run.engine != 'surrogate':  # 物理シミュレーターで仕上げる
        # run.envs() は training.json の parallel 匹。8 候補で等分するので、parallel は 8 の倍数にします
        search(run, model, run.envs(), 3, population=8, sigma=0.1, rng=rng)
    return model"""


# ------------------------------------------------------------------ io.yaml and training starters

# The model of a training project is called every DT of train.py (duck_app/train.py: 0.1 s), so its
# first timer starts at the same period. Apps without a model keep the common default.
TRAINING_TIMERS = {'control': '100  # train.py の DT（0.1 s）と同じ周期でモデルを呼ぶ'}


def io_template(training):
    return app_io.io_template(training, ROBOT, MODEL_HELP, TRAINING_TIMERS if training else None)


def parse(path):
    return app_io.parse(path, ROBOT)


def require_model(path):
    return app_io.require_model(path, ROBOT)


def check_training(selected, model):
    """The io.yaml model must use signals the training engines produce or that train.py sets."""
    for field in model['inputs']:
        if field.signal in SIM_ONLY:
            raise ValueError(f'{field.text}: {field.signal} は SIM の評価用で、実機にはありません。モデルの入力には使えません')
    used = {f.signal for f in model['outputs']}
    if not used <= set(OUTPUTS):
        raise ValueError('学習用 SIM が扱える出力は ' + '、'.join(OUTPUTS) + ' です（duck_bridge 経由の速度・頭・口）: '
                         + '、'.join(sorted(used - set(OUTPUTS))))
    for field in model['outputs']:
        path = '.'.join(field.path)
        if field.signal == 'velocity' and (path not in OUTPUTS['velocity'] or field.index is not None):
            raise ValueError(f'{field.text}: velocity で使えるのは linear.x、linear.y、angular.z です')
        if field.signal == 'head' and (path != 'data' or field.index is None or field.index > 3):
            raise ValueError(f'{field.text}: head.data.0〜head.data.3（首のピッチ、頭のピッチ、ヨー、ロール rad）を使ってください')
        if field.signal == 'mouth' and (path != 'data' or field.index is not None):
            raise ValueError(f'{field.text}: mouth.data（0 閉〜1 開）を使ってください')
    if 'velocity' not in used:
        raise ValueError('モデルの出力に velocity（microduck/cmd_vel）がありません。歩かせる出力を 1 つは入れてください')


def generate_training(folder):
    """Create or refresh model.py and train.py from io.yaml, keeping user regions."""
    selected, model = require_model(folder/'io.yaml')
    check_training(selected, model)
    files = app_io.model_starters(model, CLI, TRAIN_HELP, TRAIN_BODY, TEMPLATE, robot_word='ダック')
    return app_io.write_generated(folder, files, False, CLI)


# ------------------------------------------------------------------ apps

def generate_app(folder, check=False):
    return app_io.generate_app(folder, check, ROBOT, TEMPLATE, array_sizes=ARRAY_SIZES)


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def reference_header(xs, ys):
    """model_reference.hpp: the PyTorch inputs/outputs of training, checked by the program's --self-test."""
    rows = lambda a: ',\n'.join('    {' + ', '.join(f'{float(v):.9e}f' for v in row) + '}' for row in a)
    return '\n'.join([
        '// 学習結果（reference.npz）から自動生成。このファイルに自分で書く場所はありません。',
        '// 学習時に PyTorch が出した入出力です。プログラムを --self-test で起動すると、model.c の計算と照合します。',
        '#pragma once', '#define DUCK_MODEL_REFERENCE 1', '#include "model.hpp"', '#include <cmath>', '#include <cstdio>', '',
        'namespace model_reference {', f'inline constexpr int rows = {len(xs)};',
        f'inline const float x[rows][model::inputs] = {{\n{rows(xs)}}};',
        f'inline const float y[rows][model::outputs] = {{\n{rows(ys)}}};', '',
        'inline bool check() {', '    float worst = 0;',
        '    for (int r = 0; r < rows; ++r) {',
        '        float out[model::outputs];', '        model::forward(x[r], out);',
        '        for (int i = 0; i < model::outputs; ++i) {',
        '            const float diff = std::fabs(out[i] - y[r][i]);',
        '            if (!(diff <= worst)) worst = diff;  // NaN counts as the worst',
        '        }', '    }',
        f'    const bool ok = worst <= {TOLERANCE:g}f;',
        '    std::printf("self-test: %s (%d samples, max difference %.2g)\\n", ok ? "ok" : "FAILED", rows, worst);',
        '    return ok;', '}', '}', ''])


def convert(run):
    """model.c, model.hpp and the reference header of a training result, checked against PyTorch."""
    import numpy as np
    import onnx_c
    manifest = json.loads((run/'manifest.json').read_text())
    if manifest.get('robot') != ROBOT:
        raise ValueError(f'{run}: Microduck の学習結果ではありません')
    for name, digest in manifest['files'].items():
        if not (run/name).is_file() or _digest(run/name) != digest:
            raise ValueError(f'{run/name}: 学習時から変更されています')
    source = onnx_c.convert(run/'model.onnx')
    hpp = onnx_c.header(manifest['io']['inputs'], manifest['io']['outputs'])
    with np.load(run/'reference.npz', allow_pickle=False) as reference:
        xs, expected = reference['x'], reference['y']
    actual = onnx_c.run(source, hpp, xs, expected.shape[1])
    error = np.abs(actual - expected).max(axis=1)
    worst = int(error.argmax())
    if not np.isfinite(actual).all() or error[worst] > TOLERANCE:
        raise ValueError('生成した C のコードの出力が、学習時の PyTorch の出力と一致しません。\n'
                         'model.py の forward() で、テンソルの値によって if や for の回数を変えていないか確認してください'
                         '（分岐は torch.where で書きます）。\n'
                         f'  入力 x   {xs[worst].tolist()}\n  PyTorch  {expected[worst].tolist()}\n  C        {actual[worst].tolist()}')
    return source, hpp, reference_header(xs[:REFERENCE_ROWS], expected[:REFERENCE_ROWS]), float(error.max()), manifest


def export_app(run, dest, io=None, out=print):
    """Put the trained model and the code generated from io.yaml into an app folder. User regions stay."""
    code, hpp, reference, error, manifest = convert(run)
    source = run/'io.yaml'
    if io is not None:
        _, model = require_model(io)
        if app_io.describe(model) != manifest['io']:
            raise ValueError(f'{io}: model は学習時と同じにしてください（変えられるのはトピック名と追加の信号です）')
        source = io
    cmake = dest/'CMakeLists.txt'
    if not cmake.is_file():
        shutil.copyfile(TEMPLATE/'CMakeLists.txt', cmake)
    if Path(source).resolve() != (dest/'io.yaml').resolve():
        shutil.copyfile(source, dest/'io.yaml')
    (dest/'model.c').write_text(code)
    (dest/'model.hpp').write_text(hpp)
    (dest/'model_reference.hpp').write_text(reference)
    info = generate_app(dest)
    record = dict(version=VERSION, robot=ROBOT, training=run.name, parameters=manifest['parameters'], io=manifest['io'],
                  topics=info['topics'], engine=manifest['engine'], device=manifest['device'], seed=manifest['seed'],
                  evaluation=manifest['evaluation'], pytorch_c_max_difference=error,
                  onnx_sha256=manifest['files']['model.onnx'], files={name: _digest(dest/name) for name in MODEL_FILES})
    (dest/'model.json').write_text(json.dumps(record, indent=2, ensure_ascii=False) + '\n')
    out(f'model.onnx を onnx2c で model.c に変換しました。学習時の PyTorch の出力と一致しています（最大差 {error:.2g}）')
    return info


def verify_app(folder):
    """The model files of an inference app must still be the generated ones."""
    record = json.loads((folder/'model.json').read_text())
    if record.get('version') != VERSION or record.get('robot') != ROBOT or any(
            not (folder/name).is_file() or _digest(folder/name) != digest for name, digest in record['files'].items()):
        raise ValueError(f'{folder.name}: model.c、model.hpp か model_reference.hpp が学習結果と違います。'
                         'モデルを変えるときは学習用プロジェクトを直して学習し、duck project new --from で作り直してください。')
    _, model = require_model(folder/'io.yaml')
    if app_io.describe(model) != record['io']:
        raise ValueError(f'{folder.name}: io.yaml の model が学習時と違います。変えられるのはトピック名と追加の信号です。')
    return record


# ------------------------------------------------------------------ CMakeLists.txt template versions

CMAKE = 'CMakeLists.txt'
CMAKE_VERSION = 1
CMAKE_MARK = re.compile(r'^# duck-app-template (\d+)\b.*$', re.M)
# Byte-identical copies of earlier templates, by SHA-256, and the edits from version n-1 to n as
# (old text, new text, required). Version 1 is the first: both are empty until the template changes.
CMAKE_KNOWN = {}
CMAKE_STEPS = {}


def cmake_template():
    return (TEMPLATE/CMAKE).read_text()


def cmake_state(folder):
    """('current'|'missing'|'template'|'patch'|'manual', version, new text or None). See app_io.cmake_state."""
    path = folder/CMAKE
    if not path.is_file():
        return 'missing', None, cmake_template()
    text = path.read_text()
    mark = CMAKE_MARK.search(text)
    digest = hashlib.sha256(text.encode()).hexdigest()
    version = int(mark[1]) if mark else CMAKE_KNOWN.get(digest)
    if text == cmake_template() or (mark and version >= CMAKE_VERSION):
        return 'current', version, None
    if digest in CMAKE_KNOWN:
        return 'template', version, cmake_template()
    if version is None:
        return 'manual', None, None  # not made from a duck-app template (e.g. a samples/microduck-app copy)
    new = text
    for step in range(version + 1, CMAKE_VERSION + 1):
        for old, replacement, required in CMAKE_STEPS.get(step, ()):
            if replacement in new:
                continue
            if new.count(old) == 1:
                new = new.replace(old, replacement)
            elif required:
                return 'manual', version, None
    new = re.sub(r'^(# duck-app-template )\d+', rf'\g<1>{CMAKE_VERSION}', new, count=1, flags=re.M)
    return 'patch', version, new


def migrate_cmake(folder, replace=False, dry_run=False, out=print):
    """duck project migrate: bring CMakeLists.txt to the current template. True when current afterwards."""
    state, version, new = cmake_state(folder)
    path = folder/CMAKE
    if state == 'current':
        out(f'{path} は最新のひな形（版 {CMAKE_VERSION}）です。変更はありません。')
        return True
    if state == 'manual' and not replace:
        out(f'{path} は duck-app のひな形（版 {CMAKE_VERSION}）から自動では更新できません'
            f'（{"版の行がありません" if version is None else f"版 {version} から編集されています"}）。\n'
            f'  duck project migrate {folder.name} --replace  で、今のファイルを .bak に残して新しいひな形に置き換えます。'
            '自分の変更は .bak から移してください。')
        return False
    if state == 'manual':
        new = cmake_template()
    old = path.read_text() if path.is_file() else ''
    diff = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f'{CMAKE}（今）', f'{CMAKE}（更新後）'))
    if dry_run:
        out(diff.rstrip('\n') or '変更はありません。')
        out(f'（--dry-run なので書き込んでいません。更新するには duck project migrate {folder.name}'
            + (' --replace' if state == 'manual' else '') + '）')
        return False
    saved = app_io.backup(path) if path.is_file() else None
    path.write_text(new)
    out(f'{path} を版 {CMAKE_VERSION} のひな形に更新しました。' + (f'元の内容は {saved.name} にあります。' if saved else ''))
    return True


def check_cmake(folder, command, out=print):
    """At build: write a missing or unedited older template, warn about anything else."""
    state, version, _ = cmake_state(folder)
    if state in ('missing', 'template'):
        return migrate_cmake(folder, out=out)
    if state == 'current':
        return True
    out(f'警告: {folder/CMAKE} は今の duck-app のひな形（版 {CMAKE_VERSION}）ではありません。{command} はこのまま続けます。'
        f'duck project migrate {folder.name} で更新できます。')
    return False
