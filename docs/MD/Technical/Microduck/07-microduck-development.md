# 07　機体状態と歩行モデルの出力

## 01　robotd の経路で基準記録を作る

```mermaid
flowchart TD
  A["MuJoCo または機体"] <-->|"関節と IMU"| B["robotd"]
  B <-->|"Unix socket"| C["duck_bridge"]
  B --> D["観測生成と ONNX 推論"]
  D -->|"関節目標"| B
  C -->|"Zenoh"| F["Lichtblick と MCAP"]
  G["ROS 2 ノード"] -->|"microduck/cmd_vel"| C
```

```bash
./dev-env/scripts/run-dev robotd --vx 0.2 --steps 800
```

このコマンドは PC 上の SIL を起動します。実機では UART を robotd が所有しているので、外部のプログラムは /run/robotd.sock の robot.subscribe で購読し、robot.state を受け取ります。C++ の Client::state() と通知の対応を左膝で確かめる場合、サーボ ID 23 に当たるのは joints[3] です。ID をそのまま配列の添字として使わないでください。

| ROS 2 出力 | 調べるもの | 解釈 |
|---|---|---|
| /microduck/robot_state | 関節目標、指令、制御周期 | SIL 電流は近似値 |
| /microduck/joint_states | name と position、velocity、effort | rad、rad/s、電流 A。空配列は欠測 |
| /microduck/joint_targets | robotd の目標関節角 | 推論出力を角度にしたもの |
| /microduck/imu | 姿勢と角速度 | 加速度の共分散先頭 −1 は未提供 |
| /microduck/base_pose、/microduck/odom | オドメトリと姿勢 | IMU 欠測時は yaw のみ。odom の twist は差分 |
| /microduck/status | policy、limited_by、loop_hz、missed | 指令が効かないときは limited_by と motion_blocked を見る |
| /sim/microduck/ground_truth | MuJoCo の姿勢と位置 | SIL 限定。取得時差を考慮 |

ROS 2 ノードから歩かせるときは `microduck/cmd_vel` に Twist を送ります。duck_bridge は値をそのまま robotd へ渡し、300 ms 途絶えると速度 0 を送ります。SIL では 0.15 m/s 以下の前進指令ではほとんど進まず、0.20 m/s で歩きます。全トピックは [03 の 06 節](03-robotd-internals.md#06duck_bridge-のトピック)、安全規則は [03 の 07 節](03-robotd-internals.md#07duck_bridge-の安全規則) にあります。

[robotd 通信仕様と関節一覧](03-robotd-internals.md) ｜ [自作 ONNX を使う手順](08-microduck-robotd-workflow.md)

## 02　推論処理を変更する

モデルを交換する前に、同梱モデルを使い、同じ目標速度と実行ステップ数で結果を残しておきます。学習側の観測順と正規化、関節ごとの基準角も記録し、入力を固定した比較から始めます。

| 境界 | 確認箇所 | 異常時の候補 |
|---|---|---|
| 学習 → ONNX | 入力形状、履歴、軸順 | 正規化の二重適用、隠れ状態の初期化 |
| ONNX → 目標 | policy_action と motor_targets_rad | スケール、遅延、関節順 |
| 目標 → 実測 | 同じ軸の目標角と現在角 | 追従遅れ、飽和、欠測 |
| 姿勢 → 移動量 | base_pose と ground_truth | 起点、座標系、取得時差 |

Python のポリシー評価経路を使う場合は、/microduck/policy_step の policy_sha256 と command_body_twist も見ます。robotd SIL と Python 評価では初期姿勢と制御処理が違うので、最初は同じ実行経路の中で、変更前と変更後を比べてください。

### LWRCL で独自ノードを開発する場合

`duck nodes` は以前の SDK のコマンド（[sdk/duck](../../../../sdk/duck) の `LEGACY`）です。既存の作業のために残してあり、実行すると「今の形式は `duck project new APP --from TRAINING` と `duck sim APP` です」というメモを表示してから動きます。新しく作るアプリは、[05](05-microduck-control-workflows.md) の方式 C（[io.yaml から作るアプリ](06-microduck-app.md)）を使ってください。関節を直接制御する試験だけは、今もこのコマンドで行います。

```bash
duck nodes sil --steps 200
duck nodes sil --steps 200 --model /robo-dev-env/dev-env/artifacts/walk.onnx
duck nodes build --target yocto
```

2 行目は、準備した ONNX を dev-env/artifacts/walk.onnx に置いた場合のコマンドです。最初はモデルを指定せずに状態の取得と記録ができることを確かめ、そのあとでモデルの入力と出力を検証します。独自ノードが書く JSONL は ROS 2 の MCAP とは形式が違うので、両者はコマンドの連番と時刻で突き合わせます。

機体の校正、独立した異常監視、起立と着座は、これとは別に検証する項目です。実機のバスを所有するプロセスは一つだけにし、[LWRCL 実装手順](09-microduck-lwrcl-workflow.md) の B5 に沿って進めます。
