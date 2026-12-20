"""15 関節を直接制御する PPO。全機体が同じ長さの試行を完了してから更新する。"""
from pathlib import Path

import numpy as np
import torch
import model
import reward


def advantages(rewards, values, gamma=.99, lam=.95):
    # 各段階は固定長の課題。最後の行動で終了し、次の試行の価値を持ち越さない。
    result = torch.zeros_like(rewards)
    following = gae = 0.
    for t in reversed(range(len(rewards))):
        delta = rewards[t] + gamma*following - values[t]
        gae = delta + gamma*lam*gae
        result[t] = gae
        following = values[t]
    return result


def update(policy, optimizer, scores):
    # 時刻 × 機体のまま GAE を計算する。機体間で報酬が混ざらないよう最後に平坦化する。
    obs, actions, old = [torch.stack(items) for items in zip(*policy.history)]
    with torch.no_grad():
        values = policy.critic(obs).squeeze(-1)
        adv = advantages(torch.as_tensor(scores.T, dtype=torch.float32), values)
        returns = (values + adv).flatten()
        adv = ((adv - adv.mean()) / (adv.std() + 1e-8)).flatten()
    obs, actions, old = obs.flatten(0, 1), actions.flatten(0, 1), old.flatten()
    stats = []
    for _ in range(4):
        for ids in torch.randperm(len(old)).chunk(4):
            dist = policy.distribution(obs[ids])
            ratio = (dist.log_prob(actions[ids]).sum(-1) - old[ids]).exp()
            # PPO のクリップ目的。確率を変えすぎても利益が増えないようにする。
            gain = torch.minimum(ratio*adv[ids], ratio.clamp(.8, 1.2)*adv[ids])
            value_loss = (policy.critic(obs[ids]).squeeze(-1) - returns[ids]).square().mean()
            entropy = dist.entropy().sum(-1).mean()
            loss = -gain.mean() + .5*value_loss - .001*entropy
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.actor.parameters(), .5, error_if_nonfinite=True)
            torch.nn.utils.clip_grad_norm_(policy.critic.parameters(), .5, error_if_nonfinite=True)
            optimizer.step()
            stats.append([float(-gain.detach().mean()), float(value_loss.detach()), float(entropy.detach()),
                          float(((ratio.detach()-1).abs() > .2).float().mean())])
    return dict(zip(('policy_loss', 'value_loss', 'entropy', 'clip_fraction'), np.mean(stats, axis=0).tolist()))


def train(sim, count, iterations, seed, record):
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    if hasattr(model, 'COMMAND_LIMIT'):
        return train_locomotion(sim, count, iterations, rng, record)
    path = Path(__file__).with_name('prior.npy')
    prior = np.load(path, allow_pickle=False) if path.exists() else None
    if prior is not None and (prior.shape != (25,) or not np.isfinite(prior).all()):
        raise ValueError('prior.npy には旧 walk.npy の有限な 25 係数が必要です')
    policy = model.Policy(prior)
    optimizer = torch.optim.Adam([
        dict(params=policy.actor.parameters(), lr=.0005),
        dict(params=policy.critic.parameters(), lr=.003),
        dict(params=[policy.log_std], lr=.0005)])
    for stage, ticks in enumerate((48, 110, 140, 230, 500)):
        for i in range(iterations):
            # 各台に異なる前進速度を指定する。起立と姿勢保持の間は停止指令。
            policy.speed = rng.uniform(0, .15, count) if stage >= 2 else np.zeros(count)
            weights = policy.reset(count, explore=True)
            body, feet = sim.run(weights, ticks, policy=policy)
            scores = np.asarray(reward.score(body, feet, stage >= 2, policy.speed, sim.commands))
            if scores.shape != (count, ticks) or not np.isfinite(scores).all():
                raise ValueError('score は [機体, 時刻] の有限な報酬を返してください')
            stats = update(policy, optimizer, scores)
            record(stage, i, scores.mean(), body[0], policy, i+1 == iterations, **stats)
    return policy


def train_locomotion(sim, count, iterations, rng, record):
    # initial.onnx がある場合だけ、同梱の歩行モデルを転移学習する。
    initial = Path(__file__).with_name('initial.onnx')
    if not initial.exists():
        return train_rhythm(sim, count, iterations, record)
    policy = model.Policy(transfer=True)
    policy.actor.initialize(initial, sim.engine)
    optimizer = torch.optim.Adam([
        dict(params=policy.actor.parameters(), lr=1e-6),
        dict(params=policy.critic.parameters(), lr=.003),
        dict(params=[policy.log_std], lr=.0005)])
    # 停止、前進、後退、横移動、旋回の順に指令範囲を広げる。
    for stage, ticks in enumerate((50, 80, 110, 150, 250)):
        for i in range(iterations):
            commands = rng.uniform(-1, 1, (count, 3))*model.COMMAND_LIMIT
            if stage == 1:
                commands[:, 0] = abs(commands[:, 0])
            commands[:, (0, 1, 1, 2, 3)[stage]:] = 0.
            commands[0] = 0.
            policy.command = commands
            body, feet = sim.run(policy.reset(count, explore=True), ticks, policy=policy)
            scores = np.asarray(reward.score(body, feet, commands, sim.commands))
            if scores.shape != (count, ticks) or not np.isfinite(scores).all():
                raise ValueError('score は [機体, 時刻] の有限な報酬を返してください')
            stats = update(policy, optimizer, scores)
            record(stage, i, scores.mean(), body[0], policy, i+1 == iterations, **stats)
    return policy


