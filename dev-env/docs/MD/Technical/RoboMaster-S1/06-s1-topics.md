# 06　S1 ROS 2 トピックと API リファレンス

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

## 01　状態を受信する

表の名前はルート名前空間での例です。型は package/型名 と略記します。CLI で指定する正式名は package/msg/型名 です。配信元は PC 上の robomaster_driver です。実機の元データは Wi-Fi を通って届きます。

| 購読するトピック | 型 | 値と注意点 |
|---|---|---|
| /odom | nav_msgs/Odometry | pose の位置 m、姿勢は四元数、twist は速度 |
| /imu | sensor_msgs/Imu | 角速度 rad/s、加速度 m/s²、姿勢。変換後の値 |
| /battery | sensor_msgs/BatteryState | 電圧 V、電流 A、温度 ℃、残量 0～1 |
| /joint_states、/joint_states_p | sensor_msgs/JointState | URDF の関節名。メッセージごとに name を参照 |
| /sdk/wheels | sensor_msgs/JointState | 左前、右前、左後、右後。位置 rad、速度 rad/s |
| /sdk/wheel_speeds | robomaster_msgs/WheelSpeeds | 各輪の周速度 m/s |
| /state、/sdk/chassis | robomaster_msgs/ChassisStatus | 姿勢や車体状態のフラグ |
| /sdk/chassis_flags | std_msgs/UInt32 | 車体ステータスの元ビット列 |
| /sdk/buttons | sensor_msgs/Joy | 入力状態。axes と buttons を別に扱う |
| /sdk/raw、/sdk/encoders | std_msgs/String | JSON。計測の原値やカウントを確認する |
| /connected | std_msgs/Bool | 接続状態。depth 1、transient local |
| /tf、/tf_static | tf2_msgs/TFMessage | 動的な姿勢と固定リンクの変換 |
| /sim/markers | visualization_msgs/MarkerArray | SIM の表示用マーカー |

車輪の角度には周回による折り返しがあります。連続点ごとに角度差を ±π に折り返し、長時間の変位はその差を累積します。欠測区間で半回転を超え得る場合は推定を中断します。/joint_states の配列順と /sdk/wheels の配列順を混同しないでください。

## 02　指令と応答を対応させる

ユーザーノードが次のトピックへ配信し、ブリッジが購読します。指令の購読深さは 1 です。通常の実機セッションで車輪は計算確認に留まります。LED と通知音は実機へ届くため、最初は SIM で確認します。

| 配信先 | 型 | 使用フィールド |
|---|---|---|
| /cmd_vel | geometry_msgs/Twist | linear.x 前方、linear.y 左方 m/s、angular.z 反時計回り rad/s |
| /cmd_wheels | robomaster_msgs/WheelSpeeds | front_left、front_right、rear_left、rear_right は m/s |
| /leds/color | std_msgs/ColorRGBA | r、g、b は 0～1。全体の表示色 |
| /leds/effect | robomaster_msgs/LEDEffect | mask、submask、effect、color |
| /cmd_sound | robomaster_msgs/SpeakerCommand | 対応する通知音。音声ファイル転送は別操作 |
| /cmd_gimbal | robomaster_msgs/GimbalCommand | yaw_speed、pitch_speed は rad/s。5 Hz 以上で配信。ゲートウェイの --gimbal が必要 |
| /blaster_led | robomaster_msgs/BlasterLED | brightness は 0～1 |
| /blaster/fire_ir、/blaster/fire_gel | std_msgs/Empty | 1 件で 1 発。ゲートウェイの --blaster が必要。詳細は [API 第 26 節](07-s1-api.md) |

/cmd_vel と /cmd_wheels は同時に配信しないでください。車体指令では半径 0.05 m、前後・左右の半寸法の和 0.2 m を使用します。並進各軸 0.15 m/s、旋回 0.4 rad/s、各輪 4 rad/s の範囲に比例縮小します。四輪の直接指令も m/s から rad/s へ変換します。全ゼロは停止要求です。

### どこまで届いたかを確認する

```mermaid
flowchart LR
 A[ROS 2 指令] --> B[ブリッジ]
 B --> C[Wi-Fi ゲートウェイ]
 C --> D[機体 API]
 D --> E["/sdk/ack"]
 D --> F[車輪の実測]
 F --> G["/sdk/wheels"]
```

