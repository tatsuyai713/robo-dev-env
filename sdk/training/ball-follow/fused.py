"""VISION＋PLAN の一体型。PC の SIM で使う TorchScript モデルを 1 個作ります。

入力はカメラ画像とジンバル角です。認識の重みを読み、行動出力層を模範指令で学習します。
分離型の plan.json や PPO の報酬関数は使いません。学習の目標は demonstration と plan_loss です。"""

import argparse
from pathlib import Path

import image_actor as a
import torch
import visual as v
from backgrounds import backdrop, floors, muzzles
from torch import nn


class Actor(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder
        # 認識の結果 7 個と首の角度 2 個を入力し、速度 4 個と RGB 3 個を出力します。
        # 隠れ層の幅を変えると計算量も変わるため、SIM で指令の配信頻度も比較します。
        self.head = nn.Sequential(nn.Linear(9, 96), nn.SiLU(), nn.Linear(96, 48), nn.SiLU(), nn.Linear(48, 7))

    def policy(self, x):
        # 左右反転した入力も同じ層に通します。入力の水平位置と首の左右角を反転し、
        # 出力の旋回と首の左右速度の符号を元に戻して平均すると、左右の偏りを抑えられます。
        mirror = x.new_tensor([1.0, -1.0, 1.0, 1.0, 1.0, 1.0, 1.0, -1.0, 1.0])
        axes = x.new_tensor([1.0, -1.0, -1.0, 1.0, 1.0, 1.0, 1.0])
        return 0.5 * (self.head(x) + self.head(x * mirror) * axes)

    def detect(self, frame, j):
        # frame は [枚数, 360, 1280] の YUY2 バイト列、j は左右・上下の角度 [rad] です。
        # 画像を 8×8 画素ごとにまとめ、各マスの球らしさを CNN で求めます。
        image = a.pixels(frame)
        enc = self.encoder
        h = enc.cnn[:4](image)
        w = enc.attention(h).sigmoid().square()
        # 突出した 1 マスより、まとまって反応する場所を優先するため、5×5 マスの平均を使います。
        # 平らに並べた配列の位置を列数 80 で割り、余りを列、商を行として取り出します。
        energy = nn.functional.avg_pool2d(w, 5, 1, 2)
        peak = energy.flatten(1).argmax(1)
        x = peak % 80
        y = peak // 80
        # 8 画素の区間 0〜7 の中心は 3.5 です。格子上の位置を元の画像の画素単位に戻します。
        dx = enc.gx * 128 + 320 - (8 * x[:, None] + 3.5)
        dy = enc.gy * 96 + 180 - (8 * y[:, None] + 3.5)
        # 床に置いた球の見かけの直径を、画像の位置と首の上下角から推定します。
        # 直径の 66% に 11 画素の余白を加え、離れた背景の反応を集計から除きます。
        radius = v.floor_diameter(8 * x + 3.5, 8 * y + 3.5, j[:, 1], margin=0).clamp(20, 112) * 0.66 + 11
        radial = dx[:, None, :].square() + dy[:, :, None].square()
        w = w * (radial < radius[:, None, None].square())[:, None]
        scale = w.sum((2, 3))
        # 重みの合計をほぼ 1 にします。反応が全くない画像でもゼロで割らないようにします。
        w = w / (scale[:, :, None, None] + 0.001)
        # 順に CNN 特徴 12 個、色 3 個、重心 2 個、面積 1 個、位置の二乗平均 2 個です。
        # この 20 個の順番は image_actor.decode と検出の採否を決める層に合わせます。
        f = torch.cat(
            (
                (w * h).sum((2, 3)),
                (w * image).sum((2, 3)),
                (w.sum(2) * enc.gx).sum(2),
                (w.sum(3) * enc.gy).sum(2),
                torch.log1p(scale) / 4,
                (w.sum(2) * enc.gx.square()).sum(2),
                (w.sum(3) * enc.gy.square()).sum(2),
            ),
            1,
        )
        d = a.decode(f, enc.score(f))
        expected = v.floor_diameter(d[:, 1], d[:, 2], j[:, 1], margin=0.0)
        # 画像から測った直径と、床の球なら見えるはずの直径を比較します。
        # 比率の幅を狭めると背景を除きやすくなりますが、部分的に隠れた球も失いやすくなります。
        ratio = d[:, 3] / expected.clamp_min(1.0)
        valid = v.seen(d, j[:, 1]) & (ratio > 0.47) & (ratio < 1.60)
        # 距離制御の揺れを減らすため、幾何計算の直径を 83%、画像で測った直径を 17% 使います。
        size = 0.83 * expected + 0.17 * d[:, 3]
        return a.Plan.inputs(valid, d[:, 1], d[:, 2], size, d[:, 4:7], j[:, 0], j[:, 1])

    def forward(self, frame, j):
        x = self.detect(frame, j)
        # 先頭列は検出を採用したときだけ 1 です。未検出なら速度と LED の全出力をゼロにします。
        return a.commands(self.policy(x)) * x[:, :1]


def batch(n, k=0):
    # ミニバッチ番号ごとに乱数を固定し、実験間で同じ画像を比較できるようにします。
    g = torch.Generator().manual_seed(184529 + k)
    rand = lambda: torch.rand(n, generator=g)
    z = torch.zeros(n)
    dist = 0.58 + rand() * 1.0
    side = (rand() - 0.5) * 0.7 * dist
    j = torch.stack((rand() * 0.4 - 0.2, rand() * 0.34), 1)
    # 6 色を均等に使うため n は 6 の倍数です。明るさは画像ごとに変えます。
    rgb = torch.tensor(a.PALETTE).repeat(n // 6, 1) * (0.77 + 0.22 * rand()[:, None])
    floor = floors(n, 'cpu', g, p=0.85)
    floor.update(x0=z, y0=z)
    # 3 回に 2 回は背景に図形を追加します。mask は教師データを作るためだけに使い、
    # 推論するモデルには渡しません。実行時にも手に入る情報だけを入力します。
    frame, mask = v.camera(
        dist,
        side,
        z + v.BALL_RADIUS - v.PAN_HEIGHT,
        z,
        j[:, 1],
        rgb,
        labels=True,
        background=backdrop(n, 'cpu', 304012 + k) if k % 3 else None,
        floor=floor,
        muzzle=muzzles(n, 'cpu', g),
    )
    # 見えている球の画素数で各軸の一次モーメントを割り、正解の重心を求めます。
    area = mask.sum((1, 2)).float().clamp_min(1)
    x = (mask.sum(1) * torch.arange(640)).sum(1) / area
    y = (mask.sum(2) * torch.arange(360)).sum(1) / area
    target = a.Plan.inputs(
        area > v.VISIBLE_AREA, x, y, v.floor_diameter(x, y, j[:, 1], margin=0), rgb / 255, j[:, 0], j[:, 1]
    )
    return frame, j, target


def train(source, output):
    v.torch = torch
    torch.set_num_threads(3)
    torch.manual_seed(43)
    net = Actor(v.load_vision(source, 'cpu'))
    # 前半は 512 件ずつ模擬入力を作り、模範指令との差を小さくします。
    # 3000 回を過ぎたら学習率を下げて調整します。更新対象は行動出力層だけです。
    opt = torch.optim.Adam(net.head.parameters(), lr=0.004)
    for i in range(4000):
        if i == 3000:
            opt.param_groups[0]['lr'] = 0.0007
        x = a.plan_samples(512, 'cpu')
        loss = a.plan_loss(net.policy(x), x, *a.demonstration(x))
        opt.zero_grad()
        loss.backward()
        opt.step()
        if (i + 1) % 1000 == 0:
            print('imitation', i + 1, loss.item(), flush=True)
    # 後半は背景を含む実際の合成画像を使います。認識の重みを固定したまま、
    # 認識器が推定した値から正解位置に対する模範指令を出せるように調整します。
    net.encoder.requires_grad_(False)
    opt = torch.optim.Adam(net.head.parameters(), lr=0.0003)
    for k in range(72):
        frame, j, target = batch(12, k)
        obs = net.detect(frame, j)
        # 両方が検出済みで、正規化した中心のずれが各軸 0.08 未満の例を選びます。
        # 別の物体を見ているときに球へ向かう指令を教えないためです。
        keep = (obs[:, 0] > 0) & (target[:, 0] > 0) & ((obs[:, 1:3] - target[:, 1:3]).abs().amax(1) < 0.08)
        if not keep.any():
            continue
        m, c = a.demonstration(target[keep])
        loss = a.plan_loss(net.policy(obs[keep]), obs[keep], m, c)
        opt.zero_grad()
        loss.backward()
        opt.step()
        if k % 12 == 0:
            print('image', k, loss.item(), flush=True)
    net.eval()
    with torch.no_grad():
        frame, j, _ = batch(24, 1000)
        # 推論だけを 1 本の計算グラフに保存します。1 枚で変換し、別のバッチサイズでも
        # 元の計算と一致すること、全件停止のモデルになっていないことを確認します。
        graph = torch.jit.freeze(torch.jit.trace(net, (frame[:1], j[:1])))
        out = graph(frame, j)
        torch.testing.assert_close(out, net(frame, j), atol=1e-4, rtol=1e-4)
        print(
            'max_diff', float((out - net(frame, j)).abs().max()), 'active', int((out[:, 4:].sum(1) > 0).sum())
        )
        assert (out[:, 4:].sum(1) > 0).sum() > 12
        graph.save(str(output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='vision.json がある学習結果のディレクトリ')
    parser.add_argument('output', type=Path, help='新しく作る action.pt のパス')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('出力先にファイルが存在します')
    train(args.source, args.output)
