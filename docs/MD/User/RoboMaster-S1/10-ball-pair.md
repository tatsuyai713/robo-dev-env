# 10　認識と行動計画を 2 つのノードで動かす

[赤球 1 個で VISION と PLAN を空のプロジェクトから別々に学習し、結合する手順](11-ball-training.md) もあります。

S1 のカメラで床のボールを見つけ、ジンバルを向け、見かけの大きさに応じて前後に動き、ボールの色に合わせて LED を光らせる課題です。認識と行動計画は、どちらも学習したニューラルネット（モデル）が決めます。

- 認識のモデル：カメラ画像 → ボールが見えているか、中心、大きさ、色
- 計画のモデル：認識の結果とジンバルの角度 → 前後の速さ、旋回、ジンバルの向き、LED の色

2 つのモデルを学習し、書き出し前の確認に通してから、認識ノード（vision）と計画ノード（plan）の 2 本のプログラムを持つプロジェクトを作ります。PC の SIM で確かめてから、S1 に配布して実行します。ノードは ROS 2 のノードと同じ意味で、ここでは 1 本のプログラムを指します。

作るプロジェクトは 1 つです。同じプロジェクトを、通信方式 Native と Zenoh のどちらでも配布できます。方式は配布のときに選びます。車輪を動かす駆動試験は任意で、最後に独立した手順として行います。

できあがるプロジェクトの形は [sdk/examples/s1-ball-follow](../../../../sdk/examples/s1-ball-follow/) と同じです。各ファイルの役割は、そのフォルダの README.md を見てください。

認識と行動計画を 1 つのモデルで試す方法は、末尾の手順 7 を参照してください。PC の SIM で両方式を比較できます。

## 1　準備

TR はこの教材の学習用スクリプトのディレクトリです。端末を開き直したら最初のコード欄を再実行します。開発環境で `s1` が使え、カラー画像対応の S1 がセットアップ済みであることを前提にします。PC と S1 を同じ Wi-Fi に接続します。以降の操作に USB は使いません。

```bash
cd /robo-dev-env
TR=sdk/training/ball-follow
s1 id
s1 project installed
```

目的の機体 ID かを確認します。別の制御アプリが動作中なら試験を始めず、管理者に確認します。以下では新しい学習名 `duo01` を使います。使ったことがある場合は、全コマンドで別の名前に揃えます。

## 2　どちらか一方の環境で学習する

この章の学習は `s1 train` では行いません。`sdk/training/ball-follow` にあるスクリプト `sim.sh` を使います。`sim.sh train` は、次の 2 つを同じシードで続けて行います。

| 段階 | 学習するもの | 方法 |
|---|---|---|
| 認識（`train-vision`） | 画像 → 見えているか、中心、大きさ、色 | 背景、床の模様、ボールの位置や色を変えて描いたカラー画像で、教師あり学習 |
| 計画（`train-plan`） | 認識の結果とジンバル角 → 動きと LED の色 | 認識のモデルを固定し、選んだ物理 SIM で PPO（強化学習）。LED は「ボールの色と同じ、ボールがなければ消える」ことを報酬と補助の損失で学習。前後の速さは、止まる大きさで 0 になるように補助の損失も加える |

2 つの段階を別々に実行するときは、`train-vision`、`train-plan` の順に実行します（オプションは `train` と同じ）。

### MuJoCo

```bash
bash "$TR/sim.sh" train duo01 --engine mujoco
```

### Isaac Lab

GPU 環境で NVIDIA の利用条件に同意している場合に実行します。

```bash
ACCEPT_EULA=Y bash "$TR/sim.sh" train duo01 --engine isaac
```

### GPU を使っているか確かめる

Isaac Lab を選んだ場合、学習は GPU（`cuda:0`）で計算します。MuJoCo を選んだ場合は CPU だけで計算するので、GPU は使いません。

Isaac Lab で学習している間に、ホストの端末で次を実行します。5 秒ごとに表示が更新されます。Ctrl+C で終了します。

```bash
nvidia-smi -l 5
```

GPU の使用率（`GPU-Util`）とメモリ使用量（`Memory-Usage`）が、学習を始める前より増えていれば GPU を使っています。

### 学習にかかる時間の例

次は、1 台の PC（CPU は Core i7-14700K、GPU は RTX A2000 8 GB Laptop）で 2026-12-19 に測った値で、目安です。ほかの作業と同時に測ったので、PC によって、また混み具合によって変わります。

| エンジン | 学習名 | シード | 学習の時間 | 確認（`run`） |
|---|---|---|---|---|
| Isaac Lab | `ballv2` | 43 | 3 分 27 秒 | 通過 |
| Isaac Lab | 同じコマンドの 2 回目 | 43 | 2 分 43 秒 | 通過（重みは 1 回目とバイト単位で同じ） |
| Isaac Lab | 同じコマンドの 3 回目 | 43 | 2 分 38 秒 | 通過（同上） |
| MuJoCo | `ballv2m` | 43 | 4 分 34 秒 | 通過（止まる大きさで +0.03 m/s） |
| MuJoCo | 同じコマンドの 2 回目 | 43 | 12 分 49 秒 | 通過（重みは 1 回目とバイト単位で同じ） |
| MuJoCo | 同じコマンドの 3 回目 | 43 | 13 分 01 秒 | 通過（同上） |

