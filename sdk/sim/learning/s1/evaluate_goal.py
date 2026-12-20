"""Evaluate the saved S1 goal ONNX on held-out planar, Isaac or MuJoCo episodes without loading project code."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from types import SimpleNamespace

import numpy as np

import s1_learning as learning

from ppo_task import RADIUS, DURATION, SEED, transfer_tasks

DT = .05
STRESS = dict(observation_noise=.02, action_delay=[0, 3], friction=[.3, 1.], mass=[.8, 1.5], drive_force=[.3, 1.])


def load_goal(path, engine='mujoco'):
    """Verify export integrity, interface and PyTorch parity before starting the simulator."""

    manifest = learning.load(path)
    for name in ('model.onnx', 'reference.npz', 'io.yaml'):
        if name not in manifest['files']:
            raise ValueError(f'manifest.json に {name} のハッシュがありません')
    _, model = learning.app_io.require_model(path/'io.yaml')
    io = learning.app_io.describe(model)
    learning.app_io.check_goal_interface(model)
    if io != manifest['io']:
        raise ValueError('goal の入出力（pose と target から velocity.linear.x, y）が必要です')
    data = (path/'model.onnx').read_bytes()
    if engine == 'isaac':
        # The Isaac image ships ONNX itself, without the separate ORT package.
        import onnx
        from onnx.reference import ReferenceEvaluator
        graph = onnx.load_model_from_string(data)
        onnx.checker.check_model(graph)
        for fields, size in ((graph.graph.input, 5), (graph.graph.output, 2)):
            if len(fields) != 1:
                raise ValueError('ONNX の入力と出力はそれぞれ 1 個です')
            tensor = fields[0].type.tensor_type
            if tensor.elem_type != onnx.TensorProto.FLOAT or [d.dim_value for d in tensor.shape.dim] != [1, size]:
                raise ValueError(f'ONNX の入出力は float32 の [1, {size}] を想定しています')
        key = graph.graph.input[0].name
        session = ReferenceEvaluator(graph)
        runtime = dict(onnx_reference=onnx.__version__)
    else:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        session = ort.InferenceSession(data, options, providers=['CPUExecutionProvider'])
        for fields, size in ((session.get_inputs(), 5), (session.get_outputs(), 2)):
            if len(fields) != 1 or fields[0].type != 'tensor(float)' or fields[0].shape != [1, size]:
                raise ValueError(f'ONNX の入出力は float32 の [1, {size}] を想定しています')
        key = session.get_inputs()[0].name
        runtime = dict(onnxruntime=ort.__version__)

    def infer(observations):
        # The C export and the ONNX have a static batch size of one.
        return np.concatenate([session.run(None, {key: row[None]})[0] for row in observations])

    with np.load(path/'reference.npz', allow_pickle=False) as reference:
        x, y = reference['x'], reference['y']
    if (x.shape != (learning.SAMPLES, 5) or y.shape != (learning.SAMPLES, 2)
            or not np.isfinite(x).all() or not np.isfinite(y).all()):
        raise ValueError('reference.npz の形または数値が不正です')
    error = float(np.abs(infer(x) - y).max())
    if not np.isfinite(error) or error > learning.TOLERANCE:
        raise ValueError(f'学習時の PyTorch と ONNX の出力が一致しません（最大差 {error}）')
    return model, infer, dict(training_engine=manifest['engine'], model_sha256=manifest['files']['model.onnx'],
                              **runtime, reference_max_error=error)


def scenarios(seed, count, scenario='transfer'):
    rng = np.random.default_rng(seed)
    if scenario == 'transfer':
        yaw, angle, radius = transfer_tasks(count, seed)
        return np.zeros(count), np.zeros(count), yaw, radius*np.cos(angle), radius*np.sin(angle)
    if scenario != 'extended':
        raise ValueError(f'Unknown scenario: {scenario}')
    # Wider initial poses and goals used by the CEM goal example.
    x, y = rng.uniform(-.8, .8, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    radius = rng.uniform(.15, .85, count)
    angle = yaw + rng.uniform(-np.pi, np.pi) + np.arange(count)*2*np.pi/count
    return x, y, yaw, x + radius*np.cos(angle), y + radius*np.sin(angle)


def rollout(env, infer, starts):
    """A first hit terminates the trial. A collision on the same tick takes precedence."""
    x, y, yaw, gx, gy = starts
    env.reset(x, y, yaw)
    env.set('target', x=gx, y=gy)
    total = round(DURATION/DT)
    poses = np.empty((total+1, env.count, 3))
    poses[0] = np.stack((env.x, env.y, env.yaw), axis=1)
    # Record actual network inputs including per-step sensor noise, before the action delay.
    observations = np.zeros((total, env.count, 5), dtype=np.float32)
    commands = np.zeros((total, env.count, 2), dtype=np.float32)
    active = np.ones(env.count, dtype=bool)
    steps = np.zeros(env.count, dtype=int)
    contact = np.zeros(env.count, dtype=bool)
    for t in range(total):
        observed = env.observe()[active]
        if not np.isfinite(observed).all():
            raise ValueError('SIM の観測値が有限ではありません')
        observations[t, active] = observed
        actions = infer(observed)
        if actions.shape != (len(observed), 2) or not np.isfinite(actions).all():
            raise ValueError('ONNX の出力の形または数値が不正です')
        commands[t, active] = actions
        env.act(commands[t])
        env.step(DT)
        poses[t+1] = poses[t]
        poses[t+1, active] = np.stack((env.x, env.y, env.yaw), axis=1)[active]
        if not np.isfinite(poses[t+1]).all():
            raise ValueError('SIM の姿勢が有限ではありません')
        steps += active
        contact |= active & env.contact
        distance = np.hypot(gx - poses[t+1, :, 0], gy - poses[t+1, :, 1])
        active &= ~contact & (distance > RADIUS)
        if not active.any():
            break
    env.stop()
    success = ~contact & (distance <= RADIUS)
    trace = dict(pose=poses[:t+2], observation=observations[:t+1], command=commands[:t+1],
                 steps=steps, success=success, contact=contact)
    metrics = dict(successes=int(success.sum()), contacts=int(contact.sum()), timeouts=int(active.sum()),
                   success_rate=float(success.mean()), mean_terminal_distance_m=float(distance.mean()),
                   mean_episode_s=float(steps.mean()*DT),
                   mean_time_to_goal_s=float(steps[success].mean()*DT) if success.any() else None)
    return metrics, trace


def evaluate(path, engine, episodes, seed, output=None, scenario='transfer'):
    if not 1 <= episodes <= 256 or seed < 0:
        raise ValueError('--episodes は 1〜256、--seed は 0 以上の整数にしてください')
    model, infer, provenance = load_goal(path, engine)
    starts = scenarios(seed, episodes, scenario)
    trace = dict(target=np.stack(starts[-2:], axis=1), dt=DT)
    report = dict(**provenance, engine=engine, scenario=scenario, episodes_per_condition=episodes, seed=seed, dt_s=DT,
                  timeout_s=DURATION, success_radius_m=RADIUS, stress_settings=STRESS)
    if engine == 'mujoco':
        import mujoco
        report['mujoco'] = mujoco.__version__
    settings = SimpleNamespace(engine=engine, seed=seed, parallel=episodes, physics_generations=0)
    run = learning.Run(settings, model, None)
    try:
        for label, randomize in [('nominal', False), ('stress', STRESS)]:
            start = time.monotonic()
            report[label], arrays = rollout(run.envs(randomize=randomize), infer, starts)
            report[label]['wall_s'] = round(time.monotonic()-start, 4)
            trace.update({f'{label}_{key}': value for key, value in arrays.items()})
    finally:
        run.close()
    if output is None:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
        output = path.parent.parent/'evaluation'/path.name/f'{engine}-{stamp}'
    # Isaac receives a fresh, user-owned bind mount. Never overwrite a previous evaluation.
    if engine != 'isaac' or not output.is_dir() or any(output.iterdir()):
        output.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(output/'trajectory.npz', **trace)
    report['trajectory_sha256'] = hashlib.sha256((output/'trajectory.npz').read_bytes()).hexdigest()
    (output/'summary.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    return output, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path)
    parser.add_argument('--engine', choices=('mujoco', 'planar', 'isaac'), default='mujoco')
    parser.add_argument('--episodes', type=int, default=64)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--scenario', choices=('transfer', 'extended'), default='transfer')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--json', action='store_true', help='要約の代わりに結果の JSON を出力（s1 workflow が使用）')
    args = parser.parse_args()
    if args.engine == 'isaac':
        import sys
        from isaaclab.app import AppLauncher
        sys.argv[1:] = []
        launcher = AppLauncher(headless=True, device='cpu')
    try:
        output, report = evaluate(args.result, args.engine, args.episodes, args.seed, args.output, args.scenario)
    except (ValueError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(dict(output=str(output), **report), indent=2) if args.json else summary(output, report), flush=True)
    if args.engine == 'isaac':
        launcher.app.close(skip_cleanup=True)


def summary(output, report):
    """Plain-language reading of the report; the full numbers stay in summary.json."""
    lines = [f'評価（{report["engine"]}、各条件 {report["episodes_per_condition"]} 回、'
             f'目標から {report["success_radius_m"]*100:.0f} cm 以内で成功、{report["timeout_s"]:g} 秒で打ち切り）']
    for label, title in (('nominal', '標準の条件'), ('stress', '摩擦・重さ・駆動力・遅れ・観測の雑音を変えた条件')):
        m = report[label]
        reach = '—' if m['mean_time_to_goal_s'] is None else f'{m["mean_time_to_goal_s"]:.1f} 秒'
        lines.append(f'  {title}: 成功 {m["successes"]}/{report["episodes_per_condition"]}'
                     f'（成功率 {m["success_rate"]*100:.0f}%）、壁に接触 {m["contacts"]}、時間切れ {m["timeouts"]}、'
                     f'到達までの平均 {reach}、最後の目標までの距離の平均 {m["mean_terminal_distance_m"]*100:.1f} cm')
    worst = min(report['nominal']['success_rate'], report['stress']['success_rate'])
    lines.append('  判定: ' + ('両方の条件で全回成功しました。アプリを作って SIM で動かせます。' if worst == 1 else
                              '成功率 90% 以上です。アプリを作って SIM で確かめられます。' if worst >= .9 else
                              '成功率が 90% 未満です。報酬や反復数を見直して、新しい名前で学習し直すことを勧めます。'))
    lines.append(f'  詳しい数値と軌跡: {output}/summary.json、trajectory.npz')
    return '\n'.join(lines)


if __name__ == '__main__':
    main()
