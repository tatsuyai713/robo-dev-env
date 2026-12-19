"""課題を書くファイル。目標点の出し方と、試行の長さ、成功と終了の条件を決めます。

試行（エピソード）は、ダックを開始位置に立たせてから、STEPS ステップ（1 ステップ 0.1 秒）歩かせる 1 回分です。
duck train NAME は、試行のはじめに goals() で目標点を決めて、モデルの入力 target（/microduck/goal）として渡し、
1 ステップ進めるたびに outcome() で成功と終了を判定します（SDK の duck_ppo.GoalEnv）。
報酬は reward.py に書きます。

テンソルはどれも長さ envs.count（1 行が 1 匹のダック）で、envs.device（CPU か GPU）の上にあります。
座標は、試行のはじめのダックの位置が原点、はじめの正面が +x、左が +y です（単位 m。アプリでは odom 座標）。

学習の後の成績（duck train の「評価」、manifest.json の evaluation）は、このファイルではなく SDK の
元のひな形の task.py と reward.py で測ります（EVAL_SEED、SCENARIO はそのためのものです）。
"""
import torch

STEPS = 32         # 1 回の試行の長さ。1 ステップは 0.1 秒（32 で 3.2 秒）
RADIUS = .25       # 終了時の目標までの許容距離 m。duck sim --x --y の合格判定（0.25 m）と同じ値です
EVAL_SEED = 20261217  # 学習後の評価で目標点を作る乱数の初期値（評価は SDK のひな形の値を使います）
SCENARIO = 'forward'  # 評価の記録に残す課題の名前


# 開始時の目標分布の幅。1.0 で固定、0.5 で半分から全幅まで広げます。
# 学習の進み具合に合わせて課題を少しずつ難しくする（カリキュラム）ときに使います。
START_FRACTION = 1.0
fraction = 1.0


def set_progress(progress):
    """SDK が反復のたびに呼びます。progress は 0（最初の反復）から 1（最後の反復）まで増えます。"""
    global fraction
    if not 0 < START_FRACTION <= 1:
        raise ValueError('START_FRACTION は 0 より大きく 1 以下です')
    fraction = START_FRACTION + (1.0 - START_FRACTION)*progress


def goals(envs, generator):
    """目標の X、Y（m）をそれぞれ長さ envs.count のテンソルで返します。"""
    # 1. 0〜1 の一様乱数を 2 行（X 用と Y 用）作ります。generator を使うと、seed が同じなら同じ目標になります
    u = torch.rand((2, envs.count), generator=generator, device=envs.device)
    # 2. X は前方 0.4〜0.8 m、Y は左右 -0.25〜+0.25 m（fraction が 1 のとき）
    return .4 + .4*fraction*u[0], fraction*(.5*u[1] - .25)

    # 調整の例（上の return を消して、使う行の # を外します）
    # 例 1. もっと遠くまで。X を 0.4〜1.2 m にします（遠いぶん STEPS も増やします。例 STEPS = 64）
    # return .4 + .8*fraction*u[0], fraction*(.5*u[1] - .25)
    # 例 2. 横や後ろも。半径 0.4〜0.8 m の円周上のどこかにします（向きを変える動きも学習します）
    # angle, radius = 2*torch.pi*u[0], .4 + .4*u[1]
    # return radius*torch.cos(angle), radius*torch.sin(angle)


def outcome(envs, distance, elapsed):
    """成功と終了の bool テンソルを返します。転倒は常に失敗、未終了の行は STEPS で打ち切ります。"""
    # distance: いまの目標までの距離 m（長さ envs.count）。elapsed: 試行のはじめからのステップ数（整数 1 個）
    # 成功: 最後のステップ（STEPS）で目標から RADIUS 以内にいて、転んでいない
    success = (elapsed >= STEPS) & (distance <= RADIUS) & ~envs.fallen
    # 終了: 成功したか、転んだ（終了したダックは、その試行の残りのあいだ速度 0 を送ります）
    return success, success | envs.fallen

    # 調整の例
    # 例. 着いたらすぐ成功にする（時間を待たない）。速く着くことを覚えやすくなります
    # success = (distance <= RADIUS) & ~envs.fallen
    # return success, success | envs.fallen
