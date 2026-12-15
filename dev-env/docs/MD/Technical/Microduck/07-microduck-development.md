# 07　Microduck 開発実習｜状態からモデル出力を追う

## 01　robotd の経路で基準記録を作る

```mermaid
flowchart LR
 A[MuJoCo または機体] <-->|関節と IMU| B[robotd]
 B <-->|Unix socket| C[状態購読クライアント]
 B --> D[観測生成と ONNX 推論]
 D -->|関節目標| B
 C --> E[ROS 2 ブリッジ]
 E --> F[Lichtblick と MCAP]
```

```bash
./dev-env/scripts/run-dev robotd --vx 0.2 --steps 800
```

このコマンドは PC 上の SIL です。実機の UART は robotd が所有します。外部のプログラムは /run/robotd.sock の robot.subscribe から robot.state を受け取ります。C++ の Client::state() と通知の対応を左膝で確認する場合、サーボ ID 23 は joints[3] です。ID を配列の添字として使わないでください。

| ROS 2 出力 | 調べるもの | 解釈 |
|---|---|---|
| /microduck/robot_state | 関節目標、指令、制御周期 | SIL 電流は近似値 |
| /microduck/joint_states | name と position、velocity | rad と rad/s。空配列は欠測 |
| /microduck/imu | 姿勢と角速度 | 加速度の共分散先頭 −1 は未提供 |
| /microduck/base_pose | オドメトリと姿勢 | IMU 欠測時は yaw のみ |
| /microduck/sim/ground_truth | MuJoCo の姿勢と位置 | SIL 限定。取得時差を考慮 |

[robotd 通信仕様と関節一覧](03-robotd-internals.md) ｜ [自作 ONNX を使う手順](08-microduck-robotd-workflow.md)

## 02　推論処理を変更する

モデルを交換する前に、同梱モデルで同じ目標速度と実行ステップ数の結果を残します。学習側の観測順と正規化、関節ごとの基準角を記録し、入力を固定した比較から始めます。

| 境界 | 確認箇所 | 異常時の候補 |
|---|---|---|
| 学習 → ONNX | 入力形状、履歴、軸順 | 正規化の二重適用、隠れ状態の初期化 |
| ONNX → 目標 | policy_action と motor_targets_rad | スケール、遅延、関節順 |
| 目標 → 実測 | 同じ軸の目標角と現在角 | 追従遅れ、飽和、欠測 |
| 姿勢 → 移動量 | base_pose と ground_truth | 起点、座標系、取得時差 |

Python のポリシー評価経路では /microduck/policy_step の policy_sha256 と command_body_twist も確認します。robotd SIL と Python 評価では初期姿勢と制御処理が異なります。まず同じ実行経路の変更前後で比較してください。

### LWRCL で独自ノードを開発する場合

```bash
./sdk/microduck nodes sil --steps 200
./sdk/microduck nodes sil --steps 200 --model /workspace/artifacts/walk.onnx
./sdk/microduck nodes build --target yocto
```

2 行目は準備した ONNX を dev-env/artifacts/walk.onnx に置いた場合です。最初はモデルなしで状態取得と記録を確認し、次にモデルの入力と出力を検証します。独自ノードの JSONL は ROS 2 の MCAP と形式が異なります。コマンドの連番と時刻で突き合わせます。

機体の校正、独立した異常監視、起立と着座は別の検証項目です。実機バスの所有者を一つに限定し、[LWRCL 実装手順](09-microduck-lwrcl-workflow.md) の B5 に沿って進めます。
