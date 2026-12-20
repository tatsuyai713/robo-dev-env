"""VISION の追加学習。前段で球の領域を学び、後段で検出を採用するかを学びます。

最初はオプションなしで実行し、その出力を --calibrate に渡します。
どちらも入力は vision.json のあるフォルダー、出力は新しいフォルダーです。
ここで小さくするのは正解画像に対する損失です。運転の良し悪しは PLAN の報酬で扱います。"""

import argparse
import json
from pathlib import Path

import torch
import visual
from backgrounds import (
    backdrop,
    floor_overlay,
    floors,
    muzzle_overlay,
    muzzles,
    scenery,
)
from image_actor import (
    PALETTE,
    RGB_TO_YUV,
    decode,
    fit_presence,
    mirror_,
    pixels,
    scenes,
)
from torch.nn import functional as F


def batch(n, device):
    # 画像全体を 45 行 × 80 列に縮小したときの見え方を再現します。
    # 背景を縦横 2 倍で描いてから平均し、色付き図形の境界が極端に鋭くなるのを防ぎます。
    bg = F.avg_pool2d(scenery(n, 90, 160, device), 2)
    floor, tiles = floor_overlay(n, 45, 80, device, p=0.8)
    bg = bg + floor * (tiles - bg)
    # 画像ごとに中心・半径・有無・色を変えます。半径に乱数の二乗を使い、
    # 遠くの小さな球が多くなるようにします。座標と半径の単位は格子のマスです。
    u = torch.rand(n, 10, device=device)
    x = (u[:, 0] - 0.5) * 55 + 39.5
    y = (u[:, 1] - 0.5) * 31 + 23
    radius = 1.1 + 6.4 * u[:, 2].square()
    dx = torch.arange(80, device=device)[None, None, :] - x[:, None, None]
    dy = torch.arange(45, device=device)[None, :, None] - y[:, None, None]
    dist = torch.hypot(dx, dy)
    # 中心からの距離で塗り分けます。輪郭は 0〜1 の中間値にし、
    # 約 22% は球を消して「背景だけのときは何も検出しない」例にします。
    mask = (radius[:, None, None] + 0.5 - dist).clamp(0, 1) * (u[:, 3] > 0.22)[:, None, None]
    rgb = u.new_tensor(PALETTE)[(6 * u[:, 4]).long()]
    rgb = (rgb * (0.67 + 0.4 * u[:, 5:6]) + 35 * (u[:, 6:9] - 0.5)).clamp(0, 255)
    # 実行時の pixels() と同じ明るさ・色差の尺度へ変換した後、背景に重ねます。
    fg = (rgb @ u.new_tensor(RGB_TO_YUV) - u.new_tensor([110, 0, 0])) / u.new_tensor([110, 112, 112])
    img = bg + (fg[:, :, None, None] - bg) * mask[:, None]
    # 砲口が球を隠した部分は正解からも除きます。画像だけに小さなノイズを加えます。
    cover, colour = muzzle_overlay(n, 45, 80, device)
    img = img + cover * (colour - img)
    return img + 0.008 * torch.randn_like(img), mask * (1 - cover[:, 0])


def refine(vision, device, steps):
    # 既に色を見分ける CNN は小さく、周りの形を見る context は大きく更新します。
    opt = torch.optim.Adam(
        [
            {'params': vision.context.parameters(), 'lr': 0.004},
            {'params': vision.cnn.parameters(), 'lr': 0.0015},
        ]
    )
    for i in range(steps):
        # 最後の 2 割は学習率を 1/4 に下げ、仕上げで重みが振れ過ぎるのを防ぎます。
        if i == steps * 4 // 5:
            for group in opt.param_groups:
                group['lr'] *= 0.25
        img, target = batch(24, device)
        logit = vision.attention(vision.cnn[:4](img))[:, 0]
        prob = logit.sigmoid()
        # 離れた場所に強い反応が 1 つあるだけでも、位置の分散から推定する直径は
        # 大きくなります。背景に出た反応だけを取り出して、後の第 3 項で抑えます。
        bg = prob.square() * (target == 0)
        # 第 1 項は各マスの正解とのずれ。シグモイド変換前の値を渡します。
        loss = F.binary_cross_entropy_with_logits(logit, target)
        # 第 2 項は領域の重なり（Dice 損失）。小さな球が背景の数に埋もれるのを防ぎます。
        # 分母と分子に 1 を足すので、正解と予測がともに空なら損失は 0 です。
        loss += (
            0.2
            * (
                1
                - (2 * (prob * target).sum((1, 2)) + 1)
                / (prob.square().sum((1, 2)) + target.square().sum((1, 2)) + 1)
            ).mean()
        )
        # 第 3 項は画像ごとに背景で強く反応した上位 12 マスの平均です。
        # 0.35 を上げる実験では、誤検出と一緒に遠くの球の見落としも数えます。
        loss += 0.35 * bg.flatten(1).topk(12, dim=1).values.mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        # 左右を反転した場面で検出に偏りが出ないよう、畳み込みの重みを対称に戻します。
        mirror_(vision)
        if (i + 1) % 250 == 0:
            print(i + 1, loss.item(), bg.sum((1, 2)).mean().item(), flush=True)
    fit_presence(vision, device)


