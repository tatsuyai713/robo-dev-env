"""Vector training boundary shared by both robots. No simulator imports."""
import contextlib
import io
import math
from pathlib import Path
import random
import time
from typing import Protocol

import torch
from torch import Tensor


class TrainingEnv(Protocol):
    num_envs: int
    device: str | torch.device

    def reset(self) -> tuple[dict[str, Tensor], dict]: ...

    def step(self, action: Tensor) -> tuple[dict[str, Tensor], Tensor, Tensor, Tensor, dict]: ...


def transition(env, action):
    """Keep checks on tensor metadata. Never synchronize the GPU per step."""
    data, reward, terminal, truncated, info = env.step(action)
    for name, value in (('reward', reward), ('terminated', terminal), ('truncated', truncated)):
        if value.shape != (env.num_envs,) or value.device != action.device:
            raise ValueError(f'{name}: expected ({env.num_envs},) on {action.device}')
    if terminal.dtype != torch.bool or truncated.dtype != torch.bool or not reward.is_floating_point():
        raise ValueError('Expected floating reward and boolean terminated/truncated')
    if data['policy'].shape[0] != env.num_envs or data['policy'].device != action.device:
        raise ValueError('Invalid policy observation batch or device')
    return data, reward, terminal, truncated, info


def describe_actor(actor, inputs, actions):
    """The PPO log line for the model that is trained and exported (the project's model.py)."""
    weights = sum(p.numel() for p in actor.parameters() if p.requires_grad)
    return (f'学習するモデル: model.py の {type(actor).__name__}（入力 {inputs}、出力 {actions}、学習する重み {weights} 個）。'
            'このモデルを学習して model.onnx に書き出します。'
            '価値関数（critic、隠れ層 64→64）は PPO が学習中だけ使う補助のネットワークで、書き出しません')


def curriculum(run, iteration):
    """Advance the project schedule once per rollout, before new goals are sampled."""
    task = getattr(run, 'task', None)
    hook = getattr(getattr(task, 'task', task), 'set_progress', None)
    if hook is not None:
        hook(iteration / (run.iterations - 1) if run.iterations > 1 else 1.0)


def learn_ppo(run, env: TrainingEnv, actor, *, actions, hidden, noise, steps=32, reset_each=False, **options):
    from rsl_rl.algorithms import PPO
    from rsl_rl.modules import ActorCritic
    from tensordict import TensorDict

    def batch(data):
        return TensorDict(data, batch_size=[env.num_envs])

    curriculum(run, 0)
    obs = batch(env.reset()[0])
    # RSL-RL prints its own placeholder actor ("Actor MLP: ...") while it is built. That network is
    # replaced by the project's model.py on the next line, so its printout would describe a model that
    # is never trained or exported. Keep it out of the log and describe the model that is used.
    with contextlib.redirect_stdout(io.StringIO()):
        policy = ActorCritic(obs, {'policy': ['policy'], 'critic': ['policy']}, num_actions=actions,
                             actor_hidden_dims=[hidden], critic_hidden_dims=[64, 64], activation='tanh',
                             init_noise_std=noise, noise_std_type='log')
    policy.actor = actor
    print(describe_actor(actor, obs['policy'].shape[-1], actions), flush=True)
    learner = PPO(policy, device=env.device, num_learning_epochs=4, num_mini_batches=4, **options)
    learner.init_storage('rl', env.num_envs, steps, obs, [actions])
    for iteration in range(run.iterations):
        start = time.monotonic()
        if iteration:
            curriculum(run, iteration)
        if iteration and reset_each:
            obs = batch(env.reset()[0])
        with torch.no_grad():
            total = torch.zeros((), device=env.device)
            for _ in range(steps):
                data, reward, terminal, truncated, _ = transition(env, learner.act(obs))
                obs = batch(data)
                # A terminal transition does not bootstrap even on the last step.
                learner.process_env_step(obs, reward, terminal | truncated, {'time_outs': truncated & ~terminal})
                total += reward.mean()
            learner.compute_returns(obs)
        losses = learner.update()
        mean_reward = float(total) / steps
        if not all(math.isfinite(x) for x in (mean_reward, *losses.values())):
            raise ValueError('Non-finite PPO metrics')
        run.log(iteration=iteration+1, parallel=env.num_envs, steps=steps, engine=run.engine,
                mean_reward=mean_reward, samples_per_second=round(env.num_envs*steps/(time.monotonic()-start)),
                **losses)


