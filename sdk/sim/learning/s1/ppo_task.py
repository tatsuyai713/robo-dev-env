"""S1 navigation task math, usable without starting Kit."""


import numpy as np

RADIUS, DURATION, SEED = .05, 16., 20261214


def transfer_tasks(count, seed=SEED):
    rng = np.random.default_rng(seed)
    yaw, angle = rng.uniform(-np.pi, np.pi, (2, count))
    return np.stack((yaw, angle, rng.uniform(.10, .30, count)))


def terminations(reached, elapsed, horizon):
    # A success on the last step is terminal. Only a truncation bootstraps.
    return reached, (elapsed >= horizon) & ~reached


def checked_actor(torch, model, speed, scale, tolerance, device):
    """Check the trainable policy and the exported forward pass before launching physics."""
    if not (0 < speed <= .1 and 0 < scale < np.inf and 0 < tolerance < .1):
        raise ValueError('PPO は 0 < SPEED <= 0.1、SCALE > 0、0 < TOLERANCE < 0.1 が必要です')
    actor = getattr(model, 'actor', None)
    if actor is None and hasattr(model, 'hidden') and hasattr(model, 'out'):
        actor = torch.nn.Sequential(model.hidden, torch.nn.Tanh(), model.out)
    if not isinstance(actor, torch.nn.Module) or not any(p.requires_grad for p in actor.parameters()):
        raise ValueError('model.py の Model.actor に学習可能な torch.nn.Module が必要です')
    with torch.no_grad():
        x = torch.tensor([[0., 0., 0., .15, -.1], [1., .5, 1., .9, .7], [0., 0., 0., 0., 0.]], device=device)
        dx, dy = x[:, 3]-x[:, 0], x[:, 4]-x[:, 1]
        c, s = x[:, 2].cos(), x[:, 2].sin()
        dist = torch.sqrt(dx.square()+dy.square())
        features = torch.stack([c*dx+s*dy, -s*dx+c*dy], 1)/dist.clamp_min(scale)[:, None]
        actions = actor(features)
        if actions.shape != (len(x), 2) or not torch.isfinite(actions).all():
            raise ValueError('Model.actor の出力は有限値の (N, 2) です')
        expected = speed * actions.tanh() * (dist > tolerance)[:, None]
        if not torch.allclose(model(x), expected, atol=1e-6):
            raise ValueError('Model.forward と PPO の特徴量・速度変換が一致しません')
    return actor


class Task:
    """Both engines execute the same user-defined tensor functions. Evaluation remains independent."""
    def __init__(self, sources):
        from types import ModuleType

        def load(name):
            module = ModuleType(name)
            exec(compile(sources[name], name, 'exec'), module.__dict__)
            return module

        self.task = load('task.py')
        self.scoring = load('reward.py')
        self.horizon = getattr(self.task, 'HORIZON', None)
        if type(self.horizon) is not int or self.horizon < 1:
            raise ValueError('task.py の HORIZON は 1 以上の整数です')
        for module, function in ((self.task, 'targets'), (self.task, 'terminated'), (self.scoring, 'reward')):
            if not callable(getattr(module, function, None)):
                raise ValueError(f'{module.__name__} に {function} 関数が必要です')

    @staticmethod
    def _check(name, value, count, device, boolean=False):
        import torch
        if (not isinstance(value, torch.Tensor) or value.shape != (count,)
                or value.device != torch.device(device)
                or not (value.dtype == torch.bool if boolean else value.is_floating_point())):
            raise ValueError(f'{name} は {device} の形 ({count},) の {"bool" if boolean else "浮動小数点"} テンソルを返してください')
        return value

    def targets(self, count, device):
        angle, radius = self.task.targets(count, device)
        return tuple(self._check('task.targets', x, count, device).float() for x in (angle, radius))

    def terminated(self, distance, tolerance):
        done = self.task.terminated(distance, tolerance)
        return self._check('task.terminated', done, len(distance), distance.device, boolean=True)

    def reward(self, previous, distance, reached, speed, dt):
        value = self.scoring.reward(previous, distance, reached, speed, dt)
        return self._check('reward.reward', value, len(distance), distance.device).float()
