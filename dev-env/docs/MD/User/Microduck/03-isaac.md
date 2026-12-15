# 03　Microduck｜Isaac Sim で学習する

[01 のセットアップ](01-drive.md) で Isaac のイメージを作成済みです。02 の MuJoCo で学習を終えた場合は [04](04-application.md) に進めます。

NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されることを確認します。イメージを作り直す場合のみ、次を実行します。

```bash
./dev-env/scripts/isaac build
```

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を確認し、同意する場合だけ以下を実行します。同意設定はコマンドごとに指定します。

## 何を学習するか

前方 16～30 cm、左右のずれが最大 3.5 cm の目標を試します。既存の歩行モデルに渡す前後・左右の速度を調整します。Microduck の USD を読み込み、関節を駆動します。

## 実験名を決めて実行する

```bash
ACCEPT_EULA=Y ./dev-env/scripts/isaac import-microduck
run=microduck-isaac-01
ACCEPT_EULA=Y ./sdk/learn train microduck "$run" --engine isaac --seed 42
dir=dev-env/artifacts/microduck-goal/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

**確認**　evaluation の reached と fallen を見て、転倒がなく目標に到達した条件を確認します。 `weights.hpp` と `control.hpp` ができたら 04 へ進みます。実験名は上書きできません。再試行するときは末尾の数字を変えます。 GPU のメモリが不足したら、ほかの SIM を終了して空きを確認します。

---

[次へ　04　自分の C++ を書いてビルドする](04-application.md)
