"""MuJoCo backend for the S1 PPO goal task. Does not import Kit."""
import math
import torch
from model import SPEED, TOLERANCE, SCALE
from ppo_task import RADIUS, DURATION, SEED, transfer_tasks, terminations


class GoalEnv:
    step_dt = .05

    def __init__(self, run):
        self.num_envs, self.device = run.parallel, run.torch_device
        self.run = run
        self.env = run.envs(tensors=True)

    def _targets(self):
        angle, radius = self.run.task.targets(self.num_envs, self.device)
        return torch.stack((radius*angle.cos(), radius*angle.sin()), dim=1)

    def _observe(self):
        self.env.set('target', x=self.goal[:, 0], y=self.goal[:, 1])
        x, y, yaw, gx, gy = self.env.observe().T
        c, s = yaw.cos(), yaw.sin()
        dx, dy = gx-x, gy-y
        norm = torch.hypot(dx, dy).clamp_min(SCALE)
        self.moving = torch.hypot(dx, dy) > TOLERANCE
        return {'policy': torch.stack([(c*dx+s*dy)/norm, (-s*dx+c*dy)/norm], dim=1).float()}

    def reset(self):
        self.elapsed = 0
        self.env.reset(yaw=torch.empty(self.num_envs, device=self.device).uniform_(-math.pi, math.pi))
        self.goal = self._targets()
        self.distance = self.goal.norm(dim=1)
        return self._observe(), {}

    def step(self, actions):
        self.env.act(SPEED * actions.tanh() * self.moving[:, None])
        self.env.step(self.step_dt)
        self.elapsed += 1
        position = torch.stack((self.env.x, self.env.y), dim=1)
        remaining = (self.goal - position).norm(dim=1)
        reached = self.run.task.terminated(remaining, TOLERANCE)
        reward = self.run.task.reward(self.distance, remaining, reached, SPEED, self.step_dt)
        # MuJoCo workers reset in batches. On a hit start a new relative goal
        # with continuous chassis velocity. Reset all chassis at the task horizon.
        _, timeout = terminations(reached, self.elapsed, self.run.task.horizon)
        if self.elapsed >= self.run.task.horizon:
            obs, _ = self.reset()
        else:
            self.goal = torch.where(reached[:, None], position + self._targets(), self.goal)
            self.distance = (self.goal - position).norm(dim=1)
            obs = self._observe()
        return obs, reward.float(), reached, timeout, {}

    @torch.inference_mode()
    def evaluate(self, model):
        n = min(64, self.num_envs)
        env = self.run.envs(count=n, tensors=True, randomize=False)
        yaw, angle, radius = torch.as_tensor(transfer_tasks(n), device=self.device)
        gx, gy = radius * angle.cos(), radius * angle.sin()
        env.reset(yaw=yaw)
        env.set('target', x=gx, y=gy)
        active = torch.ones(n, dtype=torch.bool, device=self.device)
        times = torch.zeros(n, device=self.device)
        terminal = torch.zeros_like(times)
        for _ in range(round(DURATION / self.step_dt)):
            env.act(model(env.observe()) * active[:, None])
            env.step(self.step_dt)
            dist = torch.hypot(gx-env.x, gy-env.y)
            terminal = torch.where(active, dist, terminal)
            times += active * self.step_dt
            active &= dist > RADIUS
            if not active.any():
                break
        if not torch.isfinite(terminal).all():
            raise ValueError('Non-finite MuJoCo evaluation distance')
        return dict(engine='mujoco', episodes=n, successes=int((~active).sum()), mean_distance=float(terminal.mean()),
                    mean_seconds=float(times.mean()), seed=SEED, dt_s=self.step_dt, timeout_s=DURATION,
                    success_radius_m=RADIUS, scenario='transfer')

    def close(self):
        pass  # Run owns the worker pool.
