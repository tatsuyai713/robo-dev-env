"""物理 SIM と実機の関節ポリシーを接続する。観測と関節指令は機体の Policy.step に任せる。"""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
import control

# Isaac の標準イメージに含まれない依存だけを読み取り専用キャッシュから追加する。
if Path('/duck-ort/onnxruntime').is_dir():
    sys.path.insert(0, '/duck-ort')
source = Path(__file__).resolve().parents[3]/'robot/microduck/nodes/policy.py'
spec = importlib.util.spec_from_file_location('microduck_device_policy', source)
device = importlib.util.module_from_spec(spec)
spec.loader.exec_module(device)


def filename(stage):
    return 'joint_policy.onnx' if stage == 'walk' else stage+'.onnx'


def export(policy, folder, stage, model):
    """保存した各段階を単独で実行できるようにする。推論時はチェックポイントを読まない。"""
    import onnx
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        policy.export(work)
        path = work/'joint_policy.onnx'
        net = onnx.load(path)
        meta = {item.key: item.value for item in net.metadata_props}
        meta.update(joint_names=','.join(control.JOINTS), default_joint_pos=','.join(map(str, control.HOME)))
        if not hasattr(model, 'COMMAND_LIMIT'):
            meta.update(layout='seated-v1', mouth='policy', sit=json.dumps(model.SIT.tolist()),
                        limits=json.dumps(np.r_[model.LIMIT, [.8, .8, 1., .6, .5], model.LIMIT].tolist()))
            if policy.prior is not None:
                meta['prior'] = json.dumps(policy.prior.tolist())
        if hasattr(model, 'INITIAL_ANGLES'):
            meta.update(initial_angles=json.dumps(model.INITIAL_ANGLES.tolist()), initial_height=str(model.START_HEIGHT))
        onnx.helper.set_model_props(net, meta)
        onnx.checker.check_model(net)
        onnx.save(net, folder/filename(stage))
        if stage == 'walk':
            (work/'reference.npz').replace(folder/'reference.npz')


class Controller:
    def __init__(self, path, command, hold_heading=False):
        self.policy = device.Policy(path, hold_heading=hold_heading)
        self.command = command.tolist()
        self.samples = []

    def step(self, quat, gyro, joints, velocities):
        if len(quat) != 1:
            raise ValueError('関節の再生は 1 台ずつ実行してください')
        # IMU の代わりに物理エンジンの姿勢から重力方向を測る。順序は機体と同じ wxyz。
        w, x, y, z = quat[0]
        gravity = [float(2*(w*y-x*z)), float(-2*(y*z+w*x)), float(2*(x*x+y*y)-1)]
        sample = dict(names=control.JOINTS, home=control.HOME, command=self.command,
                      imu=dict(quat=quat[0].tolist(), gyro=gyro[0].tolist(), gravity=gravity),
                      joints=joints[0].tolist(), velocities=velocities[0].tolist())
        result = self.policy.step(sample)
        self.samples.append(sample)
        return np.array([result['targets']])


def evaluate(sim, policies, command, ticks):
    """複数の学習候補をそれぞれ単体の機体用 ONNX として閉ループ評価する。"""
    with tempfile.TemporaryDirectory() as tmp:
        agents = []
        for candidate in policies:
            candidate.export(Path(tmp))
            agents.append(Controller(Path(tmp)/filename('walk'), command))

    class Batch:
        def step(self, *state):
            return np.concatenate([agent.step(*(x[i:i+1] for x in state))
                                   for i, agent in enumerate(agents)])

    return sim.run(np.empty((len(agents), 0)), ticks, policy=Batch())
