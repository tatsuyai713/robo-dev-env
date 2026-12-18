"""学習用の目標と終了条件。評価は全モデル共通の固定条件を使います。"""
import math
import torch

# 20 Hz で 120 ステップ。MuJoCo は全車体を一括、Isaac は車体ごとにリセットします。
HORIZON = 120


# 開始時の目標分布の幅。1.0 で固定、0.5 で半分から全幅まで広げます。
START_FRACTION = 1.0
fraction = 1.0


def set_progress(progress):
    global fraction
    if not 0 < START_FRACTION <= 1:
        raise ValueError('START_FRACTION は 0 より大きく 1 以下です')
    fraction = START_FRACTION + (1.0 - START_FRACTION)*progress


def targets(count, device):
    """車体の現在位置から目標までの方位 rad（世界座標系）と距離 m を各 (count,) で返します。"""
    angle = torch.empty(count, device=device).uniform_(-math.pi, math.pi)
    radius = torch.empty_like(angle).uniform_(.10, .10 + .20*fraction)
    return angle, radius


def terminated(distance, tolerance):
    """目標に到達した車体のマスク。時間切れは SDK が処理します。"""
    return distance <= tolerance
