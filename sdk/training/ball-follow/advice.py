"""What run prints when a training result fails the export gate: the settings it was trained with
and the next thing to try (never the settings just used). Usage: advice.py RESULT_FOLDER"""
import json
from pathlib import Path
import sys

EX = '/robo-dev-env/sdk/training/ball-follow'
folder = Path(sys.argv[1])
name = folder.name
try:
    data = json.loads((folder/'plan.json').read_text())
except (OSError, ValueError):
    data = {}
engine = data.get('engine', 'mujoco')
seed = data.get('seed', 43)
iterations, parallel = data.get('iterations'), data.get('parallel')
eula = 'ACCEPT_EULA=Y ' if engine == 'isaac' else ''
print(f'\nこの学習結果の設定: 学習名 {name}、エンジン {engine}、並列 {parallel}、反復 {iterations}、シード {seed}')
print('次に試すこと:')
more = '' if (iterations or 0) >= 48 else ' --iterations 48'
if parallel and parallel != (36 if engine == 'isaac' else 12):
    more += f' --parallel {parallel}'  # keep a smaller count chosen for GPU memory
print(f'  シードを変えて、新しい学習名で学習し直します（同じシードでは同じ結果になります）{"。反復は 48 にします" if (iterations or 0) < 48 else ""}:')
print(f'  {eula}bash {EX}/sim.sh train 新しい学習名 --engine {engine} --seed {seed+1}{more}')
print(f'  それでも通らなければ --seed {seed+2} のように、別のシードで試します。')
