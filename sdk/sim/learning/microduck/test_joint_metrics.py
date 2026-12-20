"""足首の一時的な振動や足踏み後の滑走を歩行と区別します。"""
import numpy as np
import pytest

from joint_train import metrics


def trace():
    body = np.zeros((200, 7))
    body[:, 2] = .12
    body[:, 3] = 1.
    body[50:, 0] = np.linspace(0., .25, 150)
    feet = np.zeros((200, 2, 3))
    feet[:, :, 2] = .015
    return body, feet


@pytest.mark.parametrize('width', [1, 2, 3])
def test_consecutive_samples(width):
    body, feet = trace()
    for i in range(6):
        start = 50 + i*25
        feet[start:start+width, i % 2, 2] += .006
    result = metrics(body, feet)
    assert result['ankle_alternations'] == 5
    assert result['max_ankle_gap_m'] == .006
    assert result['sustained_ankle_alternations'] == (5 if width == 3 else 0)
    assert result['walking'] is (width == 3)


@pytest.mark.parametrize('start', [50, 150])
def test_slide_outside_alternation(start):
    body, feet = trace()
    body[50:150, 0] = 0.
    body[150:, 0] = .25
    for i in range(5):
        feet[start+10*i:start+10*i+6, i % 2, 2] += .006
    result = metrics(body, feet)
    assert result['forward_m'] == .25
    assert result['sustained_ankle_alternations'] == 4
    assert result['alternating_forward_m'] == 0.
    assert not result['walking']
