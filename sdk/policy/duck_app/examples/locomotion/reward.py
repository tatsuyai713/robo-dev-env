"""速度追従を機体座標系で評価する。姿勢と速度は物理 SIM の教師信号としてだけ使う。"""
import numpy as np


def velocity(body, window=10):
    # ヨー角が ±π を横切るときも、旋回速度が不連続にならないようにする。
    x, y, _, w, i, j, k = body.transpose(2, 0, 1)
    yaw = np.unwrap(np.arctan2(2*(w*k+i*j), 1-2*(j*j+k*k)), axis=1)
    pose = np.stack((x, y, yaw), axis=-1)
    dx, dy, rate = ((pose[:, window:]-pose[:, :-window])*(50/window)).transpose(2, 0, 1)
    c, s = np.cos(yaw[:, :-window]), np.sin(yaw[:, :-window])
    return np.stack((c*dx+s*dy, c*dy-s*dx, rate), axis=-1)


def score(body, feet, intent, targets):
    tilt = 2*(body[:, :, 4]**2 + body[:, :, 5]**2)
    alive = np.cumprod((body[:, :, 2] > .097) & (tilt < .08), axis=1)
    tracking = np.zeros_like(tilt)
    error = (velocity(body)-intent[:, None]) / [.05, .04, .25]
    tracking[:, 10:] = np.exp(-np.square(error).sum(axis=2))
    # 足裏を滑らせて得点するのを抑え、移動指令中だけ左右交互の足上げを促す。
    gap = feet[:, :, 0, 2]-feet[:, :, 1, 2]
    steps = np.zeros_like(gap)
    steps[:, 11:] = np.clip(-gap[:, 11:]*gap[:, :-11]/.000036, 0, 1)
    moving = (np.linalg.norm(intent, axis=1) > .015)[:, None]
    changes = np.diff(targets, axis=1, prepend=targets[:, :1])
    return alive*(1 + 2*tracking + .4*steps*moving - 5*tilt - .5*np.square(changes).sum(2))


def stride_score(body, feet, period):
    # 足首の交代がない滑りや、転倒直前に胴体だけが進む試行を除く。
    gap = feet[:, :, 0, 2]-feet[:, :, 1, 2]
    upright = (body[:, :, 2] > .097) & (2*(body[:, :, 4]**2+body[:, :, 5]**2) < .08)
    alive = np.cumprod(upright, axis=1)
    half = period//2
    delta = body[:, period:, 0]-body[:, :-period, 0]
    steps = np.clip(-gap[:, half:-half]*gap[:, period:]/.000025, 0, 1)
    forward = np.clip(delta/.025, -1, 1)
    return (alive[:, period:]*(.1 + .3*steps + (.4+steps)*forward)).mean(1)
