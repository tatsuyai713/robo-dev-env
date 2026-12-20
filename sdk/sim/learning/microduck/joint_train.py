"""関節指令の学習と再実行。学習済み歩行器や robotd の補助は使いません。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time

import numpy as np
import physics
import joint_world
import control

CONTROL_HZ = round(1 / control.TICK)


def joint_targets(model, weights, ticks):
    commands = model.targets(weights, ticks)
    if commands.shape != (len(weights), ticks, len(control.JOINTS)) or not np.isfinite(commands).all():
        raise ValueError('targets は [台数, 時刻, 15 関節] の有限な角度を返してください')
    return commands


class Mujoco:
    def __init__(self, count, model, objects=()):
        self.model = model
        import mujoco as mj
        from mujoco import rollout
        # 足首の高さを報酬に使うため、元の XML を変更せず左右に位置センサーを追加します。
        spec = mj.MjSpec.from_file(str(physics.SCENE))
        joint_world.add_mujoco(spec, mj, objects)
        for name in ('ankle_left', 'ankle_right'):
            spec.add_sensor(type=mj.mjtSensor.mjSENS_FRAMEPOS, objtype=mj.mjtObj.mjOBJ_BODY, objname=name)
        m = self.m = spec.compile()
        m.opt.timestep = physics.TIMESTEP
        ix = self.ix = physics.Indices(m)
        d = mj.MjData(m)
        d.qpos[ix.trunk+2] = .06
        d.qpos[ix.qpos] = model.SIT
        state = mj.mjtState.mjSTATE_FULLPHYSICS
        self.start = np.empty(mj.mj_stateSize(m, state))
        mj.mj_getState(m, d, self.start, state)
        n = min(os.cpu_count() or 1, count, 12)
        self.pool = rollout.Rollout(nthread=n)
        self.data = [mj.MjData(m) for _ in range(n)]

    def create_camera(self):
        from joint_camera import MujocoCamera
        return MujocoCamera(self.m)

    def run(self, weights, ticks, camera=None):
        targets = joint_targets(self.model, weights, ticks)
        n = len(weights)
        state = np.tile(self.start, (n, 1))
        body = np.empty((n, ticks, 7))
        feet = np.empty((n, ticks, 2, 3))
        # モデル出力は control.JOINTS 順です。物理エンジン固有の順に並べ直します。
        order = np.argsort(self.ix.actuators)
        for tick in range(ticks):
            # FULLPHYSICS は時刻、位置・姿勢、速度の順。直立付近では 2*qy を前傾角に近似できます。
            pitch = 2*state[:, 1+self.ix.trunk+5]
            rate = state[:, 1+self.m.nq+self.ix.trunk_dof+4]
            self.model.balance(targets[:, tick], weights[:, 20:], pitch, rate, tick)
            ctrl = targets[:, tick, :][:, order][:, None].repeat(physics.SUBSTEPS, axis=1)
            states, sensors = self.pool.rollout(self.m, self.data, state, ctrl)
            state = states[:, -1].copy()
            if camera is not None:
                camera.sample(tick, state[0])
            body[:, tick] = state[:, 1+self.ix.trunk:8+self.ix.trunk]
            feet[:, tick] = sensors[:, -1, -6:].reshape(n, 2, 3)
        self.commands = targets
        return body, feet


class Isaac:
    """PhysX にも同じ順序で角度を渡します。初期状態は既定の立位から座位に上書きします。"""
    engine = 'isaac'

    def __init__(self, count, device, model, objects=()):
        self.model = model
        import torch
        from isaac_bodies import World
        self.objects = objects
        self.world = World(count, torch.device(device), direct_joints=True, objects=objects)
        robot = self.world.robot
        self.joints = [robot.joint_names.index(j) for j in control.JOINTS]
        self.feet = [robot.body_names.index('ankle_' + side) for side in ('left', 'right')]

    def create_camera(self):
        # 学習中は USD の描画用メッシュやカメラを用意しない。再生時だけ接続する。
        from joint_camera import IsaacCamera
        return IsaacCamera(self.world.robot, joint_world.isaac_mesh(self.objects))

    def run(self, weights, ticks, camera=None):
        import torch
        world = self.world
        r = world.robot
        n = len(weights)
        origins = world.scene.env_origins
        # 平地の CPU 版では World が各機体の衝突をグループごとに分離済み。
        # 単体再生と座標の精度をそろえ、配置場所による接触計算の丸め差を抑える。
        # 障害物のある場合は各環境に複製された物体の原点を保つ。
        if not self.objects and origins.device.type == 'cpu':
            origins = torch.zeros_like(origins)
        root = r.data.default_root_state.clone()
        root[:, 2] = .06
        root[:, :3] += origins
        root[:, 3:] = 0
        root[:, 3] = 1
        cmd = r.data.default_joint_pos.clone()
        cmd[:, self.joints] = torch.as_tensor(self.model.SIT, device=cmd.device, dtype=cmd.dtype)
        r.reset()
        r.write_root_state_to_sim(root)
        r.write_joint_state_to_sim(cmd, torch.zeros_like(cmd))
        r.set_joint_position_target(cmd)
        r.write_data_to_sim()
        world.sim.forward()
        r.update(physics.TIMESTEP)
        targets = joint_targets(self.model, weights, ticks)
        body = np.empty((n, ticks, 7))
        feet = np.empty((n, ticks, 2, 3))
        for tick in range(ticks):
            pitch = 2*r.data.root_link_quat_w[:n, 2]
            rate = r.data.root_ang_vel_b[:n, 1]
            self.model.balance(targets[:, tick], weights[:, 20:], pitch.cpu().numpy(), rate.cpu().numpy(), tick)
            cmd[:n, self.joints] = torch.as_tensor(targets[:, tick], device=cmd.device, dtype=cmd.dtype)
            r.set_joint_position_target(cmd)
            # 位置目標は次の制御周期まで保持し、物理だけを 5 ms ずつ進めます。
            r.write_data_to_sim()
            for _ in range(physics.SUBSTEPS):
                world.sim.step(render=False)
            r.update(physics.TIMESTEP * physics.SUBSTEPS)
            if camera is not None:
                camera.sample(tick, r.data)
            body[:, tick, :3] = (r.data.root_link_pos_w[:n] - origins[:n]).cpu().numpy()
            body[:, tick, 3:] = r.data.root_link_quat_w[:n].cpu().numpy()
            feet[:, tick] = (r.data.body_link_pos_w[:n, self.feet] - origins[:n, None]).cpu().numpy()
        self.commands = targets
        return body, feet


def metrics(body, feet):
    # 起立開始から 1 秒経過後の観測だけで歩行を判定します。
    start = CONTROL_HZ
    z = body[:, 2]
    upright = (z > .097) & (2*(body[:, 4]**2 + body[:, 5]**2) < .08)
    dx = body[-1, 0] - body[start, 0]
    delta = feet[start:, 0, 2] - feet[start:, 1, 2]
    # 足首の高低差が 4 mm を超えた側を記録。両足が並ぶ途中の微振動を除きます。
    side = np.sign(delta[np.abs(delta) > .004])
    swaps = int(np.count_nonzero(np.diff(side)))
    # 単発の振動は交替に数えず、同じ側が連続3標本で高いときだけ採用します。
    # 比較のため従来の交替数も残します。足首の高低差は接地の直接測定ではありません。
    high = np.where(np.abs(delta) > .004, np.sign(delta), 0)
    confirmed = np.flatnonzero((high[2:] != 0) & (high[2:] == high[1:-1]) &
                               (high[2:] == high[:-2])) + 2
    changes = np.flatnonzero(np.diff(high[confirmed])) + 1
    # 足踏みの前後で滑った距離だけで合格しないよう、最初の確定から最後の交替までを測ります。
    progress = 0.
    if changes.size:
        x = body[start:, 0]
        progress = x[confirmed[changes[-1]]] - x[confirmed[0]]
    standing = bool(upright[start:].all())
    walking = standing and dx > .10 and swaps >= 4 and changes.size >= 4 and progress > .10
    return dict(standing=standing, walking=bool(walking),
                sustained_ankle_alternations=int(changes.size),
                alternating_forward_m=round(float(progress), 5),
                max_ankle_gap_m=round(float(np.abs(delta).max()), 6),
                forward_m=round(float(dx), 5), height_m=round(float(z[-1]), 5),
                lateral_m=round(float(body[-1, 1]), 5), ankle_alternations=swaps)


def plot(path, rows):
    """外部の描画ライブラリなしで、記録した胴体と両足の動きを比較できるようにします。"""
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 570">',
             '<rect width="900" height="570" fill="#f7fafc"/>',
             '<g font-family="sans-serif" font-size="14" fill="#183950">',
             '<text x="72" y="31" font-size="20">Microduck　関節制御の記録</text>']
    x = np.linspace(72, 860, len(rows))
    for i, (label, columns) in enumerate([('胴体の高さ', [3]), ('前進位置', [1]), ('足首の高さ　青＝左　橙＝右', [10, 13])]):
        top = 76 + i*165
        values = rows[:, columns]*100
        low, high = min(0, np.floor(values.min())), max(1, np.ceil(values.max()))
        parts.append(f'<text x="72" y="{top-12}">{label} (cm)</text>')
        for value in np.linspace(low, high, 3):
            y = top + 110*(high-value)/(high-low)
            parts.append(f'<text x="60" y="{y+5}" text-anchor="end">{value:g}</text>')
            parts.append(f'<path d="M72 {y}H860" stroke="#cfdae1"/>')
        for line, color in zip(values.T, ['#0065a5', '#cb5300']):
            points = ' '.join(f'{a:.2f},{b:.2f}' for a, b in zip(x, top+110*(high-line)/(high-low)))
            parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{points}"/>')
    for i in np.linspace(0, len(rows)-1, 6, dtype=int):
        parts.append(f'<text x="{x[i]}" y="550" text-anchor="middle">{rows[i, 0]:.2f} s</text>')
    path.write_text('\n'.join(parts + ['</g></svg>']))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--engine', choices=['isaac', 'mujoco'], required=True)
    parser.add_argument('--device')
    parser.add_argument('--iterations', type=int)
    parser.add_argument('--parallel', type=int)
    parser.add_argument('--seed', type=int)
    parser.add_argument('--replay', choices=['zero', 'rise', 'balance', 'steps', 'stride', 'walk'])
    parser.add_argument('--seconds', type=float, default=4.6)
    parser.add_argument('--capture-camera', action='store_true')
    a = parser.parse_args()
    out = a.output
    out.mkdir()
    # Isaac コンテナが root でも、ホストのユーザーが結果を整理できるようにします。
    owner = out.parent.stat()
    if os.geteuid() == 0:
        os.chown(out, owner.st_uid, owner.st_gid)
    objects = joint_world.load(a.folder, output=out)
    sys.path.insert(0, str(a.folder))
    import model
    if not a.replay:
        import train
    if a.engine == 'isaac':
        sys.argv[1:] = []
        sys.path.append('/microduck-isaac')
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from isaaclab.app import AppLauncher
        import torch
        device = 'cuda:0' if a.device != 'cpu' and torch.cuda.is_available() else 'cpu'
        launcher = AppLauncher(headless=True, device=device)
        sim = Isaac(a.parallel, device, model, objects)
    else:
        device = 'cpu'
        sim = Mujoco(a.parallel, model, objects)
    start = time.monotonic()
    stages = ['rise', 'balance', 'steps', 'stride', 'walk']
    if a.replay:
        best = np.load(a.folder/(a.replay+'.npy'), allow_pickle=False)
    else:
        for name in ('model.py', 'train.py', 'reward.py', 'training.json'):
            shutil.copyfile(a.folder/name, out/name)
        np.save(out/'zero.npy', np.zeros(22))
        with (out/'progress.jsonl').open('w') as log:
            def record(stage, i, score, body, weights, last):
                row = dict(stage=stages[stage], iteration=i+1, reward=round(float(score), 5),
                           x_m=round(float(body[-1, 0]), 4), z_m=round(float(body[-1, 2]), 4))
                print(json.dumps(row), file=log, flush=True)
                print(json.dumps(row), flush=True)
                if last:
                    np.save(out/(stages[stage]+'.npy'), weights)
            best = train.train(sim, a.parallel, a.iterations, a.seed, record)
    # 学習中の最高点とは別に、もう一度座位から実行して記録を残します。
    ticks = round(a.seconds * CONTROL_HZ)
    camera = sim.create_camera() if a.replay and a.capture_camera else None
    body, feet = sim.run(best[None], ticks, camera=camera)
    if camera is not None:
        camera.save(out/'camera.npz')
    evaluation = metrics(body[0], feet[0])
    rows = np.column_stack(((np.arange(ticks)+1)*control.TICK, body[0], feet[0].reshape(ticks, 6), sim.commands[0]))
    names = ['s', 'x', 'y', 'z', 'qw', 'qx', 'qy', 'qz', 'lx', 'ly', 'lz', 'rx', 'ry', 'rz', *control.JOINTS]
    np.savetxt(out/'trajectory.csv', rows, delimiter=',', header=','.join(names), comments='', fmt='%.8f')
    plot(out/'trajectory.svg', rows)
    manifest = dict(robot="microduck", version=1, engine=a.engine, device=device, parallel=a.parallel, seed=a.seed, algorithm='joints',
                    requested_device=a.device, iterations=a.iterations, replay=a.replay, seconds=a.seconds, evaluation=evaluation,
                    train_seconds=round(time.monotonic()-start, 2))
    (out/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    if os.geteuid() == 0:
        for path in out.iterdir():
            os.chown(path, owner.st_uid, owner.st_gid, follow_symlinks=False)
    print(json.dumps(evaluation), flush=True)
    if a.engine == 'isaac':
        launcher.app.close(skip_cleanup=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        sys.stderr.flush()
        raise
