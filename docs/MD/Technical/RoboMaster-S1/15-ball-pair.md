# 15　画像認識と行動計画のプロセス間通信

## ノード境界

例題 [sdk/examples/s1-ball-follow](../../../../sdk/examples/s1-ball-follow/) は、ノードを 2 つ持つ 1 つのプロジェクトです（`s1 project new` の後に `s1 project node add`）。どちらのノードも、学習したモデルを SDK の推論の仕組み（`io.yaml` の `model:`、[README-inference.md](../../../../sdk/policy/s1_app/README-inference.md)）で読み込んで実行します。例題のソースにニューラルネットの計算は書きません。

| ノード | モデルの入力 | モデルの出力 |
|---|---|---|
| `vision` | `camera_yuy2.data.*`（640×360 YUY2 のバイト列 460800 個そのまま。縮小と色の変換はモデルの中） | `ball` の `action`、`position.x`、`position.y`、`scale`、`fill_color.r/g/b` の 7 値 |
| `plan` | `ball` の 7 値と `joints.position.4`、`joints.position.5`（ジンバルの左右と上下） | `follow_rates.twist.linear.x`（前後）、`angular.x`（旋回）、`angular.z`（ジンバル左右）、`angular.y`（ジンバル上下）、`led_color.r/g/b` の 7 値 |

見かけの直径から距離（前に進むか下がるか）、色から LED の色、画面の上の位置からジンバルと車体の向きを決めるのは、どれも plan のモデルが学習した判断です。見えていないとき（`action` が 1）、動きの 4 値はモデルの中で 0 になり（`plan.onnx` の中で「見えている」を掛ける）、LED は消えるように学習しています（下の「書き出し前の確認」の最後の行）。画像そのものは plan に渡しません。各ノードは自分の `main.cpp` を持つ別々のプログラムで、機体には `プロジェクト名-vision` と `プロジェクト名-plan` の 2 件として登録されます。

## ノード間のメッセージ

信号 `ball`（[signals.yaml](../../../../sdk/policy/signals.yaml) の inputs と outputs の両方にある信号）、トピックは機体名前空間の下の `local/ball`、型は ROS 2 の標準メッセージ `visualization_msgs/msg/ImageMarker` です。画像の上の円を表す標準の型で、Lichtblick などでそのまま描けます。

| フィールド | 値 | 入れる場所 |
|---|---|---|
| `header.stamp` | 撮影時刻（`camera_yuy2` の `header.stamp` をそのまま） | `vision.hpp` |
| `ns` | `ball` | `vision.hpp` |
| `action` | 0（ADD）= ボールが 1 個見えている、1（REMOVE）= 見えていない | モデル（`policy::command`） |
| `position.x`、`position.y` | 中心（画素。640×360、左上が原点） | モデル |
| `scale` | 見かけの直径（画素） | モデル |
| `fill_color.r/g/b` | ボールの色（0〜1） | モデル |
| `fill_color.a` | 1 | `vision.hpp` |

機体内の中継（Native のグループ外への受け渡し）は、[guard.hpp](../../../../sdk/robot/relay/guard.hpp) の `Sensor::ball` でこの型を確かめます（`ns` が `ball`、`action` が 0 か 1、位置と直径が有限で範囲内、色が 0〜1）。

## ソースの構成

| ファイル | 内容 |
|---|---|
| `vision/vision.hpp` | `vision_step`：`policy::observe`（画像）→ `model::forward` → `policy::command` → 時刻と `ns` を入れて `policy::publish` |
| `plan/plan.hpp` | `plan_step`：`policy::observe`（ball とジンバル角）→ 同じ撮影時刻の検出結果を 2 回使わない確認 → 床の確認 → `model::forward` → `policy::command`。駆動版（`PAIR_DRIVE`）だけ `follow_rates` に今の時刻を入れて `policy::publish` |
| `plan/floor.hpp` | この例題だけの確認 `on_floor()`（下の「床のボールの確認」） |
| `*/model.c`、`model.hpp`、`model.json` | `s1 project new` が書き出す。onnx2c が ONNX から作った C、呼び出し口、どの学習結果から作ったかの記録 |
| `*/policy.hpp` | `io.yaml` の `model:` から生成。`observe`、`Command`、`command`、`publish` |
| `plan/pair_model.hpp` | `s1 project new` が書き出す。カメラとジンバルの寸法（`PAIR_FOCAL_PX`、`PAIR_PIVOT_HEIGHT_M`、`PAIR_CAMERA_AHEAD_M`、`PAIR_CAMERA_ABOVE_M`、`PAIR_CAMERA_UPTILT_RAD`、`PAIR_BALL_RADIUS_M`）と、駆動版の `PAIR_DRIVE` |

