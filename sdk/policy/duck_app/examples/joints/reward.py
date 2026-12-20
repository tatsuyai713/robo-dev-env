"""重みの採点。各行は別の機体、各列は 20 ms ごとの観測です。"""
import numpy as np


def score(body, feet, walking):
    x, y, z, w, qx, qy, qz = body.transpose(2, 0, 1)
    # 胴体の上向きと鉛直のなす角の 1 - cos。直立なら 0、横倒しで 1 です。
    tilt = 2 * (qx**2 + qy**2)
    stable = (z > .097) & (tilt < .08)
    # 座ったまま安定する解を避け、高さに加点します。跳び上がっても上限を超えません。
    stand = np.minimum(z, .117) * 18 - tilt * 4 - abs(y) - qz**2
    result = (stand + .6 * stable)[:, 20:].mean(1)
    if walking:
        # 左右の足首の高さの差が周期的に変わると加点します。
        step = feet[:, 45:, 0, 2] - feet[:, 45:, 1, 2]
        result += 1.5 * stable[:, 40:].mean(1)
        # 起立時の勢いや前に倒れて稼いだ距離は、前進の得点に含めません。
        result += 6 * (x[:, -1] - x[:, 40]) * stable[:, -1] - abs(y[:, -1]) * 3
        result += 35 * np.minimum(step.std(1), .012)
    else:
        result -= abs(x[:, -1]) * 2
    return result


def endurance(body):
    # 長い試行では、姿勢を維持した時間と前進を評価します。転倒した候補に距離の点は与えません。
    upright = (body[:, :, 2] > .097) & (np.abs(body[:, :, 5]) < .195)
    return upright.sum(1) + 80 * body[:, -1, 0] * upright[:, -1]