@torch.no_grad()
def calibration_data(model, device, batches=240):
    # 出力層の重みとバイアスを 2 倍にし、球らしさを 0 または 1 に寄せます。
    # 同じ重みに繰り返し掛けると過度に鋭くなるので、この段階は各候補につき 1 回です。
    # 最初の合成画像も残し、追加した撮影条件だけに偏らないようにします。
    for layer in (model.cnn[-1], model.context[-1]):
        layer.weight.mul_(2)
        layer.bias.mul_(2)
    data, labels = scenes(model, device)
    features, targets = [data], [labels]
    n = 8 * len(PALETTE)
    zero = torch.zeros(n, device=device)
    for k in range(batches):
        generator = torch.Generator(device=device).manual_seed(235613 + k)

        def rand(generator=generator):
            return torch.rand(n, generator=generator, device=device)

        floor = floors(n, device, generator, p=0.85)
        floor.update(x0=zero, y0=zero)
        muzzle = muzzles(n, device, generator)
        distance = 0.44 + 1.38 * rand()
        tilt = 0.34 * rand()
        side = (rand() - 0.5) * distance * 0.9
        color = torch.tensor(PALETTE, device=device).repeat(8, 1) * (0.75 + 0.25 * rand()[:, None])
        # 約 55% は距離を負にして球をカメラの後ろに置きます。背景は残したままです。
        present = rand() < 0.45
        frame, mask = visual.camera(
            torch.where(present, distance, -distance),
            side,
            zero + visual.BALL_RADIUS - visual.PAN_HEIGHT,
            zero,
            tilt,
            color,
            labels=True,
            background=backdrop(n, device, 932000 + k),
            floor=floor,
            muzzle=muzzle,
        )
        encoded = model.encode(pixels(frame))
        detection = decode(encoded, model.score(encoded))
        area = mask.sum((1, 2)).float()
        x = (mask.sum(1) * torch.arange(mask.shape[2], device=device)).sum(1) / area.clamp_min(1)
        y = (mask.sum(2) * torch.arange(mask.shape[1], device=device)).sum(1) / area.clamp_min(1)
        # 正解マスクの重心を元画像の画素単位で求めます。球が見えていても、
        # 中心が左右または上下に 15 画素以上ずれた検出は不採用の教師にします。
        localized = ((detection[:, 1] - x).abs() < 15) & ((detection[:, 2] - y).abs() < 15)
        features.append(encoded)
        targets.append(((area > visual.VISIBLE_AREA) & localized).float())
    return torch.cat(features), torch.cat(targets)


def calibrate(model, device, steps, batches=240):
    features, targets = calibration_data(model, device, batches)
    # 特徴抽出器は固定します。更新するのは「この検出を採用するか」を決める層だけです。
    opt = torch.optim.Adam(model.presence.parameters(), lr=0.002)
    for _ in range(steps):
        idx = torch.randint(len(features), (512,), device=device)
        truth = targets[idx]
        # 採用例の重みは 1、不採用例は 4。誤検出による不要な駆動を重く扱います。
        loss = F.binary_cross_entropy_with_logits(
            model.score(features[idx]), truth, weight=1 + 3 * (1 - truth)
        )
        opt.zero_grad()
        loss.backward()
        opt.step()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('dest', type=Path)
    parser.add_argument('--calibrate', action='store_true', help='追加学習済みの認識器を使い、検出の採否を学ぶ')
    parser.add_argument('--steps', type=int)
    parser.add_argument('--seed', type=int)
    args = parser.parse_args()
    if args.steps is None:
        args.steps = 4000 if args.calibrate else 3000
    if args.seed is None:
        args.seed = 356 if args.calibrate else 137
    if args.steps <= 0:
        parser.error('--steps must be positive')
    # 既存の結果は上書きしません。計画と認識の組み合わせを保つため別名で保存します。
    args.dest.mkdir()
    visual.torch = torch
    device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
    visual.deterministic(device)
    torch.manual_seed(args.seed)
    model = visual.load_vision(args.source, device)
    stage = calibrate if args.calibrate else refine
    stage(model, device, args.steps)
    weights = {k: v.detach().cpu().tolist() for k, v in model.state_dict().items() if k not in ('gx', 'gy')}
    score = visual.vision_score(model, device)
    print('floor score', score, flush=True)
    (args.dest / 'vision.json').write_text(
        json.dumps(
            {
                'schema': visual.ENCODER_SCHEMA,
                'seed': args.seed,
                'optics': visual.OPTICS,
                'weights': weights,
                'vision_scores': [score],
                'source': args.source.name,
                'stage': stage.__name__,
                'steps': args.steps,
            },
            allow_nan=False,
        )
    )
