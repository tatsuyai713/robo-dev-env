"""Goal tracking with PPO, SAC or BC for S1. Import the PhysX backend only inside Kit."""
import sys
from pathlib import Path

import torch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rl_core import train_policy

from model import Model, SPEED, SCALE, TOLERANCE
from ppo_task import RADIUS, DURATION, SEED, transfer_tasks, checked_actor



@torch.inference_mode()
def evaluate(env, model):
    """Roll out the actual export model, without PPO noise or automatic resets."""
    n = min(env.num_envs, 64)
    tasks = torch.tensor(transfer_tasks(n), device=env.device, dtype=torch.float32)
    env.parameters.fill_(1.)
    env.place(torch.arange(n, device=env.device), *tasks)
    times = torch.full((n,), DURATION, device=env.device)
    terminal = torch.zeros_like(times)
    reached = torch.zeros(n, dtype=torch.bool, device=env.device)
    env.command = torch.zeros_like(env.goal)
    for step in range(round(DURATION / env.step_dt)):
        position = env.position()[:n]
        w, _, _, z = env.robot.data.root_quat_w[:n].T
        heading = torch.atan2(2*w*z, 1-2*z*z)
        inputs = torch.cat((position, heading[:, None], env.goal[:n]), dim=1)
        env.command[:n] = model(inputs)
        env._apply_action()
        env.scene.write_data_to_sim()
        env.sim.step(render=False)
        env.scene.update(dt=env.physics_dt)
        distance = (env.goal[:n] - env.position()[:n]).norm(dim=1)
        terminal = torch.where(reached, terminal, distance)
        inside = distance <= RADIUS
        times = torch.where(inside & ~reached, (step + 1) * env.step_dt, times)
        reached |= inside
        if (step + 1) % 10 == 0 and bool(reached.all()):
            break
    if not torch.isfinite(terminal).all():
        raise ValueError('Isaac での評価で、目標までの距離が数値になりませんでした（シミュレーションが発散しています）。設定を変えて、別の名前でもう一度学習してください')
    return dict(engine='isaac', episodes=n, successes=int(reached.sum()), mean_distance=float(terminal.mean()),
                mean_seconds=float(times.mean()), seed=SEED, dt_s=env.step_dt, timeout_s=DURATION,
                success_radius_m=RADIUS, scenario="transfer")


def train(run):
    if run.engine == 'isaac':
        from ppo_env import GoalEnv
    elif run.engine == 'mujoco':
        from ppo_mujoco import GoalEnv
    else:
        raise ValueError('PPO、SAC、BC の学習には isaac か mujoco のシミュレーターが必要です。training.json の engine を isaac か mujoco にするか、s1 train NAME --engine mujoco で実行してください')
    if run.device == 'cpu':
        torch.set_num_threads(1)
    torch.manual_seed(run.seed)
    model = Model().to(run.torch_device)
    actor = checked_actor(torch, model, SPEED, SCALE, TOLERANCE, run.torch_device)
    env = GoalEnv(run)
    try:
        return _learn(run, env, model, actor)
    finally:
        env.close()


def _learn(run, env, model, actor):
    train_policy(run, env, model, actor, actions=2, hidden=64, noise=.5,
                 learning_rate=.002, schedule='fixed', entropy_coef=.001)
    model.eval()
    checked_actor(torch, model, SPEED, SCALE, TOLERANCE, run.torch_device)
    run.ppo_evaluation = evaluate(env, model) if run.engine == 'isaac' else env.evaluate(model)
    return model