def learn_bc(run, model):
    """Supervised behavior cloning on the public model inputs and outputs."""
    import numpy as np
    with np.load(run.demonstrations, allow_pickle=False) as data:
        x, y = data['x'], data['y']
    if (x.ndim != 2 or len(x) < 2 or x.shape[1] < 1 or y.ndim != 2 or len(y) != len(x)
            or any(a.dtype != np.float32 or not np.isfinite(a).all() for a in (x, y))):
        raise ValueError('demonstrations.npz requires finite float32 x[N,observations], y[N,actions], N >= 2')
    device = next(model.parameters()).device
    order = torch.randperm(len(x), device=device)
    x, y = (torch.as_tensor(a, device=device)[order] for a in (x, y))
    try:
        with torch.no_grad():
            shape = model(x[:1]).shape
    except RuntimeError as error:
        raise ValueError(f'Demonstration input width {x.shape[1]} incompatible with policy') from error
    if shape != y[:1].shape:
        raise ValueError('Demonstration output width must match the policy')
    n = len(x) - max(1, len(x)//10)
    optimizer = torch.optim.Adam(model.parameters(), lr=.003)
    for epoch in range(run.iterations):
        for ids in torch.randperm(n, device=device).split(256):
            loss = torch.nn.functional.mse_loss(model(x[ids]), y[ids])
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
        with torch.no_grad():
            mse = float(torch.nn.functional.mse_loss(model(x[n:]), y[n:]))
        if not math.isfinite(mse):
            raise ValueError('Non-finite validation loss')
        run.log(iteration=epoch+1, train_samples=n, validation_samples=len(x)-n, validation_mse=mse)


def learn_sac(run, env: TrainingEnv, actor, *, actions, noise, steps=32, reset_each=False):
    """Soft actor-critic over the adapter's command space, with twin target critics.

    Gaussian policy with state-independent trainable log standard deviation.
    The adapter owns command limits. Export only the deterministic mean.
    """
    from copy import deepcopy
    from torch import nn

    curriculum(run, 0)
    obs = env.reset()[0]['policy'].float()
    device, width = obs.device, obs.shape[1]
    # Whole vector steps form a ring, avoiding CPU trajectory staging.
    capacity = max(1, 65536 // env.num_envs)
    memory = torch.empty((capacity, env.num_envs, 2*width+actions+2), device=device)
    critics = nn.ModuleList(nn.Sequential(nn.Linear(width+actions, 64), nn.ReLU(),
                                         nn.Linear(64, 64), nn.ReLU(), nn.Linear(64, 1))
                            for _ in range(2)).to(device)
    targets = deepcopy(critics).requires_grad_(False)
    log_std = nn.Parameter(torch.full((actions,), math.log(noise), device=device))
    optimize_actor = torch.optim.Adam([*actor.parameters(), log_std], lr=.0003)
    optimize_q = torch.optim.Adam(critics.parameters(), lr=.0003)
    gamma, tau = .99, .005
    log_alpha = nn.Parameter(torch.tensor(math.log(.01), device=device))
    optimize_alpha = torch.optim.Adam([log_alpha], lr=.0003)
    entropy_goal = float(getattr(run, 'target_entropy', -actions))
    if not math.isfinite(entropy_goal):
        raise ValueError('Expected finite target_entropy')
    modules = dict(actor=actor, critics=critics, targets=targets, optimize_actor=optimize_actor,
                   optimize_q=optimize_q, optimize_alpha=optimize_alpha)

    def sample(state):
        dist = torch.distributions.Normal(actor(state), log_std.exp(), validate_args=False)
        command = dist.rsample()
        return command, dist.log_prob(command).sum(1, keepdim=True)

    def values(nets, state, command):
        inputs = torch.cat((state, command), dim=1)
        return torch.cat([net(inputs) for net in nets], dim=1)

    count = start = 0
    resume = getattr(run, 'sac_resume', None)
    if resume:
        saved = torch.load(resume, weights_only=True, map_location=device)
        if saved['layout'] != (env.num_envs, width, actions, noise, entropy_goal):
            raise ValueError('Incompatible SAC checkpoint')
        for name, module in modules.items():
            module.load_state_dict(saved[name])
        start, count = saved['iteration'], saved['count']
        if not 0 < start < run.iterations:
            raise ValueError('Set iterations above the checkpoint iteration')
        with torch.no_grad():
            log_std.copy_(saved['log_std'])
            log_alpha.copy_(saved['log_alpha'])
            memory[:min(count, capacity)].copy_(saved['memory'])
        torch.random.set_rng_state(saved['rng'].cpu())
        if device.type == 'cuda':
            torch.cuda.set_rng_state(saved['cuda_rng'].cpu(), device)
        del saved
    for iteration in range(start, run.iterations):
        if iteration:
            curriculum(run, iteration)
        if iteration and reset_each:
            obs = env.reset()[0]['policy'].float()
        total = torch.zeros((), device=device)
        for _ in range(steps):
            with torch.no_grad():
                alpha = log_alpha.detach().exp()
                command, _ = sample(obs)
                slot = memory[count % capacity]
                slot[:, :width].copy_(obs)
                data, reward, terminal, truncated, _ = transition(env, command)
                obs = data['policy'].float()
                # A reset observation cannot be used to bootstrap the prior episode.
                slot[:, width:width+actions].copy_(command)
                slot[:, width+actions].copy_(reward)
                slot[:, width+actions+1].copy_(~(terminal | truncated))
                slot[:, -width:].copy_(obs)
                total += reward.mean()
                count += 1
                size = min(count, capacity)*env.num_envs
                batch = memory.flatten(0, 1)[torch.randint(size, (min(256, size),), device=device)]
                state, action, r, live, following = batch.split([width, actions, 1, 1, width], dim=1)
                future, logp = sample(following)
                target = r + gamma*live*(values(targets, following, future).amin(1, keepdim=True)-alpha*logp)
            q_loss = (values(critics, state, action)-target).square().mean()
            optimize_q.zero_grad(set_to_none=True)
            q_loss.backward()
            optimize_q.step()
            critics.requires_grad_(False)
            decision, logp = sample(state)
            policy_loss = (alpha*logp-values(critics, state, decision).amin(1, keepdim=True)).mean()
            optimize_actor.zero_grad(set_to_none=True)
            policy_loss.backward()
            optimize_actor.step()
            optimize_alpha.zero_grad(set_to_none=True)
            (-(log_alpha * (logp.detach() + entropy_goal)).mean()).backward()
            optimize_alpha.step()
            critics.requires_grad_(True)
            with torch.no_grad():
                log_alpha.clamp_(-16., 4.)
                log_std.clamp_(math.log(noise)-4, math.log(noise))
                for dest, src in zip(targets.parameters(), critics.parameters()):
                    dest.lerp_(src, tau)
        metrics = dict(alpha=log_alpha.exp().item(), mean_reward=float(total)/steps, actor_loss=policy_loss.item(), critic_loss=q_loss.item())
        if not all(math.isfinite(x) for x in metrics.values()):
            raise ValueError('Non-finite SAC metrics')
        run.log(iteration=iteration+1, parallel=env.num_envs, steps=steps, **metrics)
        if getattr(run, 'sac_checkpoint', None):
            path = Path(run.sac_checkpoint)
            tmp = path.with_suffix(path.suffix+'.tmp')
            torch.save(dict(layout=(env.num_envs, width, actions, noise, entropy_goal),
                            iteration=iteration+1, count=count, log_alpha=log_alpha, log_std=log_std,
                            memory=memory[:min(count, capacity)].clone(), rng=torch.random.get_rng_state(),
                            cuda_rng=torch.cuda.get_rng_state(device) if device.type == 'cuda' else None,
                            **{k: v.state_dict() for k, v in modules.items()}), tmp)
            tmp.replace(path)


def train_policy(run, env, model, actor, *, actions, hidden, noise, steps=32, reset_each=False, **ppo_options):
    """Custom project train.py may install run.learner before invoking its adapter."""
    if getattr(run, 'seed', None) is not None:
        import numpy as np
        random.seed(run.seed)
        np.random.seed(run.seed % 2**32)
        torch.manual_seed(run.seed)
    custom = getattr(run, 'learner', None)
    algorithm = getattr(run, 'algorithm', 'ppo')
    if custom is not None:
        if env is None or algorithm == 'bc':
            raise ValueError('Custom online learners require a simulator')
        custom(run, env, actor, actions=actions, steps=steps, reset_each=reset_each)
        run.custom_learner = True
    elif algorithm == 'bc':
        learn_bc(run, model)
    elif algorithm == 'sac':
        learn_sac(run, env, actor, actions=actions, noise=noise, steps=steps, reset_each=reset_each)
    elif algorithm == 'ppo':
        learn_ppo(run, env, actor, actions=actions, hidden=hidden, noise=noise, steps=steps,
                  reset_each=reset_each, **ppo_options)
    else:
        raise ValueError(f'Unknown learner: {algorithm}')
