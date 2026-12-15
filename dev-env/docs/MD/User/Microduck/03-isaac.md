# 03　Isaac Sim での学習（Microduck）

Isaac のイメージは、[01 のセットアップ](01-drive.md) で作成済みです。02 の MuJoCo で学習を終えている場合は、この章を飛ばして [04](04-application.md) に進めます。

この章には NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されるかどうかを見てください。次のコマンドは、イメージを作り直す場合にだけ実行します。

```bash
./dev-env/scripts/isaac build
```

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## 学習するモデル

目標は、前方 16～30 cm、左右のずれが最大 3.5 cm の範囲で試します。学習で調整するのは、既存の歩行モデルに渡す前後と左右の速度です。Isaac Sim では Microduck の USD を読み込み、関節を駆動します。

## 学習の実行

```bash
ACCEPT_EULA=Y ./dev-env/scripts/isaac import-microduck
run=microduck-isaac-01
ACCEPT_EULA=Y ./sdk/learn train microduck "$run" --engine isaac --seed 42
dir=dev-env/artifacts/microduck-goal/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

学習が終わったら、表示された evaluation の reached と fallen を見て、転倒せずに目標へ到達した条件を確かめます。`weights.hpp` と `control.hpp` ができていれば 04 へ進めます。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。GPU のメモリが足りなくなった場合は、ほかの SIM を終了してから空きを調べます。

---

[次へ　04　C++ 制御コードの編集とビルド](04-application.md)