2026-12-19 に 1 台の PC（CPU は Core i7-14700K、GPU は RTX A2000 8 GB Laptop）で測った値で、時間は目安です。ほかの学習と同時に測った回があります。Isaac Lab の時間は Isaac Lab の起動（約 30 秒）を含みます。Isaac の学習中、GPU の使用率は平均約 55 %、GPU のメモリは学習前より最大約 1.8 GB 増えました。MuJoCo は GPU を使いません。

MuJoCo の 2 回目と 3 回目は 2 つ同時に実行したので、時間が長くなっています。以前の SDK の MuJoCo の学習は、止まる大きさのボールに後ろ向きの指令（約 −0.2 m/s）を出して確認に通りませんでした。今の SDK では、シード 43（既定）の学習は通ります。ただしシード 44 の学習は、止まる大きさで前へ 0.19 m/s の指令を出して通りませんでした。MuJoCo の学習がいつも通るわけではありません。通らないときは、「確認に通らないとき」のとおりシードを変えて学習し直してください。以前の SDK で学習した結果は、新しい学習名で学習し直してください。

### 学習のカメラの模型

学習は、S1 のカメラを模型（計算式）で表して画像を作ります。値はすべて [optics.py](../../../../sdk/training/ball-follow/optics.py) にあり、PC の SIM のカメラも同じ値です。

- 焦点距離は 640×360 の画像で 320 px です（水平画角は約 90°）。レンズを校正した値ではありません。実機の記録の 1 コマに写った砲身の先端の位置と大きさから決めました（根拠は `optics.py` のコメントと [ROS 2 と SIM の README](../../../../sdk/robot/s1/ros2/README.md)）
- カメラの位置と向きはロボットモデル（URDF）と同じです。ジンバルの上下の回転軸より前と上にあり、光軸は 2.38° 上を向いています
- ボールは半径 0.05 m で、床に置きます。学習するボールの距離の範囲と、止まる距離（ボールの中心が車体の中心から 0.75 m）も `optics.py` の定数です

学習結果の `vision.json` には、学習に使ったこれらの値が `optics` として入ります。`optics` がない結果や、値が今の `optics.py` と違う結果、以前の SDK の形式の結果は、`run` も手順 3 の `s1 project new` も受け付けません。新しい学習名で学習し直します。

### 任意の追加学習で背景の誤認識を減らす

色付きの図形が多い背景で見失うときは、学習済みの認識モデルから追加学習できます。1 段目は球から離れた場所の誤反応を抑え、2 段目は球がない画像や中心を外した画像で検出判定を調整します。計画は新しい認識結果に合わせて学習し直します。下の例では元の `duo01` を残します。出力先の名前には未使用のものを指定してください。

```bash
TR=sdk/training/ball-follow
R=workspace/s1/results/ball-follow
python3 "$TR/refine.py" "$R/duo01" "$R/focus01"
python3 "$TR/refine.py" "$R/focus01" "$R/clear01" --calibrate
bash "$TR/sim.sh" train-plan clear01 --engine mujoco
"$TR/run" clear01
bash "$TR/sim.sh" play clear01 --engine mujoco
```

認識の追加学習は PyTorch で合成画像を作り、CUDA が利用できれば GPU を使います。Isaac を選ぶ場合は、上の `train-plan` と `play` の両方で `--engine isaac` に変更し、利用条件に同意済みなら各行の先頭に `ACCEPT_EULA=Y` を付けます。単純な背景の精度も確認してから、以降の作成手順で `--from clear01` を指定してください。

### 書き出し前の確認をする

```bash
"$TR/run" duo01
```

この確認は省略できません。`run` は 2 つのモデルを ONNX（`vision.onnx`、`plan.onnx`）に書き出し、プロジェクトを作るときと同じ方法（onnx2c）で C のコードに変換して、その C のコードで次を確かめます。

| 確認 | 内容 |
|---|---|
| 計算の一致 | PyTorch、ONNX、C のコードの出力が一致する |
| 中央のボール | 止まる距離（0.75 m）の 6 色のボールで、中心が 12 画素以内、大きさが 25 % 以内、色が 45 以内（0〜255） |
| 見つけないもの | ボールのない画像、2 個のボール、画面の端で切れたボール、灰色のボールは「見えていない」 |
| 床の確認 | 床のボールは見つけて床の確認を通る。0.45 m 浮かせたボール、画面の下端にかかった横長の物体は通らない。ボールのない背景 288 枚で、通るのは 14 枚まで |
| 計画 | 小さく見えるボールに近づき、止まる大きさで止まり、大きく見えるボールから下がる。画面の右（左）のボールにジンバルと車体を右（左）へ向ける。ジンバルを上下に向ける |
| LED | ボールの色に合う（差が 45 まで）。ボールが見えていなければ消える。見えていなければ車体もジンバルも動かさない |

