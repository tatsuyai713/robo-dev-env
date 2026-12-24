# ボール追従の例題：学習済みモデルを動かす 2 つのノード

S1 のカメラで床のボールを見つけ、ジンバルを向け、ボールの大きさに合わせて前後に動き、ボールの色に合わせて LED を光らせる例題です。認識も計画も、学習したニューラルネット（モデル）が決めます。この例題が示すのは「学習済みモデルを読み込んで実行するノードの作り方」で、例題のコードにモデルの計算は書いてありません。

このフォルダは、チュートリアル（[docs/MD/User/RoboMaster-S1/10-ball-pair.md](../../../docs/MD/User/RoboMaster-S1/10-ball-pair.md)）どおりに作業すると手元にできるプロジェクトと同じ形です。学習結果から書き出すファイル（`model.c`、`model.hpp`、`model.json`、`pair_model.hpp`）と、それに合わせて生成する `policy.hpp` だけが入っていません。

## 2 つのノード

プロジェクト 1 つの中に、ノード（プログラム）が 2 つあります。どちらも自分の `main.cpp` を持つ別々のプログラムで、機体には `プロジェクト名-vision` と `プロジェクト名-plan` の 2 本のアプリとして登録されます。

```text
カメラ ──画像──▶ vision ──検出結果──▶ plan ──▶ 車輪・ジンバル（follow_rates）と LED（駆動版）
                 認識のモデル  local/ball   床の確認 → 計画のモデル
```

| ノード | モデルの入力 | モデルの出力 | 自分で書いた処理 |
|---|---|---|---|
| [vision/](vision/) | カメラ画像 640×360 YUY2（バイト列そのまま） | 見えているか、ボールの中心、直径、色 | `vision.hpp`（モデルの出力に時刻を足して送る） |
| [plan/](plan/) | 検出結果とジンバルの角度 | 前後の速さ、旋回、ジンバルの左右と上下、LED の色 | `plan.hpp`（古い入力を使わない、床の確認）、`floor.hpp`（床の確認） |

ノードの間の信号 `ball`（トピック `local/ball`）は、ROS 2 の標準のメッセージ `visualization_msgs/msg/ImageMarker` です。`ros2 topic echo` や `s1 topic echo` でそのまま読めます。

| フィールド | 意味 |
|---|---|
| `header.stamp` | 撮影時刻（カメラ画像の時刻） |
| `action` | 0 = ボールが 1 個見えている、1 = 見えていない |
| `position.x`、`position.y` | ボールの中心（画素。640×360 の画像で、左上が 0, 0） |
| `scale` | 見かけの直径（画素）。計画のモデルは、これで距離を決める |
| `fill_color` | ボールの色（r、g、b は 0〜1）。計画のモデルは、これで LED の色を決める |

## モデルの読み込み

2 つのノードは、どちらも SDK のふつうの推論アプリと同じ仕組みでモデルを動かします（[README-inference.md](../../policy/s1_app/README-inference.md)）。

1. 学習の結果は `vision.onnx` と `plan.onnx` です。書き出し前の確認（`run`）が、PyTorch の学習時のモデルと同じ計算か、期待どおりに動くかを確かめてから書き出します。
2. `s1 project new … --example ball-follow --from 学習名` が、それぞれを onnx2c で C のコード（`model.c`）に変換し、呼び出し口 `model.hpp`（`model::forward`）と記録 `model.json` を各ノードに置きます。
3. `io.yaml` の `model:` に、モデルの入力と出力がどの信号のどのフィールドかが書いてあります。`s1 project generate` がそこから `policy.hpp` を作ります。`policy::observe` が受信したメッセージをモデルの入力に入れ、`policy::command` がモデルの出力をメッセージに入れます。
4. `vision.hpp` と `plan.hpp` は、`observe` → `model::forward` → `command` → `publish` を順に呼ぶだけです。

認識のモデルの入力は画像全体なので、`io.yaml` には `camera_yuy2.data.*`（配列全体）と書きます。画像の縮小や色の変換もモデルの中にあります。

## 作り方

学習済みのモデルを使うこの例題は、次の 2 行で作れます。`--backend` は付けません。通信方式は `s1 project deploy` で選びます。

```bash
sdk/training/ball-follow/run 学習名        # 書き出し前の確認。通ると vision.onnx、plan.onnx、gate.json ができる
s1 project new ball --example ball-follow --from 学習名
```

