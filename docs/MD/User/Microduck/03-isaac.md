# 03　Isaac Sim での学習（Microduck、以前の形式）

> **以前の形式**　この章は、以前の SDK の形式の学習（前方 16～30 cm の目標に向かう速度を、交差エントロピー法で探す学習パッケージ）を Isaac Lab で行う手順です。io.yaml、model.py、train.py で自分のモデルを書く学習は [02](02-mujoco.md) で、MuJoCo か surrogate を使います。その形式で `--engine isaac` を指定すると、この章と [08](08-stock.md) を案内して終了します。
>
> この形式のパッケージは、まだない名前に `--legacy-package` を付けて `duck train 名前 --legacy-package` を実行すると作られます。`--legacy-package` を付けずに、ない名前で `duck train` を実行すると、「名前 というプロジェクトはありません」と表示されて止まります（`s1 train` と同じ）。`duck project new 名前 --training` は新しい形式のプロジェクトを作るので、この章では使いません。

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
ACCEPT_EULA=Y duck train "$run" --legacy-package --engine isaac --seed 43
dir=workspace/microduck/results/training/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

候補の比較では、最初の 7 秒間の姿勢保持と、その後の 5 秒間の目標追従を含む試験も行います。`Settled finalists` の左の数は、転倒せずに到達し、終了時にも誤差が 5 cm 以内だった候補数です。学習後に MuJoCo でも動作を確認します。学習時の評価と C++ の実行結果は異なる場合があります。学習結果の出力後も [C++ での SIM 試験](05-sil.md) を実施してください。Isaac で確認するときは、利用条件に同意したうえで `ACCEPT_EULA=Y duck sim "$run" --engine isaac` を実行します。終了時に誤差が 5 cm を超えた場合は、到達後の姿勢と位置を記録から確認し、実機への配布を見送ります。

学習が終わったら、表示された evaluation の reached と fallen を見て、転倒せずに目標へ到達した条件を確かめます。結果のフォルダに `weights.hpp`、`workspace/microduck/training/$run/` に `control.hpp` ができていれば、[04 の「以前の形式のアプリ」](04-application.md#以前の形式のアプリ) に進みます。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。GPU のメモリが足りなくなった場合は、ほかの SIM を終了してから空きを調べます。

---

[次へ　04　学習結果から C++ アプリを作り、SIM で動かす](04-application.md)
