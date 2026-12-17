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
| `camera/image_raw` | sensor_msgs/msg/Image | 機体内アプリ用の NV12 原画像。1280 × 720、1 枚 1,382,400 バイト。機体内では Zenoh SHM を使い、PC から購読すると Wi-Fi 帯域を大きく消費します。レンズの歪みは残したままで、`s1 calib on` で補正されるのは `camera/image_color` だけです |
| `sdk/raw` | std_msgs/msg/String | s1_hw が取得した温度、CPU、無線などの JSON |
| `sdk/system` | std_msgs/msg/String | s1_hw の CPU・メモリ・ネットワーク統計。約 1 Hz |
| `sdk/services` | std_msgs/msg/String | s1_hw が参照できる純正サービスの状態。約 1 Hz |
| `sdk/inputs` | std_msgs/msg/String | s1_hw が読み取れるキーとヘッドセット状態。取得できない場合は理由を含む |
| `audio` | std_msgs/msg/Int16MultiArray | s1_mic が購読中に配信。48 kHz、符号付き 16 bit、左右交互、各 480 サンプル |
| `sdk/wheels` | sensor_msgs/msg/JointState | 左前、右前、左後、右後の角度 rad と角速度 rad/s |
| `joint_states` | sensor_msgs/msg/JointState | 6 関節。先頭の 4 要素は sdk/wheels と同じ値、続いて `gimbal_joint`（左右）と `blaster_joint`（上下）。[角度と速度の定義](#ジンバルの角度) |
| `sdk/chassis_flags` | std_msgs/msg/UInt32 | 車体の状態ビット列 |
| `battery` | sensor_msgs/msg/BatteryState | 電圧 V、電流 A、温度 ℃、残量 0～1 |
| `imu` | sensor_msgs/msg/Imu | 姿勢四元数、角速度 rad/s、加速度 m/s² |
| `odom` | nav_msgs/msg/Odometry | 平面位置 m、姿勢、並進速度 m/s、角速度 rad/s |
| `tf` | tf2_msgs/msg/TFMessage | 機体固有の odom から base_link への変換 |
| `sdk/ack` | std_msgs/msg/String | 処理した指令に応じて返す JSON。常時配信ではありません |

`s1_telemetry` は車体の 151 バイトの通知を約 50 Hz で受け、購読者のいるトピックを配信します。車輪だけが必要なときは `sdk/wheels` を購読します。`imu`、`odom`、`tf` の購読者がいないときは姿勢の四元数を計算しません。

実機の `sdk/wheels`、`joint_states`、`imu`、`odom`、`tf` は [機体側の CDR エンコーダー](../../../../sdk/robot/s1/onboard/telemetry_cdr.hpp) を使います。各メッセージを送信用バッファへ 1 回の走査で書き込み、共分散と関節の数値配列は連続した領域ごとにまとめて格納します。CDR の境界位置は 4 バイトのヘッダー直後を起点に計算します。

以下は通信経路を USB RNDIS に固定した負荷測定の参考値です。通常の Wi-Fi 配布・観測手順に USB 接続は不要です。Wi-Fi での実機推論の測定条件は [技術資料 12 の第 7 節](12-s1-deployment.md) にあります。受信周波数は約 23 秒の記録から、CPU 使用率はそのうち 15 秒間の `s1_telemetry` 全スレッドの CPU 時間から求めています。1 コアを 100% とし、別プロセスの映像・音声処理は含みません。

| 購読範囲 | 車輪の受信周波数 | s1_telemetry の CPU 使用率 |
|---|---:|---:|
| 車輪のみ | 49.78 Hz | 4.1% |
| 車輪・関節・IMU・オドメトリ・TF・車体状態・電池・機体情報 | 49.78 Hz | 11.1% |
| 上記と H.264 映像・音声 | 49.71 Hz | 11.3% |

映像と音声を同時に受ける条件で、映像は 30.04 フレーム/秒、音声は毎秒 100 メッセージです。走行中や Wi-Fi 接続時の値は機体の負荷や通信状況によって異なります。

画像と音声は購読すると取得が始まります。周囲のプライバシーに注意し、信頼できるネットワークで使用してください。

残りの車輪・電池・姿勢・応答は s1_telemetry が担当します。[センサー処理](../../../../sdk/robot/s1/onboard/sensors.hpp) は 151 バイトの通知を処理し、車輪角を連続化します。電圧が 0 または残量が 100% を超えるときは電池メッセージを省きます。姿勢などの浮動小数点値に非有限値があると、IMU、オドメトリ、TF の配信を見送ります。全トピックが必ず同数になるわけではありません。

### ジンバルの角度

`joint_states` の 5 番目の `gimbal_joint` と 6 番目の `blaster_joint` は、機体の通知に含まれる車体基準のジンバル角から求めます。実機と SIM で同じ処理です。向きは URDF に合わせ、`gimbal_joint` は左、`blaster_joint` は砲身が下がる側が正です。

| 項目 | 内容 |
|---|---|
| 角度 | 分解能 0.1° の値を rad に換算 |
| 角速度 | 機体から取得した測定値ではなく計算値です。この SDK が使う純正の通知には角度しか含まれないため、最大 100 ms（50 Hz で 5 周期）前の角度との差から計算。分解能は 1 deg/s で、実際の動きより約 50 ms 遅れます。受信が 100 ms を超えて途切れると 0 から計算し直します |
| 有効性 | 車輪もジンバルも、有効か無効かを示す項目はありません。純正のバスが再起動した直後などに片方の値だけが 0 で届いた場合は、そのまま配信します |

**実機での符号とゼロ点は未確認です。** 並びと向きは DJI の公開 SDK の定義から決めました。角度を制御に使う前に、[ジンバルを動かす](#ジンバルを動かす) の手順で少しだけ動かし、値の増減が上の向きと合うことを確認してください。

四輪が浮いている試験で車輪角から求めた仮想距離と、床上の実際の移動距離は区別してください。機体のヘッダー時刻と PC の記録時刻は別の時計です。

## 03　機体の s1_telemetry が購読する指令

**指令は実機を動かすおそれがあります。** 通信確認には上の受信例を使ってください。往復動作は四輪を浮かせ、機体を固定して [09 の手順](../../User/RoboMaster-S1/09-shuttle.md) で確認します。

| 相対名 | ROS 2 の型 | 解釈 |
|---|---|---|
| `cmd_vel` | geometry_msgs/msg/Twist | 車体前方と左方の速度、鉛直軸回りの角速度 |
| `sdk/cmd_wheels` | std_msgs/msg/Float64MultiArray | 四輪の角速度 rad/s |
| `cmd_gimbal` | robomaster_msgs/msg/GimbalCommand | ジンバルの角速度 rad/s。`yaw_speed` は左、`pitch_speed` は砲身が下がる側が正 |
| `leds/color` | std_msgs/msg/ColorRGBA | 各色 0～1。LED の送信成否は sdk/ack で確認 |

[指令処理](../../../../sdk/robot/s1/onboard/controls.hpp) で処理した車輪とジンバルの指令は `sdk/ack` の `applied`、LED は `led_status` を確認します。受信件数と送信件数が常に一致する保証はありません。推論アプリが配信する `rl/cmd_vel` と車体が購読する `cmd_vel` は別のトピックです。

車輪とジンバルの指令は、ベンチ試験で走行が許可されている間だけ受け付けます。許可がないときは何も送らず、`{"applied":false,"error":"bench session required"}` を返します。

### ジンバルを動かす

**`cmd_gimbal` は、まだ実機の S1 で動かしていません。** 向きと速度の単位は DJI の公開 SDK の定義から決めています。

| 項目 | 動作 |
|---|---|
| 速度の上限 | 各軸 180 deg/s（約 3.14 rad/s）。超えた場合は、二つの軸の比を保って縮めます |
| 停止 | 両方が 0、または NaN などの非有限値を受け取ったとき。指令が 300 ms 途切れたとき。走行の許可が切れたとき |
| 動作モード | 許可中に最初の 0 以外の指令を受けたときだけ、車体とジンバルが独立して動くモードに切り替えます。停止の指令では切り替えません |
| 車輪への影響 | 別のスレッドで処理するため、車輪の指令や停止を待たせません |
| 応答 | ジンバルの速度指令に機体は応答を返しません。`sdk/ack` の `applied` が `true` でも、送信できたことしか分かりません。動いたことは `joint_states` で確認します |

#### SIM で試す

先に SIM で向きと動く量を確かめます。端末 A で `s1 lichtblick sim` を起動し、端末 B で次を実行します。

```bash
s1 ros2 topic pub -r 20 -t 40 /sim/cmd_gimbal robomaster_msgs/msg/GimbalCommand \
  '{yaw_speed: 0.2}'
s1 ros2 topic echo /sim/joint_states --once
```

20 Hz で 2 秒間送るので、`gimbal_joint` が約 0.45 rad 増え、砲身とカメラが左を向きます。送信が終わっても、300 ms の停止時間までは動きます。上下を試すには `yaw_speed` を `pitch_speed` に替えます。正の値で砲身が下がり、`blaster_joint` が増えます。

#### 実機で試す

`s1 topic` は確認専用で、指令を送れません。実機では、[io.yaml で `gimbal` を選んだアプリ](../../User/signals.md) を `s1 bench` で実行し、アプリから送ります。指令は 300 ms より短い間隔で送り続けてください。初めて試すときは、次の順に進めます。

1. 四輪を浮かせて機体を固定し、ジンバルの周りから手とケーブルを離します。
2. 0.2 rad/s 程度の低速で、左右と上下を 1 軸ずつ短く動かします。
3. `joint_states` の `gimbal_joint` と `blaster_joint` が、指令と同じ符号に変わることを確認します。目で見た向きも確かめ、違っていればすぐに止めます。
4. 送信を止め、ジンバルが止まることを確認してから、速度を上げます。

発射機構を動かす指令は、実機のトピックにはありません。

## 04　追加アプリと SIM の違い

- 挨拶アプリは `sdk/raw` を受け、`user/hello` を配信します。診断に対応したアプリは [diagnostics](../../User/diagnostics.md) を配信します。
- 目標追従では `odom` と `rl/goal` を使い、結果を `rl/cmd_vel` に出します。実機での単発試験と常駐実行は [配布と観測](../../User/RoboMaster-S1/07-deploy.md) を参照してください。
- Lichtblick の表示候補や MCAP の記録対象に名前があっても、配信元がなければ値は届きません。

### SIM と実機で共通のトピック

SIM は、カメラを除き、実機の配信プログラム（`sdk/robot/s1/onboard`）を同じソースから PC 用にビルドして動かします。機体のバスの代わりに MuJoCo の値を渡すので、次のトピックは名前空間を除いた名前、型、QoS、周期、単位、JSON の項目、指令の上限と応答が同じです。アプリ、記録、Lichtblick の配置を共用できます。

| 相対名 | SIM の値 |
|---|---|
| `camera/image_color` | H.264、Annex B、1 メッセージ 1 フレーム、各 IDR の前に SPS と PPS。既定は実機の設定と同じ 1280 × 720、30 Hz、2.4 Mbit/s、Baseline で、IDR は 30 フレームごと |
| `camera/image_raw` | NV12。既定は実機と同じ 1280 × 720、1 枚 1,382,400 バイト。購読中だけ配信。画像の大きさは `width`、`height`、`step` から読み取ってください |
| `sdk/wheels`、`joint_states`、`imu`、`odom`、`tf`、`battery`、`sdk/chassis_flags` | 50 Hz。MuJoCo の値を機体の通知と同じ 151 バイトに詰め、実機と同じ変換で配信します。電池は簡易モデル。`imu` と `odom` の共分散は実機と同じくすべて 0（未設定）です |
| `audio` | 約 100 Hz。四輪の回転数に応じたモーター音、`cmd_sound` の音、小さな雑音を合成します |
| `sdk/raw`、`sdk/system` | CPU、メモリ、起動時間は PC の値。`wlan0` の通信量は PC の既定の経路にあるインターフェースの値。温度（45 ℃）、無線の強さ、シリアル通信は固定値です |
| `sdk/services` | Launcher の起動後を想定した固定値。`dji_camera`、`dji_vision`、`dji_hdvt_cls` が停止、ほかは動作中です |
| `sdk/inputs` | キーは常に押されていない状態、ヘッドセットは未接続の状態 |
| `sdk/ack` | 実機と同じ応答。SIM だけにある指令の結果は `sim/ack` に分けています |
| `cmd_vel`、`sdk/cmd_wheels`、`cmd_gimbal`、`leds/color` | 実機と同じ上限、停止の条件、途切れたときの停止時間です。SIM には守る対象の実機がないため、走行は常に許可されています |

SIM の `camera/image_raw` には、選択中の機体のキャリブレーション結果（K、D）でレンズの歪みを付けます。広い画角で描画した画像を plumb_bob モデルで歪ませたものです。H.264 の映像は、その画像を実機用の補正（`rectify.hpp`）と同じ写像で戻してから符号化します。測定値がなければ、どちらも歪みなしです。切り替え方は [カメラの校正](../../User/RoboMaster-S1/01-drive.md) の ⑤ を見てください。

描画の負荷を下げるには、SIM を起動する端末で `export S1_SIM_CAMERA=640x360@10` のように大きさとフレームレートを指定します。幅と高さは偶数、フレームレートは 1～50 です。ライブの SIM は、物理計算とは別のスレッドで、指定したフレームレートの等間隔で描画します。`s1 sim` の自動試験では、結果が毎回同じになるよう、50 Hz の物理計算に合わせて画像を取り出します。

`frame_id` は、実機も SIM も名前空間が前に付きます。実機は `s1_シリアル番号/base_link`、SIM は `sim/base_link` です。共用するアプリでは名前を固定せず、受信したメッセージの `frame_id` を使ってください。接頭辞のない以前の SIM の記録も、Lichtblick でそのまま表示できます。

### 一方にしかないトピック

| 対象 | 相対名 |
|---|---|
| 実機のみ | なし |
| SIM のみ（映像） | `camera/image_decoded`（BGR8。購読中だけ復号）、`camera/image_color/ffmpeg`、`camera/image_h264` |
| SIM のみ（計測・表示） | `clock`、`tf_static`、`markers`、`connected`、`state`、`diagnostics`、`hit`、`sim/state`（シミュレーションの生値とカメラの設定。10 Hz の JSON）、`sim/ack`、`sdk/watchdog`、`sdk/wheel_speeds`、`sdk/encoders`、`sdk/buttons`、`sdk/chassis`、`sdk/contact`、`sdk/impulse`、`sdk/ir_hit`、`sdk/display` |
| SIM のみ（指令） | `cmd_wheels`（WheelSpeeds、周速 m/s）、`leds/effect`、`cmd_sound`、`blaster_led`、`blaster/fire_ir`、`blaster/fire_gel` |

画素を使う推論では、両方にある `camera/image_raw` を選ぶと同じ前処理を使えます。

`sim/state` の `camera` は、`camera/image_raw` に付けているレンズの設定です。`d` は `camera/image_raw` の歪み係数で、補正済みの `camera/image_color` には当てはまりません。歪みを付けていないときは `null` です。

### SIM で再現していないこと

- センサーの雑音、取付誤差、通信の遅れや欠落
- 温度、無線の強さ、純正サービス、キー操作の変化
- 実機のマイクで聞こえる実際の音
- H.264 のエンコーダーの違い。実機は機体のハードウェア、SIM は libx264 で、設定は同じでも画質とデータ量は一致しません
- ジンバルのモーターの特性と、機体のファームウェアがかける制限

実機と SIM が一致していることは、`s1 ros2 test` が実機のソースと照らして確認します。実機側のトピック、型、QoS、JSON の項目を変えると、SIM が追従していない場合に失敗します。
