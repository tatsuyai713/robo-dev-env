"""目標点の生成と試行の終了条件。テンソルは機体ごとに 1 行です。"""
import torch

STEPS = 32         # 1 回の試行の長さ。1 ステップは 0.1 秒
RADIUS = .25       # 終了時の目標までの許容距離 m
EVAL_SEED = 20261217
SCENARIO = 'forward'


# 開始時の目標分布の幅。1.0 で固定、0.5 で半分から全幅まで広げます。
START_FRACTION = 1.0
fraction = 1.0


def set_progress(progress):
    global fraction
    if not 0 < START_FRACTION <= 1:
        raise ValueError('START_FRACTION は 0 より大きく 1 以下です')
    fraction = START_FRACTION + (1.0 - START_FRACTION)*progress


def goals(envs, generator):
    """目標の X、Y（m）をそれぞれ長さ envs.count のテンソルで返します。"""
    u = torch.rand((2, envs.count), generator=generator, device=envs.device)
    return .4 + .4*fraction*u[0], fraction*(.5*u[1] - .25)


def outcome(envs, distance, elapsed):
    """成功と終了の bool テンソルを返します。転倒は常に失敗、未終了の行は STEPS で打ち切ります。"""
    success = (elapsed >= STEPS) & (distance <= RADIUS) & ~envs.fallen
    return success, success | envs.fallen
