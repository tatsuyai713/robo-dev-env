"""時刻を入力とし、左右の脚、首、頭、口の計 15 関節の目標角を直接出力します。"""
import numpy as np

# 初期姿勢だけを与えます。左右のサーボは取り付け方向が逆です。
SIT = np.array([0., 0., -.4079, 1.35, 0., .3491, .3491, 0., 0., 0., 0., 0., .4079, -1.35, 0.])
LIMIT = np.array([.42, .37, 1.55, 1.55, 1.55])


def targets(weights, ticks):
    # 5 関節 ×（起立途中、起立後、周期運動の sin と cos）。全係数ゼロなら座ったままです。
    mid, end, sine, cosine = np.split(weights[:, None, :20], 4, axis=2)
    t = np.arange(ticks)[None, :, None] * .02
    first = np.minimum(t / .24, 1)
    second = np.clip((t - .24) / .32, 0, 1)
    base = SIT[:5] + (first - second) * mid + second * end
    phase = (t - .8) * (2 * np.pi / .44)
    swing = np.clip((t - .8) / .2, 0, 1) * (sine * np.sin(phase) + cosine * np.cos(phase))
    # 左右の位相を半周期ずらします。どの関節をどれだけ曲げるかは報酬から学びます。
    out = np.broadcast_to(SIT, (len(weights), ticks, 15)).copy()
    out[:, :, :5] = np.clip(base + swing, -LIMIT, LIMIT)
    out[:, :, 10:] = np.clip(-base + swing, -LIMIT, LIMIT)
    return out


def balance(target, gains, pitch, rate, tick):
    # 起立後、胴体の前傾と角速度に応じて左右の足首を補正します。補正係数も探索します。
    correction = np.clip(gains[:, 0]*pitch + gains[:, 1]*rate, -.45, .45) * np.clip((tick-25)/10, 0, 1)
    target[:, 4] = np.clip(target[:, 4] + correction, -1.55, 1.55)
    target[:, 14] = np.clip(target[:, 14] - correction, -1.55, 1.55)
    # 歩行が続くと前傾が崩れることがあります。歩行中の目標前傾角と補正量も別に学習します。
    if gains.shape[1] == 5:
        adjust = gains[:, 2] * (pitch - gains[:, 3]) + gains[:, 4] * rate
        adjust = np.clip(adjust, -.2, .2) * np.clip((tick-80)/25, 0, 1)
        target[:, 4] = np.clip(target[:, 4] + adjust, -1.55, 1.55)
        target[:, 14] = np.clip(target[:, 14] - adjust, -1.55, 1.55)