/sdk/ack は std_msgs/String の JSON です。id、op、ok を照合し、車輪応答では wheels.applied と status も確認します。/sdk/display は表示要求の記録です。実際に点灯したかは別に確認します。/sdk/contact と /sdk/impulse は JSON のイベント出力です。/hit は robomaster_msgs/ArmorHit 型で、入力イベントがあるときだけ更新されます。衝撃は type=COLLISION、IR ブラスターの被弾は type=IR です（IR は実機未確認）。IR の生データは /sdk/ir_hit に出ます。

## 03　映像、音声、推論を観測する

| トピック | 型 | 使い方 |
|---|---|---|
| /camera/image_color/ffmpeg | ffmpeg_image_transport_msgs/FFMPEGPacket | H.264 の標準受信経路。width、height、pts、flags、data |
| /camera/image_color | sensor_msgs/Image | デコード済み。画像処理や画面表示に使う |
| /camera/image_h264 | robomaster_msgs/H264Packet | 既存プログラム用の互換出力 |
| /camera/audio_raw | robomaster_msgs/AudioData | マイク取得時の音声。映像とは独立に確認 |
| /vision/bright_region | geometry_msgs/PointStamped | 明領域の正規化座標。左上が原点 |
| /vision/confidence | std_msgs/Float32 | スコア 0 の座標は使わない |
| /vision/inference_us | std_msgs/UInt32 | 推論処理時間 µs |
| /vision/frame_index | std_msgs/UInt32 | 画像処理対象のフレーム番号 |

カメラ対応 Launcher と ros-jazzy-ffmpeg-image-transport を用意します。実機では必要なときだけカメラを要求します。実映像の保存先と共有範囲を確認してください。

```bash
./sdk/s1 lichtblick real --camera 120 --seconds 40
```

圧縮側の encoding は h264;yuv420p;bgr8;bgr8 です。pts は連番です。時間の比較には header.stamp を使います。映像が黒い場合は圧縮パケットの有無、キーフレーム、デコード後の幅と高さ、画面の購読先の順に確認します。

### 強化学習アプリのデータ方向

| トピック | 型 | 配信元 → 購読側 |
|---|---|---|
| /rl/goal | geometry_msgs/Point | SIL または観測ノード → 方策。odom 座標の目標 m |
| /rl/cmd_vel | geometry_msgs/Twist | 方策 → SIL または観測ノード。推論速度 |
| /rl/distance | std_msgs/Float32 | SIL または観測ノード → 記録。残距離 m |
| /user/hello | std_msgs/String | テンプレート → PC の受信試験 |

/rl/cmd_vel は推論値です。車輪の実出力試験では bench が条件を確認して /cmd_vel へ制限後の値を送ります。

## 04　診断と停止の確認

/diagnostics と /sdk/watchdog は diagnostic_msgs/msg/DiagnosticArray です。各 status の name、level、message、values を読みます。values は KeyValue の配列なので添字に依存せず key で参照します。

| キー | 解釈 |
|---|---|
| mode | simulation、preview、bench のいずれか |
| motion_age_ms | 有効な車体更新からの経過時間 |
| command_age_ms | 直近の指令からの経過時間 |
| motion_limit_ms、command_limit_ms | ROS 側の判定値 150 ms、180 ms |
| armed | 指令の期限を監視中か |
| trips、last_trip | 停止要求につながった回数と直近理由 |

車体更新がない場合は waiting_for_motion、古い場合は stale_motion です。bench では古い状態での新規指令を拒否します。指令期限切れは command_timeout です。接続表示には 500 ms の別の判定があり、connected が真でも新しい指令を受け付けられるとは限りません。

```bash
# 同じルーター、ドメインで起動した SIM の別端末で確認
./sdk/s1 ros2 topic echo /sdk/watchdog --once
./sdk/s1 ros2 topic hz /sdk/wheels
./sdk/s1 ros2 topic info /sdk/wheels --verbose
```

| 観測結果 | 次に確認すること |
|---|---|
| /connected が真で watchdog が STALE | motion_age_ms、車体データの妥当性 |
| /rl/cmd_vel だけが動く | real の推論確認では正常。実出力試験と区別 |
| ACK が成功して車輪角度が一定 | preview の有無、出力制限、実測更新時刻 |
| 停止後に速度が一瞬だけ変動 | 連続した角度と速度を照合。欠測時は停止未確認とする |

詳しい JSON フィールド、対応機能、試験履歴は [SDK API 詳細](07-s1-api.md) を参照してください。
