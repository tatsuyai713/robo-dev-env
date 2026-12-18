#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export MUJOCO_GL=disable OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
out=dev-env/artifacts/ci
mkdir -p "$out"
run=$(mktemp -d "$out/train.XXXXXXXX")
mkdir "$run/project"
cp sdk/policy/s1_app/examples/goal/io.yaml sdk/policy/s1_app/examples/ppo/{model,task,reward,train}.py "$run/project/"
python3 sdk/sim/learning/s1/s1_learning.py "$run/project" --output "$run/model" \
    --engine mujoco --parallel 8 --device cpu --seed 43 --iterations 2
python3 sdk/sim/learning/s1/evaluate_goal.py "$run/model" --engine mujoco --episodes 8 --output "$run/evaluation"
python3 - "$run" <<'PY'
import json, sys
from pathlib import Path
run = Path(sys.argv[1])
model = json.loads((run/'model/manifest.json').read_text())
report = json.loads((run/'evaluation/summary.json').read_text())
assert model['algorithm'] == 'ppo' and model['iterations'] == 2
assert report['model_sha256'] == model['files']['model.onnx']
for case in ['nominal', 'stress']:
    assert sum(report[case][k] for k in ('timeouts', 'contacts', 'successes')) == 8
PY
mkdir "$run/duck"
cp sdk/policy/duck_app/examples/goal/{io.yaml,model.py} sdk/policy/duck_app/examples/ppo/{task,reward,train}.py "$run/duck/"
python3 sdk/sim/learning/microduck/duck_learning.py "$run/duck" --output "$run/duck_model" \
    --engine mujoco --parallel 8 --device cpu --seed 43 --iterations 2
PYTHONPATH="sdk/policy:sdk/sim/learning/s1" python3 - "$run" <<'PY'
import json, sys
from pathlib import Path
import duck_app_io
import s1_learning

run = Path(sys.argv[1])
for name, convert in [('model', s1_learning.convert), ('duck_model', duck_app_io.convert)]:
    # Both SDK converters compile model.c with model.hpp, execute it and compare every reference row.
    *_, error, manifest = convert(run/name)
    if manifest['algorithm'] != 'ppo' or manifest['iterations'] != 2 or manifest['evaluation']['episodes'] != 8:
        raise ValueError(f'Unexpected training result for {name}')
    record = dict(model=name, sha256=manifest['files']['model.onnx'], c_max_error=error)
    print(record)
    (run/name/'c_check.json').write_text(json.dumps(record, indent=2)+'\n')
PY
