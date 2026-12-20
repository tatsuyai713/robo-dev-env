"""認識の重みを読み込み、前処理を含めて SIM の C++ から呼べる形式に固定する。"""
import argparse
from pathlib import Path
import sys

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import visual


def export(source, output):
    visual.torch = torch
    torch.set_num_threads(2)
    model = visual.load_vision(source, 'cpu')
    # カメラと同じ YUY2 の画像を用意し、変換前後の 7 出力を比較する。
    # 左右のボールのほか、画角の外にボールがある画像も通す。
    x = torch.tensor([.8, 1., .9])
    zero = torch.zeros_like(x)
    frames = visual.camera(x, torch.tensor([.15, -.2, 2.]), zero + visual.BALL_RADIUS - visual.PAN_HEIGHT,
                           zero, zero, torch.eye(3) * 230.)
    with torch.no_grad():
        graph = torch.jit.freeze(torch.jit.trace(model, frames[:1]))
        for frame in frames.split(1):
            torch.testing.assert_close(graph(frame), model(frame), atol=1e-4, rtol=1e-4)
        graph.save(str(output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('出力ファイルは既に存在します')
    export(args.source, args.output)
