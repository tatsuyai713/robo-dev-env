# plan　計画ノード

認識ノード（vision）から届く検出結果と、ジンバルの角度を学習済みの計画モデルに通して、動きと LED の色を決めるプログラムです。機体には `プロジェクト名-plan` の名前で登録されます。

- 予測版（`--example ball-follow`）：決めた動きをログに出すだけで、機体は動きません。
- 駆動版（`--example ball-drive`）：車体とジンバルの指令（`follow_rates`）と LED の色（`led_color`）を送ります。`s1 project start プロジェクト名` から `s1 project stop プロジェクト名` まで、機体が動きます。

## 処理の流れ

1. `main.cpp`：ノード `App`（`node.hpp`）を作って `rclcpp::spin()` する
2. `node.hpp`：`io.yaml` の `joints`（ジンバル角）と `ball`（検出結果）を購読する。検出結果が届くたびに `plan()` を呼ぶ（`io.yaml` の `model.trigger`）
3. `app.hpp`：`plan()` の USER CODE から `plan_step()` を呼ぶ
4. `plan.hpp`：
   - (a) `policy::observe` で入力を受け取る。検出結果かジンバル角がない、200 ms より古い（`io.yaml` の `model.timeout_ms`）、前回と同じ検出結果のときは何も送らない
   - (b) `floor.hpp` の `on_floor()` で、床の上のボールとして筋が通るかを確かめる。通らなければ「見えていない」としてモデルに渡す
   - (c) `model::forward` で計画のモデルを実行する
   - (d) 駆動版は、指令に今の時刻を入れて `policy::publish` で送る

## モデルの入力と出力

| | 内容 |
|---|---|
| 入力 0 | `ball.action`：0 = 見えている、1 = 見えていない |
| 入力 1、2 | `ball.position.x`、`y`：画面の上のボールの中心 → ジンバルの向きと進む向き |
| 入力 3 | `ball.scale`：見かけの直径 → 距離（前に進むか、止まるか、下がるか） |
| 入力 4〜6 | `ball.fill_color`：ボールの色 → LED の色 |
| 入力 7、8 | `joints.position.4`、`5`：ジンバルの左右と上下の角度 rad |
| 出力 0 | `follow_rates.twist.linear.x`：車体の前後 m/s |
| 出力 1 | `follow_rates.twist.angular.x`：車体の旋回 rad/s（左が正） |
| 出力 2、3 | `follow_rates.twist.angular.z`、`angular.y`：ジンバルの左右（左が正）と上下（下が正）rad/s |
| 出力 4〜6 | `led_color.r`、`g`、`b`：LED の色（0〜1） |

ボールが見えていないとき、動きの 4 値はモデルの中で 0 になります（`plan.onnx` の中で「見えている」を掛ける）。LED の色と、見えていないときに LED を消すことは、手で書いたコードではなく学習した出力です。

## ファイル

| ファイル | 内容 |
|---|---|
| `io.yaml` | 入力 `joints`、`ball`、出力 `led_color`、`follow_rates`、タイマー `plan: 33`、`model:`、中継 `relay`、`runtime.ipc_group`。駆動版は中継 `native_to_zenoh: [led_color, follow_rates]` も |
| `main.cpp`、`signals.cmake`、`policy.hpp` | 生成。自分では書かない |
| `node.hpp` | 生成。自分のコードはない |
| `app.hpp` | 生成。USER CODE に `#include "plan.hpp"` と `plan_step(*this);` |
| `plan.hpp` | 計画処理（古い入力の確認、床の確認、モデル、送信） |
| `floor.hpp` | 床のボールかの確認 `on_floor()`（この例題だけのもの） |
| `model.c`、`model.hpp`、`model.json` | 学習結果の `plan.onnx` から書き出す（例題フォルダには入っていない） |
| `pair_model.hpp` | カメラとジンバルの寸法（`PAIR_FOCAL_PX` など）と、駆動版の `PAIR_DRIVE`。学習結果から書き出す |

ログの `plan seen=1 size=… forward=… turn=… yaw=… pitch=… led=…` は、30 回に 1 回の計画です。`seen=0` は、ボールが見えていないか、床の確認で「見えていない」にしたことを示します。

## 床のボールかの確認

認識のモデルは、ボールと同じ色の壁や板も「ボールが見えている」と答えることがあります。そこで `floor.hpp` の `on_floor()` が、ジンバルの上下の角度（`joint_states` の `position[5]`）とカメラの寸法から、次を確かめます。

- 床に置いたボールの中心は、必ず地平線より下に写る。地平線より上なら床のボールではない
- 写っている行が決まれば、ボールまでの距離が決まり、見かけの直径も決まる。それより大きすぎるもの（遠くの壁一面、パネル）は床のボールではない
- 小さすぎるのは認める（画面の端で欠けたボール、一部が隠れたボール）
- 画面の下端にかかって写るもの（近くのボール）は、中心が画面のすぐ下にある床のボールの 1.25 倍の大きさまで認める

レンズは校正していない（焦点距離が ±10% ほど違うかもしれない）ので、見下ろす角度に 3.4 度、直径に「2 倍 + 8 画素」の余裕を取っています。カメラの寸法は `pair_model.hpp` の値（学習結果の `vision.json` の `optics`、学習側の `optics.py` と同じ数値）です。学習でも同じ確認を使います（`visual.py` の `on_floor`。同じ結果になることを試験で確かめています）。半径 5 cm のボールを床に置く前提なので、大きさの違うボールや、台の上のボールは見えていない扱いになります。

## 安全のための確認

アプリには書きません。古い指令を捨てる、速さとジンバルの範囲を制限する、指令が途切れたら止める、登録したアプリの指令だけを実行する、という確認は、`s1 setup` が機体に入れる SDK が行います（[例題の README](../README.md#安全のための確認は機体側)）。計画ノードが送らなくなると、機体は自分で止まります。