通ると、学習結果のフォルダー `workspace/s1/results/ball-follow/duo01/` に `vision.onnx`、`plan.onnx`、確認に通った記録 `gate.json` ができます。通らなかった項目は `NG:` で始まる行に出て、最後に次に試すこと（別のシードでの学習）が出ます。`gate.json` のない学習結果（確認に通っていない結果や、確認のあとで書き換えた結果）からは、手順 3 のプロジェクトを作れません。

計画の学習では、色付きの図形に認識が反応して床の確認を通らず、走行を学べる機会が少なくなることがあります。そのため、アプリの `--world ball` に近い床と無地の壁の場面と、色付きの図形がある場面を交互に使います。`metrics.jsonl` の `detections` は、各反復で認識と床の確認を通った延べ回数です。

次のコマンドで、同じ初期位置と色のボールを両方の背景で試します。床と無地の壁は `play-mujoco-ball.mp4`、従来の複雑な背景は `play-mujoco.mp4` に保存します。各動画と同名の JSON で `left` と `right` の `passed` を比べてください。最後の `run --check` に通っても、背景によっては追跡できないことがあります。

```bash
bash "$TR/sim.sh" play duo01 --engine mujoco
```

## 3　プロジェクトを作る

1 つのプロジェクトの中に、ノードを 2 つ作ります。

| ノード | 役割 | 機体の登録名 |
|---|---|---|
| `vision` | カメラ画像を認識のモデルに通し、検出結果を送る | `プロジェクト名-vision` |
| `plan` | 検出結果とジンバル角を計画のモデルに通し、動きと LED の色を決める | `プロジェクト名-plan` |

各ノードは自分の `main.cpp` を持つ別々のプログラムです。機体には、ノードごとに 1 本のアプリとして登録されます。

PC で次を実行します。

```bash
s1 project new duo01 --example ball-follow --from duo01
s1 project node list duo01
```

最初の `duo01` は新しく作るプロジェクトの名前です。`--from` の後ろの `duo01` は、手順 2 の学習名です。ノードを持つプロジェクトの名前は 32 文字までです。

このコマンドは、プロジェクトの作成、2 つのノードの追加、例題のソースの写し、モデルの書き出し、コードの生成をまとめて行います。`workspace/s1/app/duo01/vision/` と `workspace/s1/app/duo01/plan/` ができます。モデルは、ほかの推論アプリ（[README-inference.md](../../../../sdk/policy/s1_app/README-inference.md)）と同じ形で入ります。

| ファイル | 内容 |
|---|---|
| `model.c` | 学習したモデル（`vision.onnx` か `plan.onnx`）を onnx2c が C にしたもの |
| `model.hpp` | C++ からの呼び出し口 `model::forward(x, y)` |
| `model.json` | どの学習結果から作ったかの記録。ビルドのたびに `model.c` と `model.hpp` が書き換えられていないかを確かめる |
| `policy.hpp` | `io.yaml` の `model:` から生成。受信したメッセージをモデルの入力に入れる `policy::observe`、出力をメッセージに入れる `policy::command` |

`--example ball-follow` で作るのは予測版です。予測版の plan は、決めた動きをログに出すだけで、車輪、ジンバル、LED に指令を送りません。

ソースと `io.yaml` は、Native でも Zenoh でも同じです。`s1 project new` には通信方式を選ぶオプションはありません。方式は、手順 4 の `s1 project deploy` で `--backend` を付けて選びます。

### ノードの間の信号

vision から plan へは、信号 `ball`（トピック `local/ball`）で検出結果を送ります。型は ROS 2 の標準のメッセージ `visualization_msgs/msg/ImageMarker`（画像の上に円を描くためのもの）です。

| フィールド | 意味 |
|---|---|
| `header.stamp` | 撮影時刻（カメラ画像の時刻） |
| `ns` | `ball` |
| `action` | 0 = ボールが 1 個見えている、1 = 見えていない |
| `position.x`、`position.y` | ボールの中心（画素。640×360 の画像で、左上が 0, 0） |
| `scale` | 見かけの直径（画素） |
| `fill_color` | ボールの色（r、g、b は 0〜1、a は 1） |

### PC の SIM で確認する

実機に入れる前に、PC の SIM（仮想の S1）で 2 つのノードを動かします。機体は使いません。SIM のカメラは、実機と同じ `camera/image_yuy2` を配信します。ソースも `io.yaml` も、実機に入れるものと同じです。

```bash
s1 sim duo01 --world ball --ball-at 0.8,0.25 --seconds 15 --live
```

| オプション | 意味 |
|---|---|
| `--world ball` | 床にボール（半径 5 cm）を 1 個置いた世界で動かします。付けないと、ボールのない世界（壁と色パネル）です |
| `--ball-at X,Y` | ボールの位置 m です。出発時の車体から見て X が前、Y が左です。省略すると `0.8,0` です |
| `--ball static\|circle\|line` | ボールの動きです。`static`（止まったまま。省略時）、`circle`（`--ball-at` を中心に円を描く）、`line`（`--ball-at` から左右に往復）から選びます。円の半径と往復の片側の長さは 0.3 m、速さは 0.15 m/s です（環境変数 `S1_SIM_BALL_SPAN`、`S1_SIM_BALL_SPEED` で変えられます） |
| `--ball-color 色` | `red`（省略時）、`green`、`blue`、`yellow`、`magenta`、`cyan` から選ぶか、`R,G,B`（0〜255）で指定します |
| `--seconds 秒数` | 動かす時間です。省略すると 10 秒です |
| `--live` | Lichtblick を開き、カメラ画像とトピックを表示します |

