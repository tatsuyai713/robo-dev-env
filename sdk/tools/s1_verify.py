"""Check trained S1 goal models without loading user app code or publishing commands."""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

SDK = Path(__file__).resolve().parents[1]
ROOT = Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent
RESULTS = ROOT/'workspace/s1/results'
sys.path.insert(0, str(SDK/'sim/learning/s1'))
import s1_learning as learning
import app_io
import onnx_c


def prepare(run, folder):
    manifest = learning.load(run)
    if not {'model.onnx', 'reference.npz', 'io.yaml'} <= manifest['files'].keys():
        raise ValueError('Missing training file digests')
    _, model = app_io.require_model(run/'io.yaml')
    app_io.check_goal_interface(model)
    if app_io.describe(model) != manifest['io']:
        raise ValueError('Training interface mismatch')
    digest = manifest['files']['model.onnx']
    with np.load(run/'reference.npz', allow_pickle=False) as ref:
        x, y = ref['x'], ref['y']
        for values, width in ((x, 5), (y, 2)):
            if (values.shape != (learning.SAMPLES, width) or values.dtype != np.float32
                    or not np.isfinite(values).all()):
                raise ValueError('Invalid PyTorch reference vectors')
        rows = ['{' + ','.join(float(v).hex()+'f' for v in row) + '}' for row in np.column_stack((x, y))]
    (folder/'reference.hpp').write_text(
        f'constexpr char digest[] = "{digest}";\nconstexpr float tolerance = {learning.TOLERANCE}f;\n'
        'constexpr float samples[][7] = {\n' + ',\n'.join(rows) + '\n};\n')
    (folder/'model.c').write_text(onnx_c.convert(run/'model.onnx'))
    (folder/'model.hpp').write_text(onnx_c.header(app_io.GOAL_INPUTS, app_io.GOAL_OUTPUTS))
    shutil.copyfile(Path(__file__).with_suffix('.cpp'), folder/'main.cpp')
    if learning.load(run) != manifest:
        raise ValueError('Training result changed during conversion')
    return digest


def offline(folder):
    for command in (['gcc', '-std=c99', '-O1', '-c', 'model.c'],
                    ['g++', '-std=c++17', '-O1', '-DVERIFY_OFFLINE', 'main.cpp', 'model.o', '-lm', '-o', 'verify']):
        subprocess.run(command, cwd=folder, check=True)
    return subprocess.check_output(['./verify'], cwd=folder, text=True, timeout=30)


def build_arm(folder):
    (folder/'CMakeLists.txt').write_text(app_io.cmake_template())
    (folder/'signals.cmake').write_text('set(ROBOT_SIGNAL_LIBS geometry_msgs nav_msgs std_msgs)\n'
                                       'set(ROBOT_MODEL_SOURCES model.c)\n')
    return Path(subprocess.check_output([SDK/'build', folder, '--target', 's1-zenoh'],
                                        text=True).splitlines()[-1])


def device(bundle):
    import s1_onboard
    import s1_once
    if not s1_onboard.via_wifi():
        raise ValueError('s1 verify は Wi-Fi 専用です')
    uid = subprocess.check_output([sys.executable, '-B', SDK/'robot/s1/wifi/units.py', 'resolve'], text=True).strip()
    with s1_once.launch(bundle, uid) as app:
        deadline = time.monotonic() + 30
        while (status := app.poll()) is None:
            if time.monotonic() > deadline:
                raise TimeoutError('Odometry timeout')
            time.sleep(.1)
        if status:
            raise RuntimeError(f'Verifier exited with {status}: {app.log()}')
        return app.log()


def receipt(log, digest, sim):
    rows = [line.split() for line in log.splitlines() if line.startswith('S1_VERIFY ')]
    if len(rows) != 1 or len(rows[0]) != (4 if sim else 8):
        raise ValueError('Missing or invalid verifier receipt')
    _, actual, error, count, *timing = rows[0]
    if digest != actual or int(count) != (0 if sim else 200) or not 0 <= float(error) <= learning.TOLERANCE:
        raise ValueError('Unexpected model digest, reference error or sample count')
    result = dict(mode='sim' if sim else 'wifi', drive=False, model_sha256=digest, vectors=learning.SAMPLES,
                  max_error=float(error), live=int(count))
    if not sim:
        hz, median, p95, worst = map(float, timing)
        if not (0 < hz < math.inf and 0 <= median <= p95 <= worst < math.inf):
            raise ValueError('Invalid timing measurements')
        result.update(hz=hz, median_us=median, p95_us=p95, max_us=worst)
    return result


def main():
    parser = argparse.ArgumentParser(description='S1 目標追従モデルの静止推論。速度指令は送りません。')
    parser.add_argument('name')
    parser.add_argument('--sim', action='store_true', help='PC 上で C++ の参照値試験のみを実行')
    args = parser.parse_args()
    if not re.fullmatch('[a-z][a-z0-9_-]{0,48}', args.name):
        parser.error('Invalid training name')
    run = RESULTS/'training'/args.name
    sessions = RESULTS/'sessions'/args.name
    sessions.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=sessions, prefix='.verify-') as path:
        folder = Path(path)
        digest = prepare(run, folder)
        log = offline(folder)
        result = receipt(log, digest, True)
        if not args.sim:
            log = device(build_arm(folder))
            result = receipt(log, digest, False)
    output = sessions/datetime.now().strftime('verify-%Y%m%d-%H%M%S-%f')
    output.mkdir()
    (output/'app.log').write_text(log)
    report = json.dumps(result, ensure_ascii=False, indent=2)
    (output/'report.json').write_text(report+'\n')
    print(report, output/'report.json', sep='\n')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f's1 verify: {error}')