ソースは rclcpp の API だけを使い、通信方式による書き分け（`#ifdef`）はありません。ソースと `io.yaml` は SIM、Native、Zenoh で同じです。例題のソースは `s1 project new … --example` のときにプロジェクトへ写すので、SDK の例題が変わっても既存のプロジェクトは変わりません。

## 推論の仕組みに加えたもの

2 つのモデルを読み込むために、SDK の `model:` の仕組みを次のように一般化しています。どれも例題専用ではありません。

| 項目 | 内容 |
|---|---|
| 配列全体の入力 `信号.フィールド.*` | `camera_yuy2.data.*` のように、配列のフィールド全体を 1 つの入力にする（[app_io.py](../../../../sdk/policy/app_io.py) の `Field.whole`）。入力はそれ 1 つだけ。`policy::observe(const App&, model::Input* x)` は時刻の古さと要素数を確かめて `std::copy` する |
| 入力の型 `model::Input` | onnx2c の入力の型を ONNX から読み、`model.hpp` に `using Input = …;` を書く（[onnx_c.py](../../../../sdk/policy/onnx_c.py) の `signature`）。float の行は従来どおり、uint8 の画像は `const uint8_t (*)[360][1280]` としてそのまま渡す |
| 大きさの照合 | `policy.hpp` に `static_assert(inputs == model::inputs && outputs == model::outputs)` を入れる |
| モデルごとのフォルダー | ノードのフォルダーごとに `model.c`、`model.hpp`、`model.json` を持つ。ビルドのたびに `model.json` の SHA-256 と `io` を照合する（`s1_learning.verify_app`） |
| ビルドの最適化 | 機体用（Android の armeabi-v7a）のビルドは `-O3 -mfpu=neon`（[RobotSDKConfig.cmake](../../../../sdk/cmake/RobotSDKConfig.cmake)） |
| 標準メッセージの依存 | `visualization_msgs` を使うときに `geometry_msgs` と `std_msgs` もリンクする（`app_io.MESSAGE_DEPENDS`） |

`io.yaml` の `trigger` は、その入力が届いたときに最初のタイマーの関数を呼ぶ指定です。vision は `trigger: camera_yuy2`（画像が届くたび）、plan は `trigger: ball`（検出結果が届くたび）で、タイマー 33 ms は入力が届かない間の見張りです。plan の見張りは同じ検出結果で `plan()` を呼ぶので、`plan.hpp` は撮影時刻で新しい結果だけを使います。

## 通信

| 項目 | Native | Zenoh |
|---|---|---|
| カメラ | `s1_camera` が IPC グループの共有メモリに直接書く。vision には中継がない | `s1_camera` が Zenoh の共有メモリで `camera/image_yuy2` を配信する |
| ノード間（`local/ball`） | 同じ IPC グループ（プロジェクト名）の中で直接届く | 同じ機体内のノード同士で、Zenoh を通る |
| ジンバル角、駆動指令 | plan の機体内中継を通る（`relay: zenoh_to_native: [joints]`、駆動版は `native_to_zenoh: [led_color, follow_rates]`） | 直接受信、直接送信 |

各ノードの `io.yaml` には `s1 project node add` が `runtime: ipc_group: プロジェクト名` を書きます（[01 の第 5 節](01-s1-architecture.md)）。`io.yaml` の `relay` は Native でだけ使われ、Zenoh では読まれません。駆動指令 `follow_rates` は、Native では中継が `cmd_vel` と `cmd_gimbal` に変換し、Zenoh では `s1_telemetry` が直接購読します。どちらも同じ検査を通ります（下の「安全のための処理の置き場所」）。`local/` という名前は約束ごとで、ネットワークでの隔離ではありません。

