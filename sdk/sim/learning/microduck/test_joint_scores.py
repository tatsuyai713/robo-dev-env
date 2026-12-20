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
