# 06　S1 の ROS 2 トピック

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 01　対象の機体を識別する

ROS 2 は既定ドメインを使います。実機の名前空間は `/s1_シリアル番号`、SIM は `/sim` です。以下の表は名前空間からの相対名で表します。開発コンテナの端末で、まず実際の完全名を確認してください。

```bash
s1 id
s1 node list
s1 topic list -t
```

下の例では `s1 id` が選択済みの機体シリアル番号を返すことを前提にしています。複数台ある場合は `s1 select シリアル番号` で選びます。

```bash
ns="/s1_$(s1 id)"
s1 topic info "$ns/imu" --verbose
s1 topic echo "$ns/sdk/wheels" --once
s1 topic echo "$ns/battery" --once
```

`topic list` は購読だけの名前も表示します。`info` は配信者、購読者と型を確認する操作です。`echo --once` は実際のデータを 1 件待ちます。受信を中断するには Ctrl+C を押します。

## 02　機体の各ノードが配信するデータ

| 相対名 | ROS 2 の型 | 内容 |
|---|---|---|
| `camera/image_color` | foxglove_msgs/msg/CompressedVideo | s1_camera が購読中に 1280 × 720、30 Hz 設定で配信。format は h264。Annex B 形式で 1 メッセージに 1 フレームを格納し、各 IDR の前に SPS と PPS を付けます |
| `camera/image_raw` | sensor_msgs/msg/Image | 機体内アプリ用の NV12 原画像。1280 × 720、1 枚 1,382,400 バイト。機体内では Zenoh SHM を使い、PC から購読すると Wi-Fi 帯域を大きく消費します |
| `sdk/raw` | std_msgs/msg/String | s1_hw が取得した温度、CPU、無線などの JSON |
| `sdk/system` | std_msgs/msg/String | s1_hw の CPU・メモリ・ネットワーク統計。約 1 Hz |
| `sdk/services` | std_msgs/msg/String | s1_hw が参照できる純正サービスの状態。約 1 Hz |
| `sdk/inputs` | std_msgs/msg/String | s1_hw が読み取れるキーとヘッドセット状態。取得できない場合は理由を含む |
| `audio` | std_msgs/msg/Int16MultiArray | s1_mic が購読中に配信。48 kHz、符号付き 16 bit、左右交互、各 480 サンプル |
| `sdk/wheels` | sensor_msgs/msg/JointState | 左前、右前、左後、右後の角度 rad と角速度 rad/s |
| `joint_states` | sensor_msgs/msg/JointState | sdk/wheels と同じ関節名・値。表示用 |
| `sdk/chassis_flags` | std_msgs/msg/UInt32 | 車体の状態ビット列 |
| `battery` | sensor_msgs/msg/BatteryState | 電圧 V、電流 A、温度 ℃、残量 0～1 |
| `imu` | sensor_msgs/msg/Imu | 姿勢四元数、角速度 rad/s、加速度 m/s² |
| `odom` | nav_msgs/msg/Odometry | 平面位置 m、姿勢、並進速度 m/s、角速度 rad/s |
| `tf` | tf2_msgs/msg/TFMessage | 機体固有の odom から base_link への変換 |
| `sdk/ack` | std_msgs/msg/String | 処理した指令に応じて返す JSON。常時配信ではありません |

画像と音声は購読すると取得が始まります。周囲のプライバシーに注意し、信頼できるネットワークで使用してください。

残りの車輪・電池・姿勢・応答は s1_telemetry が担当します。[センサー処理](../../../../../sdk/robot/s1/onboard/sensors.hpp) は 151 バイトの通知を処理し、車輪角を連続化します。電圧が 0 または残量が 100% を超えるときは電池メッセージを省きます。姿勢などの浮動小数点値に非有限値があると、IMU、オドメトリ、TF の配信を見送ります。全トピックが必ず同数になるわけではありません。

四輪が浮いている試験で車輪角から求めた仮想距離と、床上の実際の移動距離は区別してください。機体のヘッダー時刻と PC の記録時刻は別の時計です。

## 03　機体の s1_telemetry が購読する指令

**指令は実機を動かすおそれがあります。** 通信確認には上の受信例を使ってください。往復動作は四輪を浮かせ、機体を固定して [09 の手順](../../User/RoboMaster-S1/09-shuttle.md) で確認します。

| 相対名 | ROS 2 の型 | 解釈 |
|---|---|---|
| `cmd_vel` | geometry_msgs/msg/Twist | 車体前方と左方の速度、鉛直軸回りの角速度 |
| `sdk/cmd_wheels` | std_msgs/msg/Float64MultiArray | 四輪の角速度 rad/s |
| `leds/color` | std_msgs/msg/ColorRGBA | 各色 0～1。LED の送信成否は sdk/ack で確認 |

[指令処理](../../../../../sdk/robot/s1/onboard/controls.hpp) で処理した車輪指令は `sdk/ack` の `applied`、LED は `led_status` を確認します。受信件数と送信件数が常に一致する保証はありません。推論アプリが配信する `rl/cmd_vel` と車体が購読する `cmd_vel` は別のトピックです。

## 04　追加アプリと SIM の違い

- 挨拶アプリは `sdk/raw` を受け、`user/hello` を配信します。診断に対応したアプリは [diagnostics](../../User/diagnostics.md) を配信します。
- 目標追従では `odom` と `rl/goal` を使い、結果を `rl/cmd_vel` に出します。実機での単発試験と常駐実行は [配布と観測](../../User/RoboMaster-S1/07-deploy.md) を参照してください。
- SIM の `/sim/clock`、`/sim/sdk/watchdog` などは機体の標準トピックに含まれません。Lichtblick の表示候補や MCAP の記録対象に名前があっても、配信元がなければ値は届きません。