**今のソースのこの例題は、実機で動かしていません。** 2 つのノードのプロジェクト、Native の IPC グループ、中継の `follow_rates` の変換、Zenoh でのカメラ画像と駆動指令、ジンバルの動ける範囲の制限（`gimbal_travel.hpp`）は、どれも今の版を実機で実行していません。機体側の処理の反映には `s1 setup` と機体の再起動が必要です。

## 安全のための処理の置き場所

アプリには安全のためのコードを書きません。どのアプリの指令にも効く処理は、`s1 setup` で機体に入る SDK（`sdk/robot`）にあります。

| 処理 | 場所 | 内容 |
|---|---|---|
| 古い指令、正しくない指令を捨てる | [follow_rates.hpp](../../../../sdk/robot/s1/follow_rates.hpp) | 80 ms より古いもの、時刻が前回より新しくないもの、`nanosec` が範囲外のもの、有限でない値、`linear.z` が 0 でないものを停止にする |
| 速さの上限 | `follow_rates.hpp`、[bench_drive.hpp](../../../../sdk/robot/s1/bench_drive.hpp) | 車体 1.5 m/s、旋回とジンバルの各軸 90°/s |
| ジンバルの動ける範囲 | [gimbal_travel.hpp](../../../../sdk/robot/s1/gimbal_travel.hpp)（`onboard/controls.hpp` の `turn()` で適用） | 左右 ±250°、下 20°、上 35° の端の 1° 手前から、外へ向かう角速度を 0 にする。200 ms より古い角度しかなければ何もしない（ファームウェアの端は残る） |
| 指令が途切れたら止める | `bench_drive.hpp`、[turret.hpp](../../../../sdk/robot/s1/turret.hpp) | 車輪は 200 ms、ジンバルは 300 ms |
| 指令を送れるアプリを限る | 機体に登録して `s1 project start` で起動したアプリと、`s1 bench`・`s1 teleop` のセッション | それ以外の送信者には `bench session required` を返し、動かない。セッションと `s1 estop stop` の間は、常駐アプリの動作指令を捨てる（[01 の第 6 節](01-s1-architecture.md)） |
| 中継の型の確認 | [guard.hpp](../../../../sdk/robot/relay/guard.hpp) | Native のグループ外に渡す信号の型と値の範囲 |

例題に残るのは、例題の判断に固有のものだけです。

| 処理 | 場所 | 内容 |
|---|---|---|
| 入力の古さ | `io.yaml` の `model.timeout_ms`（生成された `policy::observe`） | 画像、検出結果、ジンバル角が 200 ms より古いとモデルを動かさず、何も送らない。送らなければ機体側の見張りが止める |
| 同じ検出結果を 2 回使わない | `plan.hpp` | 認識が止まったとき、見張りのタイマーが古い結果で指令を出し続けないようにする |
| 床のボールの確認 | `floor.hpp` | 下の「床のボールの確認」 |

## SIM での確認

`s1 sim プロジェクト名` は vision と plan をそれぞれ PC 用にビルドし、1 つの SIM に対して vision、plan の順に起動します。`--world ball` で床にボールを置きます（[06 の第 4 節](06-s1-topics.md)）。

```bash
s1 sim プロジェクト名 --world ball --live
s1 sim プロジェクト名 --world ball --ball-at 0.9,0.35 --ball circle --seconds 30 --live
```

- SIM の通信方式は常に Zenoh です。`local/ball` も Zenoh で届きます。カメラ画像 `camera_yuy2` は、SIM でも実機と同じ `camera/image_yuy2` で配信します（[01 の第 8 節](01-s1-architecture.md)）。
- `s1 sim` は走行を常に許可するので、駆動版では車輪とジンバルが動きます。
- 終了すると、各ノードのログ（`プロジェクト名-vision.log`、`プロジェクト名-plan.log`）を画面に表示し、`workspace/s1/results/sessions/プロジェクト名/sim-日時/` に MCAP と一緒に保存します。

