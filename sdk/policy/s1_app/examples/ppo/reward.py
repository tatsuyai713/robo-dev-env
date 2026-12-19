"""報酬を書くファイル（目標点へ向かう課題のサンプル）。

報酬は、1 ステップ（モデルを 1 回呼んで車体を dt 秒動かすこと）ごとの「よさ」の点数です。
学習は、1 回の試行（エピソード。目標点を 1 つ決めて、着くか時間切れになるまで動かす 1 回分）の
報酬の合計が大きくなるように、モデルの重みを少しずつ直します。

reward() の引数。previous、distance、reached は形 (車体の数,) の torch のテンソルで、全部の車体を一度に計算します。
  previous  このステップの前の、目標までの距離 m
  distance  このステップの後の、目標までの距離 m
  reached   目標に着いた車体が True のテンソル（task.py の terminated() の結果）
  speed     速度の上限 m/s（model.py の SPEED。数値 1 個）
  dt        1 ステップの時間 s（数値 1 個）
戻り値は、車体ごとの報酬。形 (車体の数,) の浮動小数点のテンソルで、引数と同じ装置（CPU か GPU）に置きます。
学習は CPU でも GPU でも同じこの関数を使うので、numpy ではなく torch の演算だけで書きます。
"""


def reward(previous, distance, reached, speed, dt):
    """前後の距離 m と到達マスクから、車体ごとの報酬 (N,) を返します。"""
    # 近づいた距離を、最高速度で 1 ステップ進んだときの距離で割る（全速で近づくと 1）。着いたら 2 を加える
    progress = (previous - distance) / (speed * dt)
    return progress + 2 * reached
