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


def long_walk(body, feet):
    # 起立後、最初に姿勢を崩すまでの時間を数えます。転倒後に滑った距離は無効です。
    x, y, z, w, qx, qy, qz = body[:, 50:].transpose(2, 0, 1)
    stable = (z > .097) & (2 * (qx**2 + qy**2) < .08)
    duration = np.cumprod(stable, axis=1).mean(1)
    # 両脚を交互に持ち上げながら、横ずれを抑えて進む候補を優先します。
    delta = feet[:, 50:, 0, 2] - feet[:, 50:, 1, 2]
    alternating = (delta.min(1) < -.004) & (delta.max(1) > .004)
    straight = x[:, -1] - x[:, 0] - abs(y[:, -1])
    return duration + stable.all(1) * (1 + alternating + np.clip(straight, -.5, 4.))


def alternations(d):
    """左右の足首の高低差が 4 mm を超え、同じ側が 3 標本続いた交代だけを数える。"""
    side = np.where(abs(d) > .004, np.sign(d), 0)
    valid = (side[:, 2:] == side[:, 1:-1]) & (side[:, 2:] == side[:, :-2]) & (side[:, 2:] != 0)
    return np.array([np.count_nonzero(np.diff(row[mask])) for row, mask in zip(side[:, 2:], valid)])


def gait(body, feet):
    """足を交互に上げているかを重視する。長さの違う試行を同じ時間尺度で採点する。"""
    x, y, z, w, qx, qy, qz = body[:, 50:].transpose(2, 0, 1)
    upright = (z > .097) & (2 * (qx*qx + qy*qy) < .08)
    ticks = x.shape[1]
    # 左右の足の高低が入れ替わるたびに加点。単発の衝撃を歩数に数えないよう 3 標本を必要とする。
    d = feet[:, 50:, 0, 2] - feet[:, 50:, 1, 2]
    changes = alternations(d)
    # 片側だけを上げる解を避ける。持ち上げ量が十分なら、さらに高くしても加点しない。
    peak = np.minimum(d.max(1), -d.min(1))
    lift = np.minimum(np.maximum(d, 0).mean(1), np.maximum(-d, 0).mean(1))
    # 50 Hz では 1 標本あたりの距離 × 50 が m/s。速度点は約 7 cm/s で頭打ちにし、
    # 10 cm/s を超えた分を減点する。高速な滑走だけで得点を稼がないようにする。
    speed = np.clip((x[:, -1] - x[:, 0]) * 1200 / ticks, -2, 1.7)
    speed -= np.clip((x[:, -1] - x[:, 0]) * 250 / ticks - .5, 0, 1.2)
    return (5 * upright.mean(1) + 10 * upright.all(1) + np.clip(peak * 120, 0, .95)
            + np.minimum(lift * 600, 1.1) + changes * 23 / ticks + speed
            - np.minimum(abs(y).mean(1) * 14, 3) - abs(qz).mean(1) * 5)


def sustained_gait(body, feet):
    """長時間試行では転倒までの長さを評価し、完走した場合だけ前進と交代を加点する。"""
    x, y, z, w, qx, qy, qz = body[:, 50:].transpose(2, 0, 1)
    stable = (z > .097) & (2 * (qx*qx + qy*qy) < .08)
    duration = np.cumprod(stable, axis=1).mean(1)
    d = feet[:, 50:, 0, 2] - feet[:, 50:, 1, 2]
    stride = np.minimum(alternations(d) * 10 / x.shape[1], 1)
    progress = np.clip(x[:, -1] - x[:, 0], -1, 2)
    drift = 2 * abs(y).mean(1) + abs(qz).mean(1)
    return 5 * duration + stable.all(1) * (5 + stride + progress - drift)
