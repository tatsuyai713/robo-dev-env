# 05　SIL での動作確認（Microduck）

ブラウザで開いた開発デスクトップの端末を使います。実機への接続は不要です。

## 自作 C++ アプリを実機へ送る前に試す

学習を使わない場合もここから始められます。初回だけ次のコマンドでテンプレートをコピーします。作成済みの方は省略してください。

```bash
duck project new myduck
duck project info myduck
```

ホストの VS Code で Dev Container を開き、`/workspace/artifacts/microduck-projects/myduck/src/behavior.cpp` に処理を書きます。まずは初期状態で試します。`CMakeLists.txt` がビルド対象を決めます。

```bash
duck project build myduck --sim
duck project deploy myduck --sim
duck project check myduck --sim
duck project run myduck --sim --engine mujoco --live
```

1. **build** は同じ C++ を PC 用にコンパイルし、`/workspace/artifacts/bin/yocto/x86_64/simapp_myduck` を作ります。
2. **deploy** は実行用コピー `deployed_myduck` と SHA-256 を同じ場所に保存します。以後、ビルドだけでは実行用コピーは更新されません。
3. **check** は実行権限とハッシュを確認します。失敗したらビルド結果を確認し、もう一度 deploy します。
4. **run** はコピーを再検証し、SIM の robotd とアプリを起動します。端末の `joints=15` と `gyro_z`、終了時の MCAP 保存先を確認します。画面が不要なら `--no-live` を指定します。初期設定では移動指令を送らないため、速度ゼロで正常です。

編集を繰り返す間は `duck sim myduck --live` で毎回ビルドして直接起動できます。上の実行用コピーは更新しません。06 では同じソースを ARM64 用に再ビルドします。実機固有のドライバーやセンサー精度は別途確認してください。

## 学習済みの目標追従を試す

ここでは、04 で作ったコードを PC 上で走らせます。始める前に、01 のデモが終了していることを確かめてください。別の端末で作業する場合は、先に実験名を設定し直します。

```bash
run=microduck-mujoco-01  # 03 で学習した場合は microduck-isaac-01 に変更
duck sim "$run" --engine mujoco --live
```

## Lichtblick で確認する順番

1. 着座から立ち上がるまでの間は、速度指令がゼロのままになっているかを見ます。
2. 7 秒たつと、その時点の位置から前方 20 cm に目標が設定されます。ここでは `/sim/microduck/sdk/policy` の vx と、`/sim/microduck/base_pose` の位置の変化を見ます。
3. 目標まで残り 5 cm 以内になると、指令はゼロになります。端末で `reached=1` と終了時の `distance` が 0.05 以下であることを確かめ、実際の姿勢も見てください。時間は [SIM 時刻](../config.md) で計測します。姿勢を崩していた場合は、配布を見送ります。

標準の robotd 接続では MCAP は `dev-env/artifacts/robotd-sil-日時/` に保存されます。実測値と照合したいときは、`/sim/microduck/ground_truth` も使います。

## 実機用バイナリだけを作る

```bash
duck learn cross "$run"
```

このコマンドは純正 OS 用の ARM64 版を作るだけで、実機への送信はまだ行いません。Yocto 用を作る場合は、末尾に --target yocto を追加します。ソースや重みを変えたときは、SIL からやり直してください。実機がなければ 07 へ進みます。

---

実機があれば [06　実機への配布と観測](06-deploy.md)、PC だけなら [07　MCAP の再生と比較](07-review.md) に進みます。
