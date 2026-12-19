"""課題を書くファイル（目標点へ向かう課題のサンプル）。目標点の出し方と、試行を終える条件を決めます。

試行（エピソード）は、目標点を 1 つ決めて、着くか時間切れになるまで車体を動かす 1 回分です。
  HORIZON       1 回の試行の最大ステップ数。これを過ぎると時間切れで、SDK が試行を終えます
  targets()     試行の始めに呼ばれ、車体ごとの目標点を「今の位置から見た方位と距離」で返します
  terminated()  毎ステップ呼ばれ、目標に着いた（試行を終える）車体を True で返します
引数と戻り値は torch のテンソルで、全部の車体を一度に計算します（形 (車体の数,)）。
学習の成績（評価）は、このファイルとは別の、全モデル共通の決まった条件で測ります。
"""
import math
import torch

# 20 Hz で 120 ステップ（6 秒）。MuJoCo は全車体を一括、Isaac は車体ごとにリセットします。
HORIZON = 120


# 開始時の目標分布の幅。1.0 で固定、0.5 で半分から全幅まで広げます。
START_FRACTION = 1.0
fraction = 1.0


def set_progress(progress):
    """学習の進み具合 progress（0〜1）に合わせて、目標までの距離の幅を広げます。"""
    global fraction
    if not 0 < START_FRACTION <= 1:
        raise ValueError('START_FRACTION は 0 より大きく 1 以下です')
    fraction = START_FRACTION + (1.0 - START_FRACTION)*progress


def targets(count, device):
    """車体の現在位置から目標までの方位 rad（世界座標系）と距離 m を各 (count,) で返します。"""
    # 方位はどの向きも同じ確率。距離は 0.10 m から 0.30 m（fraction が 1 のとき）
    angle = torch.empty(count, device=device).uniform_(-math.pi, math.pi)
    radius = torch.empty_like(angle).uniform_(.10, .10 + .20*fraction)
    return angle, radius


def terminated(distance, tolerance):
    """目標に到達した車体のマスク。時間切れは SDK が処理します。"""
    # distance は目標までの距離 m、tolerance は model.py の TOLERANCE（この距離以内なら到達）
    return distance <= tolerance