`学習名` は `bash sdk/training/ball-follow/sim.sh train 学習名 --engine mujoco`（Isaac は `ACCEPT_EULA=Y` を付けて `--engine isaac`）で作った学習結果です。確認（`run`）に通っていない結果、以前の SDK の形式の結果、`vision.json` のカメラの寸法（`optics`）が今の [optics.py](../../training/ball-follow/optics.py) と違う結果からは作れません。

車輪、ジンバル、LED を動かす駆動版は `--example ball-drive` で作り、四輪を浮かせて固定してから `s1 project start 名前` で起動し、`s1 project stop 名前` で止めます。予測版（`ball-follow`）は計画をログに出すだけです。違いは `pair_model.hpp` の `#define PAIR_DRIVE 1` の 1 行と、`io.yaml` の中継（`native_to_zenoh`）だけです。

自分で一から作る流れ（`s1 project new`、`s1 project node add`、`io.yaml`、`s1 project generate`）は、チュートリアルの[手順 6](../../../docs/MD/User/RoboMaster-S1/10-ball-pair.md#6自分で一から作る場合)にあります。

## ファイルの見分け方

| ファイル | 誰が書くか |
|---|---|
| `io.yaml` | 自分。使う信号（入力、出力、タイマー）と、モデルの入出力（`model:`）を選ぶ |
| `main.cpp`、`signals.cmake`、`policy.hpp` | `s1 project generate` が毎回作り直す。自分では書かない |
| `node.hpp`、`app.hpp` | `s1 project generate` が作る。`USER CODE BEGIN` と `USER CODE END` の間だけ自分で書く（作り直しても残る） |
| `vision.hpp`、`plan.hpp`、`floor.hpp` | 自分。処理の本体 |
| `CMakeLists.txt` | SDK のひな形のまま |
| `project.json`、`README.md` | `s1 project node add` が作る |
| `model.c`、`model.hpp`、`model.json`、`pair_model.hpp` | `s1 project new ... --from 学習名` が学習結果から書き出す（このフォルダには入っていない） |

## 安全のための確認は機体側

アプリに安全のためのコードは書きません。`s1 setup` が機体に入れる SDK の処理が、どのアプリの指令にも同じように行います。

| 確認 | 場所 |
|---|---|
| 80 ms より古い指令、時刻が前回より新しくない指令、数値でない値を捨てて止める。速さを 1.5 m/s、旋回とジンバルを 90°/s までに抑える | `sdk/robot/s1/follow_rates.hpp` |
| ジンバルが動ける範囲の端（左右 ±250°、下 20°、上 35°）で、外へ向かう指令を 0 にする | `sdk/robot/s1/gimbal_travel.hpp` |
| 指令が途切れたら止める（車輪 200 ms、ジンバル 300 ms） | `sdk/robot/s1/bench_drive.hpp`、`turret.hpp` |
| 登録して `s1 project start` で起動したアプリと、`s1 bench`・`s1 teleop` の指令だけを実行する。`s1 estop stop` でどれも止める | 機体のランチャー、`sdk/robot/s1/motion_source.hpp` |

この例題のノードが自分で行うのは、古い入力を使わないこと（`io.yaml` の `model.timeout_ms` と、同じ検出結果で 2 回計画しないこと）と、床のボールかの確認（この例題だけのもの）です。

## Native と Zenoh

ソースと `io.yaml` は、どちらのバックエンドでも同じです。`#ifdef` による書き分けもありません。バックエンドは `s1 project build|deploy 名前 --backend native|zenoh` で選びます。

Native では、2 つのノードの `io.yaml` に同じ `runtime: ipc_group:` が入っているので、検出結果とカメラ画像は機体内中継を通らずに直接届きます。ジンバル角（`joints`）と、駆動版の `led_color`、`follow_rates` は、計画ノードの `io.yaml` の `relay` に書いた中継を通ります。Zenoh では `relay` と `runtime` は使われません。

## 床のボールかの確認

認識のモデルは、ボールと同じ色の壁や板も「ボールが見えている」と答えることがあります。計画ノードは、地平線より上に写っているものや、写っている位置にしては大きすぎるもの（色の壁やパネル）を「見えていない」（`action` 1）に置き換えてから計画のモデルに渡します。半径 5 cm の床のボールが前提の、この例題だけの確認です。詳しくは [plan/README.md](plan/README.md#床のボールかの確認) にあります。
