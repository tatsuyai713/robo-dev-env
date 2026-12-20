"""物理を 20 ms 進めるごとに 1 台につき 1 点を返す。配列の軸は機体、時刻の順。"""
import numpy as np


def score(body, feet, walking, speed=None, commands=None):
    x, y, z, w, qx, qy, qz = body.transpose(2, 0, 1)
    tilt = 2 * (qx**2 + qy**2)
    stable = (z > .097) & (tilt < .08)
    # 座ったまま安定するよりも、上体をまっすぐにして伸び上がることを評価する。
    reward = 20*(np.minimum(z, .117)-.06) - 3*tilt + .6*stable - abs(y) - qz**2
    if commands is not None:
        # 目標角の急変による機体の振動を抑える。
        reward[:, 1:] -= .25*np.square(np.diff(commands, axis=1)).sum(axis=2)
    if walking:
        # 立ち上がり時の勢いと転倒による移動を除き、左右を交互に上げると加点する。
        target = .05 if speed is None else speed[:, None]
        # 一歩の間の重心移動で速度を測る。転倒で移動した分は報酬に含めない。
        velocity = np.zeros_like(x)
        velocity[:, 22:] = (x[:, 22:]-x[:, :-22]) * (50/22)
        tracking = np.exp(-np.square((velocity-target)/.04))
        gap = feet[:, :, 0, 2] - feet[:, :, 1, 2]
        opposite = np.zeros_like(gap)
        opposite[:, 11:] = -gap[:, 11:]*gap[:, :-11]
        reward[:, 50:] += (stable*(tracking
                                    + .3*(target > .01)*np.clip(opposite/.000036, 0, 1)))[:, 50:]
    return reward
