# 17　共通の推論 API と LWRCL

## アプリの境界

```mermaid
flowchart LR
 A[MuJoCo] --> W[実験別の重み]
 B[Isaac Sim] --> W
 W --> M[model.predict]
 O[位置・目標] --> N[robot::observe]
 N --> U[control.hpp]
 U --> M
 M --> V[速度の検査と制限]
 V --> D[Microduck robotd]
 V --> S[S1 推論トピック]
```

機体ごとの違いを吸収するのは、目標の方向から水平速度を返す C++17 の関数です。学習済みのネットワークは 2 入力、8 隠れユニット、2 出力で、活性化には tanh を使います。これ以外のネットワークやカメラのテンソルは、この API の対象外です。学習は機種ごとに行いますが、`control.hpp` は同じものを使います。

| 関数・型 | 契約 |
|---|---|
| `robot::observe(x,y,yaw,gx,gy)` | メートル、ラジアンで受け取り、目標差を車体座標へ回転。距離と 0.20 m の大きい方で割る |
| `robot::Observation` | 前方と左方の 2 要素。距離 5 cm 以内ではゼロ |
| `robot::Policy::predict(state)` | 実験の重みによる推論。S1 は機体上で CPU と NEON を検査して選択 |
| `robot::Velocity` | x と y が m/s。回頭成分は使わない |
| `robot::step(model,state,control)` | ゼロ観測・非有限値で停止。指令値を機種の速度範囲へ制限 |

実装は [共通 API](../../../../sdk/policy/robot_policy.hpp) と [ユーザー関数](../../../../sdk/policy/control.hpp) にあります。コールバックを呼び出す側の処理は、次のようになります。

```cpp
robot::Policy model;
auto obs = robot::observe(x, y, yaw, goal_x, goal_y);
auto v = robot::step(model, obs, control);
```

## io.yaml から生成するアプリ（S1 と Microduck）

上の `robot::Policy` は、以前の形式の固定のネットワーク（2 入力、8 隠れ、2 出力）だけを扱います。io.yaml から作る学習用プロジェクトでは、利用者が PyTorch で書いた任意の形のモデルを ONNX に書き出し、onnx2c で C のコードに変換します。生成される `policy.hpp` の契約は両機種で同じです。

| 関数 | 契約 |
|---|---|
| `policy::observe(app, x)` | io.yaml の `model.inputs` の順に `x` を埋める。未受信、`timeout_ms` より古い、数値でない入力があれば false |
| `model::forward(x, y)` | onnx2c が生成した計算。C の数学関数だけを使う |
| `policy::command(y)` | `model.outputs` の順の `y` から、送るメッセージを組み立てる |
| `policy::step(app)` | 上の 3 つと送信。入力が揃わないか、出力に数値でない値があれば 0 を送る |

Microduck のアプリは、`/microduck/odom`（duck_bridge のオドメトリ）や `/microduck/goal` を読み、`/microduck/cmd_vel`、`/microduck/cmd_head`、`/microduck/cmd_mouth` に送ります。速度の制限と指令切れの停止は duck_bridge が受け持ちます（vx ±0.4 m/s、vy ±0.3 m/s、wz ±1.0 rad/s、300 ms）。アプリを作るとき（`--from`）に、manifest.json の SHA-256 と model.onnx、reference.npz を照合し、C のモデルが PyTorch と同じ出力になるか（最大差の表示）を確かめます。ビルドしたノードの `--self-test` は、`model_reference.hpp` の入力で同じ照合を行い、rclcpp の初期化の前に終わります。実装は [duck_app_io.py](../../../../sdk/policy/duck_app_io.py) と [signal_io.py](../../../../sdk/policy/signal_io.py) にあります。

## rclcpp ノードと機体用の実装

| 実行先 | 入力 | 出力 |
|---|---|---|
| Microduck SIL、Yocto（以前の形式） | robotd の odom.position と yaw | robot.move、/microduck/sdk/state、/microduck/sdk/policy |
| Microduck の io.yaml アプリ（SIM、Yocto、純正 OS） | duck_bridge の /microduck/odom、/microduck/goal | /microduck/cmd_vel、cmd_head、cmd_mouth |
| Microduck 純正 OS | robotd ソケット | robot.move。PC で robot.state を購読 |
| S1 LWRCL SIL | /odom と /rl/goal | /rl/cmd_vel |