このコマンドは、2 つのノードを PC 用にビルドし、SIM を起動してから vision、plan の順に起動します。時間が来ると逆の順に止め、ノードごとのログを表示します。最後に `SIM OK` と、結果のファイル `report.json` の場所が出ます。同じフォルダー（`workspace/s1/results/sessions/duo01/sim-日時/`）に、記録した MCAP（`recording/`）と、ノードごとのログ（`duo01-vision.log`、`duo01-plan.log`）、SIM の出力（`sim.log`）が残ります（[02 の「端末の表示とログファイル」](02-project.md#端末の表示とログファイル)）。

ボールが見えていれば、ログは次のようになります（Isaac Lab で学習した結果、赤いボールを `--ball-at 0.8,0.25` に置いた例。数値は学習結果と位置で変わります）。

```text
===== ノード vision（duo01-vision）のログ =====
vision seen=1 x=207 y=276 size=49 rgb=201,37,38
===== ノード plan（duo01-plan）のログ =====
plan seen=1 size=49 forward=-0.22 turn=0.93 yaw=0.38 pitch=1.23 led=212,31,35
```

ボールは左（x が 320 より小さい）の下（y が 180 より大きい）に写っているので、plan は左旋回（turn が正）、ジンバルを左（yaw が正）と下（pitch が正）に向けます。予測版はジンバルを動かさないので、同じ値が続きます。

`--world ball` を付けずに実行すると、ボールがないので `seen=0` になり、動きはすべて 0、LED は消えます。この世界には色の壁とパネルがあり、認識のモデルがそれをボールと見間違えることがあります（`vision seen=1`）。その場合も、計画ノードの床の確認が「見えていない」に置き換えるので、plan のログは `seen=0` です（下の「床のボールかの確認」）。

検出結果は、SIM に常駐させたノード（下の「SIM に常駐させて」の手順）が動いている間に、別の端末で読めます。

```bash
s1 topic echo /sim/local/ball --sim --once
```

```text
header:
  stamp:
    sec: 1797671202
    nanosec: 176876795
  frame_id: ''
ns: ball
id: 0
type: 0
action: 0
position:
  x: 207.28314208984375
  y: 276.0761413574219
  z: 0.0
scale: 49.45436477661133
outline_color:
  r: 0.0
  g: 0.0
  b: 0.0
  a: 0.0
filled: 0
fill_color:
  r: 0.7871821522712708
  g: 0.1441332995891571
  b: 0.14783379435539246
  a: 1.0
lifetime:
  sec: 0
  nanosec: 0
points: []
outline_colors: []
---
```

これは、予測版を `S1_SIM_BALL_AT=0.8,0.25` の赤いボールで常駐させたときの 1 件です。ボールは左下（x が 320 より小さく、y が 180 より大きい）に、直径約 49 画素、赤く写っています。

駆動版も、同じコマンドで SIM の中を走らせられます。SIM では車輪を浮かせる必要はありません。駆動版は別のプロジェクト `duo01d` で、[手順 5](#5任意の駆動試験) でも使います。まだ作っていなければ、1 行目で作ります（機体は使いません）。

```bash
s1 project new duo01d --example ball-drive --from duo01
s1 sim duo01d --engine mujoco --world ball --ball-at 0.9,0.35 --seconds 30 --live
```

Isaac Sim の利用条件に同意済みであれば、同じ駆動版を次のコマンドで動かせます。Isaac では PhysX と Warp、MuJoCo では MuJoCo の物理エンジンとレンダラーが動きます。映像と車輪のモデルには違いがあるので、エンジンごとに測定します。

```bash
ACCEPT_EULA=Y s1 sim duo01d --engine isaac --world ball --ball-at 0.9,0.35 --seconds 30 --live
```

車体がボールの方向へ向きを変え、近づいて止まります。LED はボールの色で光ります（`--ball-color` で色を変えて確かめられます）。記録した MCAP は、ブラウザの MCAP Navigator か Lichtblick で開いて見直せます（[08　MCAP の再生と比較](08-review.md)）。SIM のボールの正しい位置は、トピック `/sim/sim/ball` に記録されます。

次は、Isaac Lab で学習した結果（シード 43）の駆動版を、`--world ball` で 20 秒（動くボールは 30 秒）動かして、記録した MCAP から測った値です（2026-12-19、1 回ずつ）。距離は車体の中心からボールの中心まで、向きのずれは最後の 3 秒の平均です。実機では測っていません。

| ボール | 止まった距離 | 車体の向きのずれ | LED（R, G, B） |
|---|---|---|---|
| 赤、0.9 m 前・0.35 m 左 | 0.79 m | 0.06° | 208, 30, 31 |
| 緑、1.4 m 前 | 0.81 m | 0.02° | 24, 198, 39 |
| 青、0.5 m 前（近すぎる位置から） | 0.78 m | 0.14° | 28, 51, 212 |
| 黄、1.2 m 前・0.5 m 右 | 0.79 m | 0.06° | 208, 189, 21 |
| 赤紫、0.8 m 前・0.25 m 左 | 0.78 m | 0.03° | 207, 32, 167 |
| 青緑、1.0 m 前・0.6 m 左 | 0.81 m | 0.01° | 20, 174, 193 |
| 赤、`--ball circle`（1.0 m 前を中心に半径 0.3 m） | 追い続けた（最後 0.84 m） | 平均 2.0°（ジンバル 1.3°） | 210, 29, 30 |
| 赤、`--ball line`（1.0 m 前で左右に 0.3 m 往復） | 追い続けた（最後 0.77 m） | 平均 2.9°（ジンバル 2.2°） | 211, 30, 30 |
| なし（`--world ball` なし。色の壁とパネル） | 動かない（0 m） | － | 0, 0, 0（消灯） |

止まる距離の目標は 0.75 m です。ボールのない世界では、認識のモデルは色の壁やパネルをずっと「見えている」と答えましたが、床の確認がすべて「見えていない」に置き換えたので、車体もジンバルも動かず、LED も消えたままでした。

PC（Core i7-14700K）では、認識のモデル（`model.c`）は画像 1 枚あたり約 5 ms、計画のモデルは約 0.003 ms でした（1 コア）。S1（ARMv7）での時間は測っていません。

SIM に常駐させて、実機と同じ `deploy`、`start`、`logs`、`stop` で操作することもできます。コマンドに `--sim` を付けます。ボールの世界は、SIM を起動するコマンド（最初の `start`）の前に環境変数で選びます。

```bash
s1 project deploy duo01 --sim
S1_SIM_WORLD=ball S1_SIM_BALL_AT=0.8,0.25 s1 project start duo01 --sim
s1 project logs duo01-plan --sim
s1 project stop duo01 --sim
s1 project remove duo01 --sim
```

常駐の SIM では、実機と同じ決まりで、車輪とジンバルは監視付きの起動（`s1 project start 名前 --supervised --sim`。Ctrl+C か `--seconds N` で止める）の間だけ動きます。普通の `start --sim` で起動したアプリが速度指令を送ると、実機と同じく `resident app: motion needs s1 project start NAME --supervised` という応答が返り、ほかのアプリの監視付きの起動中でも車体は動きません。

### 床のボールかの確認

認識のモデルは、ボールと同じ色の壁や板も「ボールが見えている」と答えることがあります。そこで plan は、見えていると答えたものを、ジンバルの上下の角度とカメラの寸法を使って確かめます（`plan/floor.hpp` の `on_floor()`）。次の 2 つを満たさないものは「見えていない」に置き換えてから、計画のモデルに渡します。

- 地平線より下に写っている
- 見かけの大きさが、その位置に写る半径 5 cm の床のボールの大きさの 2 倍（と少しの余裕）以下である

カメラの寸法は、`s1 project new` が学習結果から `pair_model.hpp` に書き出します。学習でも同じ確認を使います。

この確認には次の限界があります。

- 半径 5 cm のボールが床にある前提です。大きさの違うボールや、台の上のボールは見えていない扱いになります
- 画面の下端にかかって写るボール（近くのボール）は、中心が画面の下端のすぐ下にある床のボールの 1.25 倍の大きさまで認めます。それより大きく写るものは見えていない扱いになります

## 4　実機で実行する

### 通信方式を選ぶ

| 方式 | 内容 | 配布のコマンド |
|---|---|---|
| Native | 機体の中の共有メモリで通信します。2 つのノードの `io.yaml` に同じ `runtime: ipc_group:` が入っているので、検出結果とカメラ画像は中継を通らずに直接届きます。ジンバル角（`joints`）は、plan の `io.yaml` の `relay` に書いたとおり、機体内の中継（relay）を通って届きます | `s1 project deploy duo01 --backend native` |
| Zenoh | 各ノードが機体の Zenoh で直接通信します。`io.yaml` の `relay` と `runtime` は使いません | `s1 project deploy duo01 --backend zenoh` |

今の版のプロジェクトは、まだ実機で動かしていません。Native の `ipc_group` と中継（relay）、カメラ画像を直接受け取る処理、Zenoh でカメラ画像と駆動指令を扱う処理も、実機では確かめていません。

`--backend` を省略すると、`s1 config` に保存した `lwrcl.backend` の値（初期値は `zenoh`）が使われます。迷わないように、毎回 `--backend` を付けてください。

`s1 project deploy プロジェクト名` は、2 つのノードをそれぞれビルドし、機体に停止状態で登録します。`s1 project start プロジェクト名` は vision、plan の順に起動します。`stop` と `remove` は逆の順に行います。1 つのノードだけを操作するときは、登録名（例 `duo01-plan`）を指定します。

### 機体側の SDK を更新する

この章の駆動版が使う機体側の処理（ジンバルの動ける範囲の端で外へ向かう指令を 0 にする処理など）は、`s1 setup` で機体に入ります。まだ更新していなければ、[00 の 03](00-start.md#03s1-を-wi-fi-に接続しsdk-を導入する) の「初回導入または機体側 SDK の更新」の手順で `s1 setup` を実行し、機体を再起動してから進めます。

### Native で登録して起動する

```bash
s1 project deploy duo01 --backend native
s1 project installed
s1 project check duo01
```

`duo01-vision` と `duo01-plan` が停止中で、両方の SHA256 が OK なら起動します。

```bash
s1 project start duo01
s1 project status duo01
s1 project logs duo01 -n 10
```

両方が active で、PID が異なることを確認します。数秒後にもう一度 `s1 project logs duo01 -n 10` を実行し、次の行を探します。ボールを左右に動かして、`plan` 行の seen、速度、LED 色の値が変わるかを見ます。

| ログの行 | 出すノード | 読み方 |
|---|---|---|
| `vision seen=… x=… y=… size=… rgb=…` | vision | 30 枚に 1 回の検出結果です。増えていれば、カメラ画像を受け取ってモデルを動かしています |
| `plan seen=… size=… forward=… turn=… yaw=… pitch=… led=…` | plan | 30 回に 1 回の計画です。forward は前後 m/s、turn は旋回、yaw と pitch はジンバル（rad/s）、led は LED の赤・緑・青です。seen=0 は、見えていないか、床の確認で見えていない扱いにしたことを示します |

### PC から様子を見る

PC と S1 が同じ Wi-Fi にあれば、アプリを動かしたまま PC から観測できます。どのコマンドも機体のアプリを変更しません。

```bash
s1 live
```

`s1 live` は Lichtblick を開き、動作中の機体の配信を表示します。Ctrl+C で終了します。

```bash
s1 record --seconds 30
```

`s1 record` は機体の配信を 30 秒間 MCAP に保存します。保存先は `workspace/s1/results/recordings/` で、終了時に表示されます。保存するのは、機体の標準トピックの決まった一覧と、PC から見える `/s1_シリアル番号/local/…` のトピックです。Zenoh で動かしているときは `local/ball` も保存されます。Native では `local/ball` は機体の中だけで届くので、保存されません。そのときは、検出結果の流れを上のログで確かめます。カメラ画像 `camera/image_yuy2` は 1 秒に約 14 MB と大きく、Wi-Fi では送れないため、機体からは保存しません。SIM の `s1 record --sim` では保存されます。

```bash
s1 topic list
s1 topic echo /s1_シリアル番号/local/ball --once
```

Native では、`local/ball` は機体の中の IPC グループの中だけで届くので、PC からは見えません。Zenoh では、一覧に `/s1_シリアル番号/local/ball` が出ます。`シリアル番号` は `s1 id` に表示される値に置き換えます。

### 停止して登録を削除する

```bash
s1 project stop duo01
s1 project remove duo01
s1 project installed
```

`duo01-vision` と `duo01-plan` が一覧から消えたことを確認します。PC のソースは残ります。

### Zenoh で同じプロジェクトを実行する

```bash
s1 project deploy duo01 --backend zenoh
s1 project check duo01
s1 project start duo01
s1 project logs duo01 -n 10
```

確認する内容は Native と同じです。終わったら停止して削除します。

```bash
s1 project stop duo01
s1 project remove duo01
s1 project installed
```

## 5　任意の駆動試験

この手順だけで完結します。手順 4 のプロジェクトは停止して削除しておきます。`s1 project installed` に `duo01-vision` と `duo01-plan` がないことを確認してから始めます。手順 4 の「機体側の SDK を更新する」も済ませておきます。

実物のボールに反応し、隠すと見えていない扱いになることを、手順 4 で先に確認します。四輪を浮かせて固定し、車輪とジンバルから手や物を離し、他の操縦アプリを終了して、すぐに電源を切れるようにします。

駆動版のプロジェクトを、新しい名前 `duo01d` で作ります。手順 3 の SIM で `duo01d` を作ってあれば、1 行目は省きます。

```bash
s1 project new duo01d --example ball-drive --from duo01
s1 project deploy duo01d --backend native
s1 project check duo01d
```

駆動版の plan は、出力 `led_color`（LED の色）と `follow_rates`（時刻付きの車体速度とジンバル角速度）を送ります。アプリには安全のためのコードはなく、機体側（`s1 setup` で入る SDK）がどのアプリの指令にも同じ確認をします。

| 機体側の確認 | 内容 |
|---|---|
| 古い指令や正しくない指令を捨てる | 80 ms より古い `follow_rates`、時刻が前回より新しくないもの、有限でない値（NaN など）を含むもの、`linear.z` が 0 でないものを捨てて停止する |
| 大きすぎる値を抑える | 車体の速さ 1.5 m/s、角速度 90°/s まで |
| ジンバルの動ける範囲 | 左右 ±250°、下 20°、上 35° の端（1° 手前から）では、外へ向かう指令を 0 にする |
| 指令が途切れたら止める | 車輪は 200 ms、ジンバルは 300 ms で止まる。計画ノードは、検出結果が 200 ms より古いと何も送らないので、カメラや認識が止まると機体も止まる |
| 監視付きの起動の間だけ動く | `--supervised` を付けないと動かない |

次の行で、vision を起動したうえで plan を監視付きで実行し、四輪・ジンバル・LED の追従を 30 秒間行います。30 秒たつと停止し、vision も停止します。

```bash
s1 project start duo01d --supervised --seconds 30
```

終わったら駆動版の登録を削除します。

```bash
s1 project remove duo01d
s1 project installed
```

Zenoh で試す場合は、`--backend native` を `--backend zenoh` に替えます。

異常時は別の端末で `s1 estop stop` を実行し、止まらなければ電源を切ります。もう一度試すときは、作成の行（`s1 project new duo01d …`）を省きます。登録が残っていれば `s1 project start duo01d --supervised --seconds 30` から、削除済みなら `s1 project deploy duo01d --backend native` から始めます。

## 6　自分で一から作る場合

手順 3 の `s1 project new … --example ball-follow` と同じ形のプロジェクトを、自分の手で作る手順です。ここではプロジェクト名を `ball` とします。学習済みのモデルは、手順 3 で作った `duo01` から写します。

### プロジェクトとノードを作る

```bash
s1 project new ball
s1 project node add ball vision
s1 project node add ball plan
```

最初のノードは、`s1 project new ball` で作った直後、`io.yaml` を編集する前に追加します。`io.yaml` を編集したり生成したりした後のプロジェクトは 1 本のアプリとして扱われ、ノードを追加できません。ノード名は英小文字で始まる 1〜16 文字で、英小文字、数字、`_` だけを使えます。`-` は使えません。

`s1 project node add` は、各ノードの `io.yaml` の最後に `runtime: ipc_group: ball` を書きます。この行は残します。

### モデルを写す

モデルは、手順 3 で作った `duo01` から写します。`model.c`、`model.hpp`、`model.json` の 3 つは組で、書き換えるとビルドが止まります（`model.json` に記録した内容と違うため）。

```bash
cd /robo-dev-env
EXB=sdk/examples/s1-ball-follow
A=workspace/s1/app/ball
D=workspace/s1/app/duo01
cp "$D/vision/model.c" "$D/vision/model.hpp" "$D/vision/model.json" "$EXB/vision/vision.hpp" "$A/vision/"
cp "$D/plan/model.c" "$D/plan/model.hpp" "$D/plan/model.json" "$D/plan/pair_model.hpp" \
   "$EXB/plan/plan.hpp" "$EXB/plan/floor.hpp" "$A/plan/"
```

### io.yaml を書く

`workspace/s1/app/ball/vision/io.yaml` で、次の行を有効にします。コメントの行は残してかまいません。

```yaml
robot: s1

inputs:
  camera_yuy2: /camera/image_yuy2

outputs:
  ball: /local/ball

timers:
  detect: 33

model:
  inputs:
    - camera_yuy2.data.*
  outputs:
    - ball.action
    - ball.position.x
    - ball.position.y
    - ball.scale
    - ball.fill_color.r
    - ball.fill_color.g
    - ball.fill_color.b
  timeout_ms: {camera_yuy2: 200}
  trigger: camera_yuy2

runtime:
  ipc_group: ball
```

`model:` には、モデルの入力と出力がどの信号のどのフィールドかを、モデルの並びの順に書きます。`camera_yuy2.data.*` は配列全体（画像のバイト列そのまま）という意味です。`trigger: camera_yuy2` は、画像が届くたびに `detect()` を呼ぶという意味で、`timers` の 33 ms は画像が届かない間の見張りの周期です。`model:` は `model.json` に記録した学習時の形と同じにします（違うとビルドが止まります）。

`workspace/s1/app/ball/plan/io.yaml` は次のようにします。`relay` は Native で配布するときだけ使われる設定です。

```yaml
robot: s1

inputs:
  joints: /joint_states
  ball: /local/ball

outputs:
  led_color: /leds/color
  follow_rates: /local/follow_rates

timers:
  plan: 33

model:
  inputs:
    - ball.action
    - ball.position.x
    - ball.position.y
    - ball.scale
    - ball.fill_color.r
    - ball.fill_color.g
    - ball.fill_color.b
    - joints.position.4
    - joints.position.5
  outputs:
    - follow_rates.twist.linear.x
    - follow_rates.twist.angular.x
    - follow_rates.twist.angular.z
    - follow_rates.twist.angular.y
    - led_color.r
    - led_color.g
    - led_color.b
  timeout_ms: {ball: 200, joints: 200}
  trigger: ball

relay:
  zenoh_to_native: [joints]

runtime:
  ipc_group: ball
```

`ball` は、信号の一覧で inputs と outputs の両方にある信号です。送る vision は `outputs`、受け取る plan は `inputs` に、同じ名前で書きます。これでノードの間がつながります。予測版では plan は `follow_rates` と `led_color` を送りません（`pair_model.hpp` に `PAIR_DRIVE` がないため）。駆動版を Native で配布するときは、`relay` に `native_to_zenoh: [led_color, follow_rates]` も書きます。

### コードを生成する

```bash
s1 project generate ball
```

両方のノードに `main.cpp`、`node.hpp`、`app.hpp`、`policy.hpp`、`signals.cmake` ができます。

### USER CODE を書く

`USER CODE BEGIN 区画名` と `USER CODE END 区画名` の間に、次の行を書きます。どれも例題のファイルと同じです。

`vision/app.hpp` の区画 `includes` と `detect` に書きます。

```cpp
// USER CODE BEGIN includes
#include "vision.hpp"  // この例題の処理
// USER CODE END includes
```

```cpp
    // USER CODE BEGIN detect
    vision_step(*this);  // vision.hpp を参照
    // USER CODE END detect
```

`plan/app.hpp` の区画 `includes` と `plan` に書きます。

```cpp
// USER CODE BEGIN includes
#include "plan.hpp"  // この例題の処理
// USER CODE END includes
```

```cpp
    // USER CODE BEGIN plan
    plan_step(*this);  // plan.hpp を参照
    // USER CODE END plan
```

`vision_step()` と `plan_step()` の中身は、`policy::observe`（受信したメッセージをモデルの入力に入れる）、`model::forward`（モデル）、`policy::command`（出力をメッセージに入れる）、`policy::publish`（送る）を順に呼ぶだけです。plan はその間に、床の確認と、同じ検出結果で 2 回計画しない確認をします。

### 配布して起動する

```bash
s1 project deploy ball --backend native
s1 project start ball
s1 project logs ball -n 10
```

確かめる内容は手順 4 と同じです。終わったら `s1 project stop ball` と `s1 project remove ball` を実行します。

`ball` 以外のデータをノードの間で送るときは、`node.hpp` の区画 `init` に rclcpp の `create_publisher` と `create_subscription` を自分で書きます。書き方は [信号の選択](../signals.md#6ノードの間で信号をやり取りする) にあります。

## 受信できないとき

- `vision seen=` の行が出ない場合は、カラー画像の配信を確認します。画像が 200 ms より古いと、vision はモデルを動かしません（`io.yaml` の `model.timeout_ms`）。Zenoh では、手順 4 の機体側の更新が済んでいるかも確認します。
- vision の行は出るのに `plan seen=` の行が出ない場合は、ジンバル角（`joints`）が届いているか（Native では plan の `io.yaml` の `relay`）、2 つのノードが同じプロジェクトの同じ `ipc_group` か（Native）を確認します。
- 片方だけ登録された場合は `s1 project installed` を確認し、`s1 project deploy プロジェクト名 --backend native`（または `zenoh`）をやり直します。
- `s1 project build` や `deploy` が「model.c か model.hpp が学習結果と違います」で止まる場合は、モデルのファイルを書き換えたか、組でない `model.json` を写しています。`s1 project new … --example … --from 学習名` で作り直します。

## 7　任意の比較試験で認識と計画を一体化する

空の学習プロジェクトから、赤球 1 個を追う一体型の CNN を PPO だけで学習する手順は [第12章](12-vision-plan.md) にあります。

1 枚の YUY2 画像とジンバル角から、前進速度、旋回速度、ジンバルの左右と上下の速度、LED の RGB を 1 回で出力します。アプリは 1 ノードで、推論コード `infer.cpp` と重み `weights.hpp` を実行ファイルに組み込みます。SIM と実機は同じソースを使います。

上の追加学習で作った `clear01/vision.json` を使います。開発デスクトップのリポジトリ直下で、未使用のアプリ名を指定してください。以前の LibTorch 版 APP は新しい名前で作り直してください。

```bash
bash sdk/training/ball-follow/fused-sim clear01 fused01
s1 sim fused01 --engine mujoco --world ball --ball-at 0.9,0.35 --seconds 30 --live
```

Isaac Sim の利用条件に同意済みの場合は同じアプリで次も実行できます。

```bash
ACCEPT_EULA=Y s1 sim fused01 --engine isaac --world ball --ball-at 0.9,0.35 --seconds 30 --live
```

円運動の試験では `--ball-at 0.9,0.35` を `--ball-at 1.0,0 --ball circle` に変更します。ボールなしの試験では `--world ball` と `--ball-at 0.9,0.35` を両方外し、速度指令がゼロで LED が消えることを確認します。ライブ表示と MCAP では `/sim/local/follow_rates`、`/sim/odom`、`/sim/leds/color` を確認できます。認識結果を別ノードに渡すトピックはありません。

[学習コード](../../../../sdk/training/ball-follow/fused.py) は認識層を固定し、模範指令と合成画像の正解位置・色を使って行動出力層を学習します。離れた背景の誤反応を除くため、画像内の反応が強い領域の近くで中心と大きさを推定します。床面とカメラの角度から求めた見かけの直径も使うため、床の上にある半径 5 cm の球を前提とします。学習後に PyTorch と生成した C++ の出力を照合します。

`s1 project build fused01` で実機向けにもコンパイルできます。ビルドは機体への配布・起動を行いません。実機の処理時間と走行性能は別途確認が必要です。

複数の球や箱を置いて試す手順は [第13章　世界を作り、搭載カメラで撮影して、背景を増やして学習し直す](13-worlds.md) にあります。
