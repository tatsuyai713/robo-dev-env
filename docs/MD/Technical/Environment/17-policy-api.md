# 17　共通の推論 API と LWRCL

## io.yaml から生成するアプリ（S1 と Microduck）

```mermaid
flowchart LR
 A[MuJoCo / Isaac Lab] --> W[PyTorch]
 W --> O[model.onnx]
 O --> C[onnx2c]
 C --> F[model::forward]
 I[io.yaml] --> P[policy::observe]
 P --> F
 F --> M[policy::command]
 M --> D[Microduck duck_bridge]
 M --> S[S1 推論トピック]
```

機種別に学習した PyTorch モデルの推論処理を ONNX に書き出し、onnx2c で C に変換します。生成される `policy.hpp` の契約は両機種で共通です。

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
| Microduck の io.yaml アプリ（SIM、Yocto、純正 OS） | duck_bridge の /microduck/odom、/microduck/goal | /microduck/cmd_vel、cmd_head、cmd_mouth |
| Microduck 純正 OS | robotd ソケット | robot.move。PC で robot.state を購読 |
| S1 LWRCL SIL | /odom と /rl/goal | /rl/cmd_vel |

S1 の目標追従例では `/rl/cmd_vel` に推論結果を配信します。実機が購読する車体指令 `/cmd_vel` とは別のトピックです。

```cpp
auto node = std::make_shared<rclcpp::Node>("goal_reader");
auto sub = node->create_subscription<geometry_msgs::msg::Twist>(
    "/rl/cmd_vel", 1, [](geometry_msgs::msg::Twist::SharedPtr v) {
        std::cout << v->linear.x << " " << v->linear.y << std::endl;
    });
rclcpp::spin(node);
```

上のコードは初期化後の S1 の購読例です。アプリ固有の処理は生成ファイルの指定された編集区画に記述します。

## 実験と再現性

各学習結果は `workspace/機種名/results/training/学習名/` に保存されます。機種名は `microduck` または `s1` です。両機種の [Isaac 学習と評価](../Isaac-PPO.md) では物理エンジン、乱数、並列数、制御周期を併せて確認します。

| ファイル | 確認すること |
|---|---|
| manifest.json、metrics.jsonl | 学習条件、評価、成果物のハッシュと学習経過 |
| io.yaml、model.py、train.py | 入出力、前処理、ネットワークと学習手順 |
| model.onnx、reference.npz | 推論モデルと PyTorch の参照入出力 |
| アプリ側の model.c、model.hpp | ターゲット用にビルドする推論コード |

`s1 results 学習名 --compare 別の学習名` は、独立評価の条件が一致した結果を比較します。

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