[Microduck ノード](../../../../sdk/policy/duck.cpp) は、robotd の状態を 50 Hz で要求します。位置データの読み取りが 200 ms を超えると終了し、終了時には速度ゼロを要求します。速度の上限は、前後 0.20 m/s、左右 0.05 m/s です。低層の制御は、機体側の robotd と既存の歩行モデルが受け持ちます。

[S1 ノード](../../../../sdk/policy/s1_lwrcl/main.cpp) は `nav_msgs/msg/Odometry` と `geometry_msgs/msg/Point` を購読し、50 ms ごとに `geometry_msgs/msg/Twist` を配信します。速度の上限は各軸 0.08 m/s で、位置が 200 ms 更新されなければゼロを送ります。SIM と Android で同じ LWRCL ノードを使います。

```cpp
auto node = std::make_shared<rclcpp::Node>("goal_reader");
auto sub = node->create_subscription<geometry_msgs::msg::Twist>(
    "/rl/cmd_vel", 1, [](geometry_msgs::msg::Twist::SharedPtr v) {
        std::cout << v->linear.x << " " << v->linear.y << std::endl;
    });
rclcpp::spin(node);
```

上のコードは、初期化を済ませたあとの S1 の購読部分です。独自のノードを作るときは、`sdk/policy/s1_lwrcl` の CMake と main.cpp を見てください。リンクするのは `RobotSDK::lwrcl` とメッセージライブラリです。生成物は編集しても次のビルドで置き換わってしまうので、アプリ固有の計算は実験直下の control.hpp に書きます。

## 実験と再現性

`sdk/learn` は、Microduck の実験を `workspace/microduck/results/training` に、S1 の実験を `workspace/s1/results/training` に分けて置きます。その下の実験名が同じでも、重みは共有しません。試験をやり直すときは、シードだけでなく、物理エンジン、歩行モデル、実行周期、推論方式も記録してください。

| ファイル | 確認すること |
|---|---|
| manifest.json、metrics.jsonl | 学習方式、乱数、世代ごとの評価 |
| policy.npy、weights.hpp | 係数と C++ 用の表現 |
| control.hpp | アプリ側の変更。学習済みの既存実験には learn init で追加可能 |
| verified.json | SIL に成功したときの入力と生成プロジェクトの SHA-256 |
| deployed.json または deployment.json | 配布先と実行ファイルの照合用 |

`build` を実行し直すと、それまでの検証結果は無効になります。配布の前に、もう一度 `sil` を実行してください。実機用のビルドだけを試したいときは、`cross` が使えます。実験の成果物は、PC の所有者が保護してください。ハッシュの比較は、誤った版を配布しないための照合です。

## SIM の LWRCL ノードと時計

SDK が使用する LWRCL の use_sim_time は絶対名 /clock を購読します。SDK の [時刻接続用ヘッダー](../../../../sdk/robot/sim_clock.hpp) は、同じ ROS_TIME の時刻上書き機能を使い、/sim 名前空間内の相対名 clock だけを購読します。use_sim_time の二重指定は避けてください。独自の SIL ノードでは次のように購読を保持します。

```cpp
#include <sim_clock.hpp>

auto node = std::make_shared<rclcpp::Node>("controller", "/sim");
auto source = robot::follow_sim_clock(node);
auto timer = node->create_timer(std::chrono::milliseconds(50), [node] {
    const auto elapsed_ns = node->now().nanoseconds();
    // SIM 内の時間で計算する
});
rclcpp::spin(node);
```

最初の受信まで時刻は 0 です。create_timer は時計が進んだときに実行されます。create_wall_timer は実時間で動きます。時計を配信する物理計算そのものや通信の監視には実時間を使い、時計の受信待ちで物理計算が停止するのを防ぎます。S1 は物理ステップの完了後に、Microduck はボディのシミュレーション時刻から rosgraph_msgs/msg/Clock を配信します。

S1 の標準入出力で `s1 sim drive01` を実行した後、desktop で `/sdk/tests/sim-clock.sh drive01` を実行すると、一時停止と再開を検証できます。独立した ROS ドメインで、時刻を 50、50、99、100 ms と送ったときの累計指令数が 1、1、1、2 になることを確かめます。
