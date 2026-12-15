# 05　Microduck｜SIL で動きと記録を確かめる

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。

ここでは 04 の自作コードを PC 上で走らせます。01 のデモが終了していることを確認します。別の端末で作業するときは、先に実験名を設定し直します。

```bash
./dev-env/scripts/run-dev gui
./sdk/learn sil microduck "$run" --live
```

## Lichtblick で確認する順番

1. 着座と立ち上がりの間は、速度指令がゼロであることを確認します。
2. 7 秒後の位置から前方 20 cm に目標を設定します。`/microduck/sdk/policy` の vx と `/microduck/base_pose` の位置変化を見ます。
3. 残り 5 cm 以内で指令をゼロにします。端末の `reached=1` と `distance`、実際の姿勢を確認します。姿勢を崩した場合は配布を見送ります。

MCAP は `dev-env/artifacts/robotd-sil-日時/` にあります。実測値と照合するには `/microduck/sim/ground_truth` も使います。

## 実機用バイナリだけを作る

```bash
./sdk/learn cross microduck "$run"
```

実機への送信はまだ行いません。純正 OS 用の ARM64 版を作ります。Yocto 用は末尾に --target yocto を追加します。 ソースや重みを変えたら SIL からやり直します。実機がなければ 07 へ進みます。

---

実機があれば [06　実機へ配布して観測する](06-deploy.md)、PC だけなら [07　記録を比較する](07-review.md) に進みます。
