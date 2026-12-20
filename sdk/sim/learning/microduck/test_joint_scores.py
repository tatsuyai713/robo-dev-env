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


class Simulator:
    def run(self, pop, ticks):
        return np.zeros((len(pop), ticks, 7)), np.zeros((len(pop), ticks, 2, 3))


@pytest.mark.parametrize('name, stage', [('score', 0), ('endurance', 4)])
@pytest.mark.parametrize('invalid', [np.zeros((4, 1)), np.array([0, 1, 2, np.nan]), np.full(4, np.inf)])
def test_invalid_reward_stops_before_record(monkeypatch, name, stage, invalid):
    reward = load('reward')
    monkeypatch.setitem(sys.modules, 'model', load('model'))
    monkeypatch.setitem(sys.modules, 'reward', reward)
    monkeypatch.setattr(reward, name, lambda *args: invalid)
    train = load('train')
    recorded = []
    with pytest.raises(ValueError, match=name):
        train.train(Simulator(), 4, 1, 50, lambda current, *args: recorded.append(current))
    assert set(recorded) == set(range(stage))


def test_foot_lift_and_stability_are_rewarded():
    reward = load('reward')
    # 同じ距離を滑った場合、交互に足を上げた場合、途中で転倒した場合を比較する。
    body = np.zeros((3, 230, 7))
    body[:, :, 0] = np.linspace(0, .22, 230)
    body[:, :, 2] = .12
    body[2, 100:, 2] = .04
    feet = np.zeros((3, 230, 2, 3))
    feet[1:, :, 0, 2] = .01 * np.sin(np.arange(230) * np.pi / 11)
    for fn in (reward.gait, reward.long_walk, reward.sustained_gait):
        slide, walk, fall = fn(body, feet)
        assert walk > slide > fall


def test_isaac_curriculum(monkeypatch):
    monkeypatch.setitem(sys.modules, 'model', load('model'))
    monkeypatch.setitem(sys.modules, 'reward', load('reward'))
    train = load('train')
    sim = Simulator()
    sim.engine = 'isaac'
    stages = []
    def record(stage, i, score, body, weights, last):
        if last:
            stages.append((stage, len(body)))
    weights = train.train(sim, 8, 18, 50, record)
    assert stages[:4] == [(0, 48), (1, 110), (2, 155), (3, 230)]
    assert stages[4][0] == 4 and stages[4][1] >= 500
    assert weights.shape == (25,) and np.isfinite(weights).all()
