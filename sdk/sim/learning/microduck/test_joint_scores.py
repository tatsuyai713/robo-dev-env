"""関節学習で不正な報酬の候補を記録しないことを確認します。"""
import importlib.util
from pathlib import Path
import sys

import numpy as np
import pytest


def load(name):
    path = Path(__file__).resolve().parents[3] / 'policy/duck_app/examples/joints' / f'{name}.py'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def training(monkeypatch):
    torch = pytest.importorskip('torch')
    threads = torch.get_num_threads()
    with torch.random.fork_rng(devices=[]):
        try:
            monkeypatch.setitem(sys.modules, 'model', load('model'))
            monkeypatch.setitem(sys.modules, 'reward', load('reward'))
            yield load('train')
        finally:
            torch.set_num_threads(threads)


class Simulator:
    def __init__(self, sit):
        self.sit = sit
        self.speeds = []

    def run(self, weights, ticks, policy):
        n = len(weights)
        self.speeds.append(policy.speed.copy())
        body = np.zeros((n, ticks, 7))
        body[:, :, 2:4] = [.12, 1.]
        self.commands = np.tile(self.sit, (n, ticks, 1))
        for t in range(ticks):
            policy.command(t, self.commands[:, t], body[:, t], np.zeros(n), np.broadcast_to(self.sit, (n, 15)))
        return body, np.zeros((n, ticks, 2, 3))


@pytest.mark.parametrize('invalid', [np.zeros((48, 4)), np.zeros(4), np.full((4, 48), np.nan),
                                     np.full((4, 48), np.inf)])
def test_invalid_reward_stops_before_update(monkeypatch, training, invalid):
    sim = Simulator(training.model.SIT)
    monkeypatch.setattr(training.reward, 'score', lambda *args: invalid)
    monkeypatch.setattr(training, 'update', lambda *args: pytest.fail('invalid reward reached update'))
    with pytest.raises(ValueError, match='score'):
        training.train(sim, 4, 1, 50, lambda *a, **kw: pytest.fail('invalid reward recorded'))


def test_gae_terminal_and_independent_robots(training):
    torch = training.torch
    rewards = torch.tensor([[1., 0.], [2., 1.], [3., -2.]])
    values = torch.tensor([[2., 1.], [1., 0.], [1., 2.]])
    # TD 誤差は各時刻で (-.5, -1), (1.5, 2), (2, -4)。最終時刻の次の価値はゼロ。
    actual = training.advantages(rewards, values, gamma=.5, lam=.5)
    torch.testing.assert_close(actual, torch.tensor([[0., -.75], [2., 1.], [2., -4.]]))


def test_speed_tracking_foot_lift_and_stability():
    reward = load('reward')
    body = np.zeros((4, 230, 7))
    body[:, :, 0] = np.arange(230) * .02 * .1
    body[:, :, 2] = .12
    body[2, 100:, 2] = .04
    feet = np.zeros((4, 230, 2, 3))
    feet[1:3, :, 0, 2] = .01 * np.sin(np.arange(230) * np.pi / 11)
    scores = reward.score(body, feet, True, np.array([.1, .1, .1, 0.]))
    assert scores.shape == (4, 230)
    slide, walk, fall, wrong_speed = scores.mean(axis=1)
    assert walk > slide > fall
    assert slide > wrong_speed
    np.testing.assert_allclose(scores[0, :50], scores[3, :50])


def test_ppo_updates_actor_and_critic(training, tmp_path):
    torch = training.torch
    sim = Simulator(training.model.SIT)
    stages = []
    torch.manual_seed(50)
    initial = training.model.Policy()

    def record(stage, i, score, body, policy, last, **stats):
        assert last and i == 0
        assert np.isfinite([score, *stats.values()]).all()
        assert 0 <= stats['clip_fraction'] <= 1
        stages.append((stage, len(body)))

    policy = training.train(sim, 4, 1, 50, record)
    assert stages == list(enumerate([48, 110, 140, 230, 500]))
    assert not np.any(sim.speeds[:2])
    for speed in sim.speeds[2:]:
        assert np.ptp(speed) > 0 and 0 <= min(speed) < max(speed) <= .15
    for before, after in [(initial.actor, policy.actor), (initial.critic, policy.critic)]:
        assert not torch.equal(before[-1].weight, after[-1].weight)
    path = tmp_path/'walk.npz'
    policy.save(path)
    restored = training.model.Policy.load(path)
    assert not restored.training and restored.prior is None
    for key, value in policy.state_dict().items():
        assert torch.isfinite(value).all()
        torch.testing.assert_close(restored.state_dict()[key], value, rtol=0, atol=0)
