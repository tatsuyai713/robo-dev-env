# 05　SIL での動作確認（Microduck）

コマンドはホスト PC の端末で、リポジトリ直下から実行します。

ここでは、04 で作ったコードを PC 上で走らせます。始める前に、01 のデモが終了していることを確かめてください。別の端末で作業する場合は、先に実験名を設定し直します。

```bash
./dev-env/scripts/run-dev gui
./sdk/learn sil microduck "$run" --live
```

## Lichtblick で確認する順番

1. 着座から立ち上がるまでの間は、速度指令がゼロのままになっているかを見ます。
2. 7 秒たつと、その時点の位置から前方 20 cm に目標が設定されます。ここでは `/microduck/sdk/policy` の vx と、`/microduck/base_pose` の位置の変化を見ます。
3. 目標まで残り 5 cm 以内になると、指令はゼロになります。端末に出る `reached=1` と `distance`、それに実際の姿勢を見てください。姿勢を崩していた場合は、配布を見送ります。

MCAP は `dev-env/artifacts/robotd-sil-日時/` に保存されます。実測値と照合したいときは、`/microduck/sim/ground_truth` も使います。

## 実機用バイナリだけを作る

```bash
./sdk/learn cross microduck "$run"
```

このコマンドは純正 OS 用の ARM64 版を作るだけで、実機への送信はまだ行いません。Yocto 用を作る場合は、末尾に --target yocto を追加します。ソースや重みを変えたときは、SIL からやり直してください。実機がなければ 07 へ進みます。

---

実機があれば [06　実機への配布と観測](06-deploy.md)、PC だけなら [07　MCAP の再生と比較](07-review.md) に進みます。
