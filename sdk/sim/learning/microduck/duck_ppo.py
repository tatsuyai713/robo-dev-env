"""Synchronous Microduck episodes using the same 10 Hz commands as the exported app."""
from pathlib import Path
import sys

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DT = .1


class GoalEnv:
    """Finished rows send zero commands, preserving their verdict until the next batch reset."""

    def __init__(self, run, evaluation=False):
        if evaluation:
            # Evaluate every project on the SDK holdout, including those with custom rewards.
            from duck_learning import SDK, _module
            template = SDK/'policy/duck_app/examples/ppo'
            self.task = _module(template/'task.py', 'holdout_task')
            self.reward = _module(template/'reward.py', 'holdout_reward').reward
        else:
            self.task = run.task
            self.reward = run.reward.reward
        self.envs = (run.envs(count=min(run.parallel, 64), tensors=True, randomize=False)
                     if evaluation else run.envs(tensors=True))
        self.num_envs, self.device = self.envs.count, self.envs.device
        seed = self.task.EVAL_SEED if evaluation else run.seed
        self.generator = torch.Generator(device=self.device).manual_seed(seed)
        self.steps = self.task.STEPS
        if type(self.steps) is not int or self.steps < 1:
            raise ValueError('task.py の STEPS は 1 以上の整数にしてください')

    def distance(self):
        return torch.hypot(self.goal[0] - self.envs.x, self.goal[1] - self.envs.y)

    def reset(self):
        self.elapsed = 0
        self.envs.reset()
        self.goal = self.task.goals(self.envs, self.generator)
        self.envs.set('target', x=self.goal[0], y=self.goal[1])
        self.previous = self.distance()
        self.fallen = self.envs.fallen
        self.finished = self.fallen
        self.success = torch.zeros_like(self.fallen)
        return {'policy': self.envs.observe()}, {}

    def step(self, action):
        if self.elapsed >= self.steps:
            raise RuntimeError('Call reset() before the next Microduck episode')
        self.envs.act(action.masked_fill(self.finished[:, None], 0.))
        self.envs.step(DT)
        self.elapsed += 1
        distance = self.distance()
        success, done = self.task.outcome(self.envs, distance, self.elapsed)
        for mask in (success, done):
            if mask.shape != self.finished.shape or mask.dtype != torch.bool:
                raise ValueError('task.outcome() は機体ごとの成功と終了を bool 配列で返してください')
        self.fallen = self.fallen | (self.envs.fallen & ~self.finished)
        self.success = self.success | (success & ~self.finished & ~self.fallen)
        terminated = done | self.success | self.fallen | self.finished
        truncated = ~terminated & (self.elapsed >= self.steps)
        rewards = self.reward(self.envs, self.previous, distance, self.success, terminated, truncated)
        if rewards.shape != self.finished.shape:
            raise ValueError('reward() は機体ごとに 1 つの値を返してください')
        rewards = rewards.float().masked_fill(self.finished, 0.)
        self.previous = torch.where(self.finished, self.previous, distance)
        self.finished = terminated | truncated
        info = dict(success=self.success, distance=self.previous, fallen=self.fallen)
        return {'policy': self.envs.observe()}, rewards, terminated, truncated, info


def train(run):
    from model import Model
    if run.engine not in ('isaac', 'mujoco'):
        raise ValueError('Microduck goal training requires Isaac Lab or MuJoCo')
    torch.manual_seed(run.seed)
    algorithm = getattr(run, 'algorithm', 'ppo')
    env = None if algorithm == 'bc' else GoalEnv(run)
    model = Model().to(run.torch_device if env is None else env.device)
    # The binary stop decision is non-differentiable. Keep the template threshold fixed.
    if hasattr(model, 'stop'):
        model.stop.requires_grad_(False)
    from rl_core import train_policy
    train_policy(run, env, model, model, actions=4, hidden=8, noise=.08,
                 steps=env.steps if env is not None else 32, reset_each=True)
    return model.eval()


@torch.no_grad()
def evaluate(model, run):
    env = GoalEnv(run, evaluation=True)
    obs, _ = env.reset()
    for _ in range(env.steps):
        obs, _, _, _, info = env.step(model(obs['policy']))
    if not torch.isfinite(info['distance']).all():
        raise ValueError('Invalid evaluation distance')
    return dict(engine=run.engine, protocol='sdk_holdout', episodes=env.num_envs, successes=int(info['success'].sum()),
                success_rate=float(info['success'].float().mean()), falls=int(info['fallen'].sum()),
                mean_distance=float(info['distance'].mean()), seed=env.task.EVAL_SEED, dt_s=DT,
                duration_s=env.steps*DT, success_radius_m=env.task.RADIUS, scenario=env.task.SCENARIO)
