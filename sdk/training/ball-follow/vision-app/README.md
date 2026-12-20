# VISION だけでボールを認識する SIM 専用 APP

認識モデルが出した中心、直径、色を、車体を動かさずに確認します。入力はカメラの YUY2 画像だけです。出力は検出結果の `/local/ball` だけで、車輪、ジンバル、LED の指令はありません。

## 1. 学習結果から APP を作る

開発環境のターミナルで `/robo-dev-env` に移動して実行します。以下では学習名を `clear20`、新しい APP 名を `viewonly20` としています。自分の学習名に置き換えてください。

```bash
cd /robo-dev-env
sdk/training/ball-follow/vision-sim clear20 viewonly20
```

必要な学習結果は `workspace/s1/results/ball-follow/clear20/vision.json` だけです。まだない場合は、未使用の学習名で次のどちらかを先に実行します。Isaac のコマンドは NVIDIA の利用条件に同意済みの場合に使います。

```bash
bash sdk/training/ball-follow/sim.sh train-vision clear20 --engine mujoco
# または
ACCEPT_EULA=Y bash sdk/training/ball-follow/sim.sh train-vision clear20 --engine isaac
```

`vision-sim` は光学設定と重みを読み、認識モデルを TorchScript に変換します。変換前後の出力を照合し、`workspace/s1/app/viewonly20/` に `vision.pt` と C++ ソースを置いて SIM 用にビルドします。初回は CPU 版 LibTorch を `dev-env/artifacts/` に準備します。計画モデルや ONNX の書き出しは不要です。追従 APP 向けの標準検査は変更しません。この APP は実機に配布できません。

## 2. 同じ位置に置いたボールを認識する

2 つの SIM は別々に実行します。各コマンドは前方 0.8 m、左 0.15 m の床に赤いボールを置きます。

```bash
s1 sim viewonly20 --engine mujoco --world ball --ball-at 0.8,0.15 --ball-color red --seconds 5 --no-live
ACCEPT_EULA=Y s1 sim viewonly20 --engine isaac --world ball --ball-at 0.8,0.15 --ball-color red --seconds 5 --no-live
```

動くボールをライブ表示で確認するときは `--ball line` を追加して `--no-live` を `--live` に変更し、`--seconds 30` などに延ばします。

## 3. 結果を読む

```bash
grep 'vision seen=' workspace/s1/results/sessions/viewonly20/sim-*/app.log
```

ログには処理した 30 枚ごとに検出結果が出ます。上の配置なら画像の中央より左下に赤いボールが見えます。

```text
vision seen=1 x=251 y=277 size=43 rgb=209,34,34
```

- `seen=1` は認識モデルがボールを検出した状態です。`seen=0` のときは位置と色を使いません。
- `x` と `y` は 640×360 画像の左上を原点にした中心位置、`size` は見かけの直径で、単位は画素です。`rgb` は各色 0〜255 です。
- `report.json` で記録件数、同じディレクトリの `recording/` の MCAP で各検出結果を確認できます。`/sim/local/ball` の型は `visualization_msgs/msg/ImageMarker` です。`action` は 0 が検出、1 が未検出です。`header.stamp` は撮影時刻です。`fill_color` は各色 0〜1 です。
