"""PC 用ライブラリ・SIM・実機がなくても C++17 共通推論と学習時の計算を比較できる。"""
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize('fused_graph', [False, True])
def test_cpp_matches_network(tmp_path, monkeypatch, fused_graph):
    torch = pytest.importorskip('torch')
    monkeypatch.syspath_prepend(str(HERE))
    import fused
    import image_actor
    import portable
    import visual
    monkeypatch.setattr(visual, 'torch', torch, raising=False)
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(46)
        net = image_actor.Vision()
        frames, j, _ = fused.batch(6, 1000)
        if fused_graph:
            net = fused.Actor(net)
            # 常に停止する出力だけで照合を通さない。
            visible = net.detect(frames, j)[:, 0]
            assert visible.any() and not visible.all()
        portable.generate(tmp_path, net.eval(), frames, j if fused_graph else None)
    code = (tmp_path/'infer.cpp').read_text()
    assert code == (HERE/"inference.cpp").read_text()
    assert 'torch/script' not in code and '/sim' not in code
    assert 'weights.hpp' in code