| ノード | 行 | 分かること |
|---|---|---|
| vision | `vision seen=… x=… y=… size=… rgb=…`（30 枚に 1 回） | 画像を受け取ってモデルを動かしている |
| plan | `plan seen=… size=… forward=… turn=… yaw=… pitch=… led=…`（30 回に 1 回） | 検出結果とジンバル角がそろい、モデルを動かしている。`seen=0` は見えていないか、床の確認で見えていない扱いにした |

### SIM での測定

Isaac Lab で学習した結果 `workspace/s1/results/ball-follow/ballv2`（シード 43）の駆動版を、PC の SIM（`--world ball`）で動かし、記録した MCAP の `/sim/tf`（車体の位置と向き）、`/sim/sim/ball`（ボールの正しい位置）、`/sim/joint_states`、`/sim/leds/color`、`/sim/local/ball` から測りました（2026-12-19、各 1 回）。位置と色ごとの値は [User ガイド 10 の表](../../User/RoboMaster-S1/10-ball-pair.md#pc-の-sim-で確認する) にあります。実機では測っていません。

| 項目 | 結果 |
|---|---|
| 止まった距離（車体の中心からボールの中心、水平。止まったボール 6 か所、6 色） | 0.78〜0.81 m（目標 `STOP_DISTANCE` は 0.75 m） |
| 止まったボールの向きのずれ（車体、最後の 3 秒） | 0.01〜0.14° |
| 動くボール（0.15 m/s、`--ball circle`、`--ball line`）の向きのずれの平均 | 車体 2.0° と 2.9°、ジンバル 1.3° と 2.2° |
| LED | 6 色とも、ボールの色に近い色（例: 赤 208, 30, 31、青 28, 51, 212） |
| ボールのない世界（色の壁とパネル） | 認識のモデルは 100 % の画像で「見えている」と答え、床の確認がすべて退けた。走行 0 m、LED は消灯 |
| PC の CPU 時間（Core i7-14700K、1 コア、`-O3`） | 認識のモデル 1 枚あたり約 5 ms、計画のモデル約 0.003 ms |

機体（ARMv7、`-O3 -mfpu=neon`）での時間は測っていません。

## 学習から書き出しまで

ボール追従の学習は `s1 train` ではなく、[sdk/training/ball-follow](../../../../sdk/training/ball-follow/) のスクリプトで行います。

```mermaid
flowchart TD
  V["train-vision"] -->|"vision.json"| P["train-plan"]
  T["train"] -->|"vision.json と plan.json"| R["run（確認）"]
  P -->|"plan.json"| R
  R -->|"通ったとき"| O["vision.onnx、plan.onnx、gate.json"]
  O --> X["s1 project new --example"]
  X --> C["onnx2c で model.c"]
```

書式は `bash sdk/training/ball-follow/sim.sh {train,train-vision,train-plan,play} NAME --engine {mujoco,isaac} [--parallel N] [--iterations N] [--seed N]` で、結果は `workspace/s1/results/ball-follow/NAME/` に置きます（[sim.sh](../../../../sdk/training/ball-follow/sim.sh)）。`--engine` は省略できません。MuJoCo は CPU、Isaac は `isaac` コンテナの GPU（`cuda:0`）で動き、Isaac には `ACCEPT_EULA=Y` が要ります。

| 段階 | 動作 | 既定と条件 |
|---|---|---|
| `train-vision` | 新しいフォルダを作り（既にあると失敗）、合成画像で認識のモデル（畳み込みと注意機構、見えているか・中心・直径・色の出力）を教師あり学習して `vision.json` を書く。背景には床の模様と砲身の先端も描く。学習後に、確かめ用の床のボールで床の確認に通る割合を測り（`visual.vision_score`、距離ごとの最低）、90 % 未満ならシードを変えて最大 3 候補を学習して最良のものを残す。物理シミュレーターと PPO は使わない | `--seed` だけを使う |
| `train-plan` | `vision.json` があり `plan.json` がないフォルダで、認識のモデルを固定し、計画のモデル（9 入力 → 7 出力）を模範の指令で合わせてから `--iterations` 回の PPO を行う。動きの出力（前後、旋回、ジンバル）は、計画ノードがボールを見て指令を送った手順だけから学ぶ。LED は報酬と補助の損失（ボールの色、見えていなければ消灯）で学ぶ。前後の速さにも、模範の指令（止まる大きさで 0）への補助の損失を加える。試行の 4 分の 1 は、ボールを止まる距離の近く（±0.12 m）から始める。見かけの大きさの誤差は、止まる大きさとの比の対数で測る。`plan.json`、`visual.json`、`metrics.jsonl` を書く | 並列 12（MuJoCo）／36（Isaac）、`--iterations 48`、`--seed 43`。範囲は並列 1〜256、反復 1〜10000 |
| `train` | `train-vision` と `train-plan` を同じシードで続けて行う。User ガイド 00 の 04、05 が使う | 既定は `train-plan` と同じ |
| `play` | 学習結果を 6 秒動かし、誤検出や左右からの接近の評価を `play-ENGINE.json` に、最初の環境の動画を `play-ENGINE.mp4` に書く。続けて `run NAME --check` を行う | 並列 16 |

**再現性。** 乱数はすべて `--seed` から決まり、同じコマンドは同じ重みになります。Isaac では CUDA の決定的な計算（cuDNN の deterministic、`torch.use_deterministic_algorithms`、`CUBLAS_WORKSPACE_CONFIG=:4096:8`）を使います。同じ PC と GPU で同じコマンドを 3 回実行し、`plan.json` がバイト単位で同じになることを確かめました。別の GPU やドライバーでも同じになるかは確かめていません。

| エンジン | 学習名 | シード | 学習の時間 | 確認（`run`） |
|---|---|---|---|---|
| Isaac Lab | `ballv2` | 43 | 3 分 27 秒 | 通過 |
| Isaac Lab | 同じコマンドの 2 回目 | 43 | 2 分 43 秒 | 通過（重みは 1 回目とバイト単位で同じ） |
| Isaac Lab | 同じコマンドの 3 回目 | 43 | 2 分 38 秒 | 通過（同上） |
| MuJoCo | `ballv2m` | 43 | 4 分 34 秒 | 通過（止まる大きさで +0.03 m/s） |
| MuJoCo | 同じコマンドの 2 回目 | 43 | 12 分 49 秒 | 通過（重みは 1 回目とバイト単位で同じ） |
| MuJoCo | 同じコマンドの 3 回目 | 43 | 13 分 01 秒 | 通過（同上） |

2026-12-19 に 1 台の PC（CPU は Core i7-14700K、GPU は RTX A2000 8 GB Laptop）で測った値で、時間は目安です。ほかの学習と同時に測った回があります。Isaac Lab の時間は Isaac Lab の起動（約 30 秒）を含みます。Isaac の学習中、GPU の使用率は平均約 55 %、GPU のメモリは学習前より最大約 1.8 GB 増えました。MuJoCo は GPU を使いません。

MuJoCo の 2 回目と 3 回目は 2 つ同時に実行したので、時間が長くなっています。**以前の版の MuJoCo の学習は確認 7 に通りませんでした**（止まる大きさで後ろへ 0.15〜0.32 m/s。シード 43〜45）。PPO の損失に、計画ノードがボールを見ておらず動きの指令を送らなかった手順の動きまで入っていたためです。その手順の動きは何にも影響しないので、優位度（advantage）は雑音で、それが共有の層を通じて、見えているボールへの指令をずらしていました。PPO の場面（背景の物体がある合成画像）では、認識のモデルの検出が床の確認に通るのは、ボールが写っている画像の約 1 割だけなので、雑音のほうが多くなります。並列 12 の MuJoCo は並列 36 の Isaac より 1 回の標本が少なく、ずれが大きく出ました（Isaac の `ballv2` でも −0.08 m/s）。今の版は、動きの出力をボールが見えていた手順だけから学びます（[visual.py](../../../../sdk/training/ball-follow/visual.py) の `train_plan`）。MuJoCo の車体の応答の遅れは原因ではありません（下の「エンジンの車体の応答」）。この修正のあとも、シード 44 の MuJoCo の学習は確認 7 に通りませんでした（止まる大きさで前へ 0.19 m/s）。認識のモデルが背景のある画面でボールを見つけにくいこと（PPO の場面で約 1 割）は直しておらず、MuJoCo の学習はシードによって通らないことがあります。

### エンジンの車体の応答

SIM の車体の動きが実機と合っているかは、地上での実機の応答を測っていないので確かめられていません（[測定の記録](../../Research/RoboMaster-S1/measurements.md)では、地上の速さと距離は未校正）。2 つのエンジンの間では、次のとおり小さな速度差への応答が違います（2026-12-19、[batch.py](../../../../sdk/sim/learning/s1/batch.py) の `Bodies('mujoco')` と、Isaac と同じ駆動の式を計算する `PlanarBodies` の `configure`、制御周期 0.05 秒）。

| 指令 | MuJoCo（車輪の滑りの剛性 80 N/(m/s)、2 ms ごと） | Isaac Lab の駆動の式（応答 100 ms） |
|---|---|---|
| 0 → 0.2 m/s | 0.05 秒後 0.16 m/s、0.1 秒後 0.19 m/s | 0.05 秒後 0.09 m/s、0.1 秒後 0.14 m/s、0.3 秒後 0.19 m/s |
| 0 → 1.0 m/s | 1 輪 4 N の上限で加速（約 5 m/s²）、0.2 秒で 0.96 m/s | 同じ上限（約 5 m/s²） |

MuJoCo のほうが小さな差に速く追従します。ボールの前で止まる動きは MuJoCo のほうが遅れが少ないので、MuJoCo の学習が止まる大きさで後ろ向きの指令を出していた原因（上）は車体の遅れではありません。実機の応答を測るまで、どちらのエンジンも変えていません。

## 書き出し前の確認

`bash sdk/training/ball-follow/run NAME [--check]`（[run](../../../../sdk/training/ball-follow/run)、[export.py](../../../../sdk/training/ball-follow/export.py)）は、`VisionModel`、`PlanModel`（[image_actor.py](../../../../sdk/training/ball-follow/image_actor.py)）を ONNX（opset 17）に書き出し、`s1 project new` と同じ変換（`ball_pair.model_code`、onnx2c）で C にし、その C を共有ライブラリにして（`onnx_c.library`）確かめます。床の確認は例題の `floor.hpp` を [gate.cpp](../../../../sdk/training/ball-follow/gate.cpp) で呼びます。

| 確認 | 合格の条件 |
|---|---|
| 1　中央のボール | 止まる距離（0.75 m）の 6 色の床のボールを見つけ、中心の誤差 12 画素未満、直径の誤差 25 % 以内、色の誤差 45 以内（0〜255） |
| 2　色のないもの | 0.5〜1.4 m の 6 色のボールを見つけ、灰色のボールと何も写っていない灰色の画像は「見えていない」 |
| 3　描いた円 | 中央の円 1 個は中央のボールと判断し、円が 2 個の画像と左端で切れた円は「見えていない」 |
| 3b　ボールのない画像 | 背景と床の模様の 288 枚で、床の確認まで通るのは 14 枚まで |
| 4　計算の一致 | 2 つのモデルの PyTorch、ONNX Runtime、C（onnx2c の `model.c`）が一致する（action、指令、色は 2e-3、中心と直径は 0.05 px、さらに相対 1e-4） |
| 5　床の確認 | 床のボール（0.5〜1.8 m、ジンバルを球に向けた場合と水平の場合）を 85 % 以上見つけ、そのうち 90 % 以上（各条件で 60 % 以上）が `on_floor()` を通る。0.45 m 浮かせたボールは 1 つも通らない |
| 6　下端の横長の物体 | 画面の下端にかかったボールの色の横長の物体 48 個が、床の確認を 1 つも通らない |
| 7　計画 | 小さく見える（直径 0.6 倍）なら前進 0.2 m/s 超、止まる大きさで ±0.15 m/s 未満、大きく見える（1.8 倍）なら後退 0.2 m/s 超。画面の右（左）でジンバルと車体を右（左）へ、画面の下（上）でジンバルを下（上）へ向け、ジンバルが左を向いていれば車体を左へ回してジンバルを戻す |
| 7　LED | 6 色のボールで LED の誤差 45 以内。見えていないとき（ジンバル角と位置を変えた 90 通り）LED は 0.1 以下、動きの指令はすべて 0 |

`NG:` の行が 1 つでもあると、学習結果の設定と次に試すコマンド（シードを 1 つ変えた `sim.sh train`）を表示し（[advice.py](../../../../sdk/training/ball-follow/advice.py)）、何も書き出しません。全部に通ると `vision.onnx`、`plan.onnx` と確認の記録 `gate.json` を結果のフォルダに写します。`gate.json` には確認の版（`ball-follow-gate-6`）、`vision.json`、`plan.json`、2 つの ONNX の SHA-256 と、確認に使ったソース（学習のスクリプト、例題のソース、`onnx_c.py`、`ball_pair.py`）の SHA-256 が入ります。

`s1 project new APP --example ball-follow|ball-drive --from NAME`（[ball_pair.py](../../../../sdk/tools/ball_pair.py)）は、今の版の `gate.json` があり、記録した SHA-256 が今のファイルと一致する学習結果だけを受け付けます。2 つのノードを追加して例題のソースを写し、確認に通った ONNX をその場で onnx2c にかけて各ノードの `model.c`、`model.hpp` を作り、`model.json`（学習結果、ノード、`io`、ONNX の SHA-256、ファイルの SHA-256）と `plan/pair_model.hpp` を書いてから `s1 project generate` を実行します。このコマンドに `--backend` はありません。通信方式は `s1 project build` と `s1 project deploy` の `--backend native|zenoh` で選びます。

## カメラの模型

学習のカメラ、ジンバル、球の寸法は [optics.py](../../../../sdk/training/ball-follow/optics.py) の 1 か所にあり、SIM のカメラ（[models/s1.xml](../../../../sdk/robot/s1/ros2/s1_ros2/models/s1.xml) の `rgb`、fovy 58.72）の理想ピンホールと同じ値です。SIM のカメラがこのピンホールのまま画像を出すのは、`s1 config` の `sim.camera` が `pinhole` のときか、選択中の機体にその解像度の校正値がないときだけです。校正値があると、SIM はアプリが受け取る `camera/image_yuy2` にもレンズの歪みを付けるので、学習の画像とは一致しません（[06 の第 4 節](06-s1-topics.md)）。

| 定数 | 値 | 意味 |
|---|---|---|
| `FOCAL` | 320 px（640×360） | 焦点距離。水平画角約 90°。未校正 |
| `PAN_HEIGHT` | 0.20555 m | ジンバルの上下の回転軸の床からの高さ |
| `CAM_FORWARD`、`CAM_UP` | 0.07453 m、0.0295 m | 回転軸からカメラまで（前、上）。tilt 0 でカメラは床から 0.235 m |
| `CAM_UPTILT` | 0.04161 rad（2.38°） | 光軸がジンバルの向きより上を向く角度（URDF の `camera_optical_link`） |
| `BALL_RADIUS` | 0.05 m | 床に置いた球の半径 |
| `NEAR`、`FAR` | 0.30 m、1.80 m | 学習する球の距離（車体の中心から球の中心、水平） |
| `STOP_DISTANCE` | 0.75 m | 止まる距離。この距離で中央に捉えた球の見かけの直径 `STOP_DIAMETER`（約 46.5 px）が行動計画の目標 |

焦点距離は校正値ではありません。実機の記録 1 コマ（砲身の先端が画面の下端に写る）を、URDF の砲身のメッシュと `camera_optical_link` で投影して合わせた値です（根拠は `optics.py` のコメント）。レンズのゆがみは扱いません。学習結果の `vision.json` と `visual.json` には、使った値が `optics` として入ります。`ball_pair.py` はそれを `pair_model.hpp` に書き出します。`optics` がない結果や、今の `optics.py` と値が違う結果は、`run` も `s1 project new --example` も受け付けません。

## 床のボールの確認

認識のモデルは、球と同じ色の壁や板にも「見えている」と答えることがあります。plan は、`action` が 0 の検出結果を `on_floor(x, y, size, tilt)`（[floor.hpp](../../../../sdk/examples/s1-ball-follow/plan/floor.hpp)）で確かめ、偽なら `action` を 1 にしてから計画のモデルに渡します。tilt は `joint_states` の `position[5]`（下向きが正）です。学習の PPO と書き出し前の確認も、同じ規則を使います。

```mermaid
flowchart TD
  D["検出 x, y, size"] --> E["期待直径"]
  T["tilt"] --> E
  E --> H{"期待直径 > 0"}
  H -->|"いいえ"| X["見えていない"]
  H -->|"はい"| B{"下端にかかる"}
  B -->|"はい"| W["下端の上限で比べる"]
  B -->|"いいえ"| C{"size ≦ 2 × 期待直径 + 8"}
  W --> S["判定"]
  C --> S
```

`floor_diameter(u, v, tilt)` は、画素 (u, v) に床の球の中心が写っているとしたときの見かけの直径を返します。f は焦点距離、R は球の半径、pivot_height、ahead、above、uptilt は `pair_model.hpp` の `PAIR_*` です。

1. カメラの高さ h = pivot_height + above·cos(tilt) − ahead·sin(tilt)
2. 光軸の下向きの角度 a = tilt − uptilt。画素の向き right = (u − 320)/f、down = (v − 180)/f
3. 光線の見下ろし角 δ = asin(drop / |(forward, right, drop)|) + 0.06 rad。ここで forward = cos a − down·sin a、drop = sin a + down·cos a
4. δ ≦ 0（地平線より上）なら 0 を返す（床の球ではない）
5. 球の中心までの距離 r = (h − R)/sin δ。r ≦ R（カメラのすぐ前）なら 2f を返す
6. それ以外は、見かけの直径 = 2f·tan(asin(R/r))

`on_floor()` は、値が有限でなければ偽、期待直径が 0 なら偽です。検出が画面の下端にかかる（y + size/2 ≧ 352）ときは、edge = `floor_diameter(x, 360)` として、size ≦ 1.25 × `floor_diameter(x, 360 + edge/2)` + 8 なら真です（下端で欠けた球は、見えている部分の中心が本当の中心より上に来るため）。それ以外は size ≦ 2 × 期待直径 + 8 なら真です。0.06 rad（3.4°）と「2 倍 + 8 px」は、焦点距離の誤差（±10% ほどありうる）、ジンバル角の時刻ずれ、CNN の 8×8 画素のマス単位を見込んだ余裕です。小さすぎるものは退けません（端で欠けた球、隠れた球）。

限界：

- 半径 5 cm の球が床にある前提です。大きさの違う球や台の上の球は見えていない扱いになります。
- 画面の下端にかかる球は、上の上限より大きく写ると退けられます。どの距離から退けられるかは計算していません。

## カメラ更新が約 8.6 Hz に落ちる現象

純正の ISP/HAL のカメラセッションは、約 4 回に 1 回、画像が 2 枚ずつ約 204 ms 間隔でしか届かない状態（更新約 8.6 Hz）で始まります。Native と Zenoh の両方で起きます。測定では、この状態のとき CPU はほぼ空いており、純正の `test_cam_hal` の各スレッドは待機中、ISP の割り込みは毎秒約 40 回（正常時は約 60 回）でした。セッションが低いレートで始まる現象で、SDK 側の処理待ちではありません。

Launcher のカメラワーカーは、セッション開始直後の数十枚で HAL からの読み取り待ちを測り、遅いセッションを終了して HAL を起動し直します。判定の窓、しきい値、再起動の回数は [02 のカメラの処理経路](02-s1-services.md) にあります。この処理を入れたビルドで測ると、12 回のセッション開始はすべて約 30 Hz でした。反映には `s1 setup` と機体の再起動が必要です。