class StridePolicy:
    """一試行に一度だけ振幅を引く。時刻ごとに乱数を引くと足が接地する前に指令が反転する。"""
    def __init__(self, actor):
        self.actor = actor
        self.critic = torch.nn.Sequential(torch.nn.Linear(3, 32), torch.nn.Tanh(), torch.nn.Linear(32, 1))
        self.std = .6

    def distribution(self, obs):
        return torch.distributions.Normal(self.actor(obs), self.std)


def train_rhythm(sim, count, iterations, record):
    policy = model.Policy(rhythm=True)
    # 関節の連動範囲と姿勢フィードバック。振幅を決めるネットはゼロ出力から開始する。
    with torch.no_grad():
        if sim.engine == 'mujoco':
            policy.actor.gains.copy_(torch.tensor([3., .22]))
            policy.actor.ranges.copy_(torch.tensor([.48, .06, .20, -.15, -.04]))
        else:
            policy.actor.gains.copy_(torch.tensor([.15, .015]))
            policy.actor.ranges.copy_(torch.tensor([.32, .1, .18, -.14, -.04]))
            policy.actor.period.fill_(20)
    policy.command = np.array([.1, 0., 0.])
    stride = StridePolicy(policy.actor.drive)
    optimizer = torch.optim.Adam([dict(params=stride.actor.parameters(), lr=.004),
                                  dict(params=stride.critic.parameters(), lr=.005)])
    obs = torch.tensor([[1., 0., 0.]]).expand(count, -1)
    for stage, ticks in enumerate((100, 150, 200, 250)):
        stride.std = (.65, .4, .2, .08)[stage]
        for i in range(iterations):
            weights = policy.reset(count)
            with torch.no_grad():
                dist = stride.distribution(obs)
                action = dist.sample()
                stride.history = [(obs, action, dist.log_prob(action).sum(-1))]
                policy.latent = action
            body, feet = sim.run(weights, ticks, policy=policy)
            scores = reward.stride_score(body, feet, int(policy.actor.period))
            stats_drive = stride.actor(obs[:1]).detach()[0].tolist()
            stats = update(stride, optimizer, scores[:, None])
            record(stage, i, scores.mean(), body[0], policy, i+1 == iterations, drive=stats_drive, **stats)
    # 最後に IMU と実測関節角から 20 ms ごとの全関節指令を PPO で微調整する。
    optimizer = torch.optim.Adam([dict(params=policy.actor.parameters(), lr=2e-6),
                                  dict(params=policy.critic.parameters(), lr=.003),
                                  dict(params=[policy.log_std], lr=.0005)])
    with torch.no_grad():
        policy.log_std.fill_(-5.)
    for i in range(iterations):
        body, feet = sim.run(policy.reset(count, explore=True), 250, policy=policy)
        scores = reward.score(body, feet, policy.intent, sim.commands)
        stats = update(policy, optimizer, scores)
        if i+1 == iterations:
            policy, validation = validate_walk(sim, policy, count)
            stats.update(validation)
        record(4, i, scores.mean(), body[0], policy, i+1 == iterations, **stats)
    return policy


def validate_walk(sim, policy, count):
    """転倒が遅れて起きる場合を検出する。学習済みの重みは変えず、前傾補正の強さを検証する。"""
    from copy import deepcopy
    from joint_train import metrics

    # 物理エンジンの台数を超えないように、補正なしを含む最大 16 通りに制限する。
    factors = [1., .7, 1.3, .9, 1.1, .8, 1.2, .95, 1.05, .75, 1.25, .85, 1.15, .65, 1.35, .6][:count]
    policy.reset(1)
    candidates = []
    for factor in factors:
        agent = deepcopy(policy)
        agent.actor.ranges[4] *= factor
        candidates.append(agent)

    class Evaluation:
        def step(self, *state):
            # 単体再生と同じ 1 台ずつの推論にする。物理計算は全候補を並列に進める。
            return np.concatenate([agent.step(*(x[i:i+1] for x in state))
                                   for i, agent in enumerate(candidates)])

    body, feet = sim.run(np.empty((len(candidates), 0)), 750, policy=Evaluation())
    results = [metrics(x, f) for x, f in zip(body, feet)]
    # 補正なしで歩けた場合はその方策を優先。全候補が失敗した場合も元の結果を明示する。
    passed = [i for i, row in enumerate(results) if row['walking']]
    choice = 0
    if passed and 0 not in passed:
        choice = max(passed, key=lambda i: results[i]['alternating_forward_m'] - np.abs(body[i, :, 1]).max())
    return candidates[choice], dict(validation_seconds=15, lean_factor=factors[choice],
                                    validation=results[choice], passed=len(passed), tested=len(results))
