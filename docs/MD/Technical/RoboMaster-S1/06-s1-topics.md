# 06　S1 の ROS 2 トピック

この文書は、RoboMaster S1 の実機と SIM が配信・購読する ROS 2 トピックの仕様です。名前、型、周期、配信の条件、指令の上限と応答、機体内の画像入力（Native）をまとめます。`io.yaml` で信号を選ぶとき、記録を読むとき、指令の値を決めるときに参照してください。

対象読者は S1 のアプリを作る開発者です。ノードと通信経路の全体像は [01　システム構成と通信](01-s1-architecture.md) にあります。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 01　名前空間と確認方法

- S1、Microduck、SIM はいずれも ROS 2 の既定ドメイン（0）を使います。機体は名前空間で区別します。
- 実機の名前空間は `/s1_機体ID`（ID のハイフンはアンダースコアに変換）、S1 の SIM は `/sim` です。以下の表は名前空間を除いた相対名で書きます。
- `frame_id` にも名前空間が前に付きます。実機は `s1_機体ID/base_link`、SIM は `sim/base_link` です。共用するアプリでは名前を固定せず、受信したメッセージの `frame_id` を使ってください。
- 機体のノードは LWRCL（rclcpp 互換 API の軽量 ROS 2 実装）で書かれ、Zenoh（ピア間で直接つながる通信方式）で PC の ROS 2（rmw_zenoh）と通信します。
- `s1 topic` と `s1 node` は確認用のコマンドで、指令は送れません。`--sim` なしでは Wi-Fi 上の機体が対象で、`topic list|info|echo` と `node list|info` を受け付けます。`--sim` を付けると、この PC の ROS 2 グラフの SIM（`/sim/...`）が対象で、`topic list|info|echo|hz` と `node list|info` を受け付けます（[s1](../../../../sdk/s1) の `topic|node`）。見えるのは常駐の SIM（`s1 project start NAME --sim`）です。`s1 sim`（一時実行）はその実行専用の中継を使うので見えません。その記録（report.json の `counts` と MCAP）で確かめます。`--sim` では、`s1 sim` が作る S1 のメッセージ型（カメラの `foxglove_msgs`、`fixedsized_msgs` など）も読み込むので、`/sim/camera/image_color` と `/sim/camera/image_yuy2` にも `echo` と `hz` が使えます。同じ端末で `ros2 topic echo` などを直接使うときは、先に `source /robo-dev-env/dev-env/artifacts/s1-ros2-container-jazzy/install/local_setup.bash` を実行しないと、この 2 つは「The message type ... is invalid」になります。Zenoh の `Watchdog Confirmator` などの警告を出さないように、`export RUST_LOG=warn,zenoh::net::runtime::orchestrator=error,zenoh_shm::watchdog=error` も合わせます（`s1 topic|node --sim` は、`RUST_LOG` が未設定ならこの値を設定します）。`list --sim` は Microduck の項目（デスクトップに常駐する観測ノード `/sim/microduck_lwrcl_observer` と `/sim/microduck/...`）を表示せず、隠した件数を最後に表示します。`duck topic list --sim` は逆に S1 の項目を隠します。

```bash
s1 topic list -t
```

`topic list` は購読されているだけの名前も表示します。`echo` は 1 件届くまで待ちます。配信元がなければ、Lichtblick の表示候補や MCAP の記録対象に名前があっても値は届きません。

## 02　機体が配信するトピック

機体内の 4 つの配信ノードは、購読者がいるトピックだけを配信します。ノードとポートの対応は [01 の第 3 節](01-s1-architecture.md) を見てください。

| 相対名 | 型 | 配信ノード | 周期・条件 | 内容 |
|---|---|---|---|---|
| `camera/image_color` | foxglove_msgs/msg/CompressedVideo | s1_camera | 30 fps 設定 | 1280 × 720 の H.264。Annex B で 1 メッセージ 1 フレーム、各 IDR の前に SPS と PPS。`s1 calib on` の歪み補正はこの映像だけに適用 |
| `camera/image_raw` | sensor_msgs/msg/Image | s1_camera | フレームごと | NV12、1280 × 720、step 1280、1 枚 1,382,400 バイト。歪み補正なし。機体内は Zenoh の共有メモリで渡す |
| `camera/gal_gray` | sensor_msgs/msg/Image | s1_camera | フレームごと | 機体内中継専用の入力。GPU で縮小した 640 × 360 の mono8。共有メモリで受けたものだけを中継が使う |
| `camera/gal_yuy2` | sensor_msgs/msg/Image | s1_camera | フレームごと | GPU で縮小した 640 × 360 の yuv422_yuy2、step 1280。PC と機体内中継向け |
| `camera/image_yuy2` | fixedsized_msgs/msg/FixedImage360pYuy2 | s1_camera | フレームごと | `camera/gal_yuy2` と同じ画素を大きさの決まった型で。アプリの信号 `camera_yuy2`（第 5 節） |
| `sdk/raw` | std_msgs/msg/String | s1_hw | 約 10 Hz | 温度、CPU、無線などの JSON |
| `sdk/inputs` | std_msgs/msg/String | s1_hw | 約 10 Hz | キーとヘッドセットの状態の JSON。読めない場合は理由を含む |
| `sdk/system` | std_msgs/msg/String | s1_hw | 約 1 Hz | CPU、メモリ、ネットワーク統計の JSON |
| `sdk/services` | std_msgs/msg/String | s1_hw | 約 1 Hz | 参照できる純正サービスの状態の JSON |
| `audio` | std_msgs/msg/Int16MultiArray | s1_mic | 約 100 Hz | 48 kHz、符号付き 16 bit、左右交互。1 メッセージ 960 値（480 フレーム、10 ms） |
| `sdk/wheels` | sensor_msgs/msg/JointState | s1_telemetry | 約 50 Hz | 左前、右前、左後、右後の角度 rad（連続化済み）と角速度 rad/s |
| `joint_states` | sensor_msgs/msg/JointState | s1_telemetry | 約 50 Hz | 先頭 4 要素は `sdk/wheels` と同じ。5 番目 `gimbal_joint`、6 番目 `blaster_joint` |
| `sdk/chassis_flags` | std_msgs/msg/UInt32 | s1_telemetry | 約 50 Hz | 車体の状態ビット列 |
| `battery` | sensor_msgs/msg/BatteryState | s1_telemetry | 約 50 Hz | 電圧 V、電流 A、温度 ℃、残量 0～1。電圧 0 または残量 100% 超のフレームは送らない |
| `imu` | sensor_msgs/msg/Imu | s1_telemetry | 約 50 Hz | 姿勢四元数、角速度 rad/s、加速度 m/s²。共分散は 0（未設定） |
| `odom` | nav_msgs/msg/Odometry | s1_telemetry | 約 50 Hz | 平面位置 m、姿勢、並進速度 m/s、角速度 rad/s |
| `tf` | tf2_msgs/msg/TFMessage | s1_telemetry | 約 50 Hz | `odom` から `base_link` への変換 |
| `sdk/auth/imu`、`sdk/auth/odom` | std_msgs/msg/ByteMultiArray | s1_telemetry | 約 50 Hz | `imu`、`odom` に HMAC-SHA256 の認証タグを付けたもの。実機のみ |
| `sdk/ack` | std_msgs/msg/String | s1_telemetry | 指令の処理時 | 指令への応答 JSON（第 3 節） |

- `s1_telemetry` は車体の 151 バイトの通知を約 50 Hz で受けて変換します（[sensors.hpp](../../../../sdk/robot/s1/onboard/sensors.hpp)）。姿勢などに非有限値があるフレームでは `imu`、`odom`、`tf` を送りません。そのため、全トピックが同じ件数になるとは限りません。`imu`、`odom`、`tf` とその署名版の購読者がいないときは、姿勢の計算を省きます。
- 実機の主要トピックは [機体側の CDR エンコーダー](../../../../sdk/robot/s1/onboard/telemetry_cdr.hpp) で送信用バッファへ直接書き込みます。
- 車輪にも角度・速度にも、有効・無効を示す項目はありません。純正のバスが再起動した直後などに片方だけ 0 で届いた値も、そのまま配信します。機体のヘッダー時刻と PC の記録時刻は別の時計です。
- 署名付きトピックの形式と、Native アプリで検証する `relay_auth` の設定は [Robot SDK の認証付きテレメトリ](../Robot-SDK.md) を見てください。
- 画像と音声は購読すると取得が始まります。周囲のプライバシーに注意し、信頼できるネットワークで使ってください。

### ジンバルの角度

`joint_states` の `gimbal_joint`（左右）と `blaster_joint`（上下）は、機体の通知に含まれる車体基準のジンバル角から求めます。実機と SIM で同じ処理です。向きは URDF に合わせ、`gimbal_joint` は左、`blaster_joint` は砲身が下がる側が正です。

| 項目 | 内容 |
|---|---|
| 角度 | 分解能 0.1° の値を rad に換算 |
| 角速度 | 測定値ではなく計算値。通知には角度しかないため、最大 100 ms（50 Hz で 5 周期）前の角度との差から求める。分解能は 1 deg/s で、実際の動きより約 50 ms 遅れる。受信が 100 ms を超えて途切れると計算をやり直す |

**実機での符号とゼロ点は未確認です。** 並びと向きは DJI の公開 SDK の定義から決めました。角度を制御に使う前に、次節の条件で少しだけ動かし、値の増減が上の向きと合うことを確認してください。

### 負荷の参考値

通信経路を USB RNDIS に固定して測った参考値です（約 23 秒の記録から受信周波数、そのうち 15 秒間の `s1_telemetry` 全スレッドの CPU 時間から使用率を算出。1 コアを 100% とし、映像・音声の別プロセスは含まない）。通常の運用に USB は不要です。

| 購読範囲 | 車輪の受信周波数 | s1_telemetry の CPU 使用率 |
|---|---:|---:|
| 車輪のみ | 49.78 Hz | 4.1% |
| 車輪・関節・IMU・オドメトリ・TF・車体状態・電池・機体情報 | 49.78 Hz | 11.1% |
| 上記と H.264 映像・音声 | 49.71 Hz | 11.3% |

映像と音声を同時に受けた条件では、映像は 30.04 フレーム/秒、音声は毎秒 100 メッセージでした。走行中や Wi-Fi 接続時の値は負荷や通信状況で変わります。ほかの実測は [Research の解析と実測](../../Research/RoboMaster-S1/measurements.md) にあります。

## 03　機体が購読する指令

**指令は実機を動かします。** 車輪とジンバルの指令は、ペアリング済みの PC がベンチ試験の走行許可を更新している間だけ実行されます（[01 の第 6 節](01-s1-architecture.md)）。許可がないときは何も送らず、`sdk/ack` に `{"applied":false,"error":"bench session required"}` を返します。処理は [controls.hpp](../../../../sdk/robot/s1/onboard/controls.hpp) にあります。

| 相対名 | 型 | 解釈と上限 | 停止になる条件 |
|---|---|---|---|
| `cmd_vel` | geometry_msgs/msg/Twist | `linear.x` 前方、`linear.y` 左方 m/s、`angular.z` rad/s。並進の合成速度は最大 1.5 m/s、旋回は最大 π/2 rad/s。斜め移動の方向を保って四輪の角速度に変換 | 全成分 0、非有限値、`linear.z`・`angular.x`・`angular.y` が 0 以外 |
| `sdk/cmd_wheels` | std_msgs/msg/Float64MultiArray | 左前・右前・左後・右後の角速度 rad/s。各 ±4 以内 | 要素数が 4 以外、範囲外、非有限値、全要素 0 |
| `cmd_gimbal` | robomaster_msgs/msg/GimbalCommand | `yaw_speed` 左、`pitch_speed` 砲身が下がる側が正の rad/s。各軸 180 deg/s（約 3.14 rad/s）を超えると両軸の比を保って縮小 | 両方 0、非有限値 |
| `leds/color` | std_msgs/msg/ColorRGBA | r、g、b を 0～1 で指定し、全 LED に表示。全て 0 で消灯。`a` は使わない | 範囲外の値は無視（応答なし） |

| 監視 | 期限 | 期限切れの動作 |
|---|---|---|
| 走行許可 | 最後の更新から 400 ms | 車輪とジンバルを止め、以後の指令を拒否 |
| 車輪の指令 | 200 ms | 車輪を停止 |
| ジンバルの指令 | 300 ms | ジンバルを停止 |

- 車輪とジンバルの結果は `sdk/ack` の `applied`、LED は `led_status` で返します。受信件数と応答件数が常に一致する保証はありません。
- 推論アプリが配信する `rl/cmd_vel` と、車体が購読する `cmd_vel` は別のトピックです。`rl/cmd_vel` を出しても車輪は動きません。
- 発射機構を動かす指令は実機のトピックにはありません。
- SIM でも上の表の指令は実機と同じ `s1_onboard` のコードが処理するので、上限、停止条件、監視期限、走行許可がない場合の応答は同じです。`cmd_vel` と `local/follow_rates` は四輪の角速度に変換され、最大 `drive_wheel_rad_s`（49 rad/s、[mecanum.hpp](../../../../sdk/robot/s1/mecanum.hpp)）までバスに送られます。SIM のファームウェア役はこの範囲を受け付け、範囲外や形式違いのバス指令ではその駆動部を止めて警告をログに出します（SIM は終了しません。[bridge.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/bridge.py)）。SIM での走行許可は [01 の第 6 節](01-s1-architecture.md) を見てください。

### ジンバルを動かす

**`cmd_gimbal` は、まだ実機の S1 で動かしていません。** 向きと単位は DJI の公開 SDK の定義から決めています。

| 項目 | 動作 |
|---|---|
| 動作モード | 許可中に最初の 0 以外の指令を受けたときだけ、車体とジンバルが独立して動くモードに切り替える。停止の指令では切り替えない |
| 車輪への影響 | 別のスレッドで処理し、車輪の指令や停止を待たせない |
| 応答 | 機体はジンバルの速度指令に応答を返さない。`applied` が `true` でも送信できたことしか分からない。動いたことは `joint_states` で確認する |

先に SIM で向きと量を確かめます。`s1 lichtblick sim` を起動した状態で、別の端末から次を実行すると、20 Hz で 2 秒間送り、`/sim/joint_states` の `gimbal_joint` が約 0.45 rad 増えます（送信後も 300 ms までは動きます）。`pitch_speed` の正の値では砲身が下がり、`blaster_joint` が増えます。

```bash
s1 ros2 topic pub -r 20 -t 40 /sim/cmd_gimbal robomaster_msgs/msg/GimbalCommand '{yaw_speed: 0.2}'
```

実機では `s1 topic` から指令を送れません。`io.yaml` で `gimbal` を選んだアプリを `s1 bench` で実行し、300 ms より短い間隔で送り続けます。初めて試すときは、四輪を浮かせて機体を固定し、ジンバルの周囲から手とケーブルを離して、0.2 rad/s 程度で 1 軸ずつ短く動かし、`joint_states` の符号が指令と一致することと、送信を止めると止まることを確かめてから速度を上げてください。

## 04　SIM と実機の違い

SIM は、カメラを含め、実機の 4 つの配信プログラム（`sdk/robot/s1/onboard`）を同じソースから PC 用にビルドして動かします。機体のバスとカメラ HAL の代わりに MuJoCo の値と描画を渡すので、次のトピックは名前空間を除いた名前、型、QoS、周期、単位、JSON の項目、指令の上限と応答が同じです。`s1 ros2 test` は実機のソースからトピック、型、QoS を読み取り、SIM が一致しているかを検査します。実機と SIM の違いの一覧は [01 の第 9 節](01-s1-architecture.md) にあります。

カメラのトピックは、SIM でも実機の `s1_camera` が配信します。描画は購読者がいるときだけで、`frame_id` は `sim/camera_optical_link`、時刻は描画した時刻（PC の時計）です。下の表は既定の `S1_SIM_CAMERA`（`1280x720@30`）のときの値です。

| 相対名 | 型 | SIM の値 | 実機との違い |
|---|---|---|---|
| `camera/image_color` | foxglove_msgs/msg/CompressedVideo | H.264、Annex B、1 メッセージ 1 フレーム、各 IDR の前に SPS と PPS。1280 × 720、30 Hz、2.4 Mbit/s、Baseline、IDR は 30 フレームごと | 符号化は libx264 で、画質とデータ量は一致しない |
| `camera/image_raw` | sensor_msgs/msg/Image | NV12、1280 × 720、1 枚 1,382,400 バイト | 実機は HAL の FIFO の読み取り完了時刻、SIM は描画時刻 |
| `camera/gal_yuy2` | sensor_msgs/msg/Image | 640 × 360 の yuv422_yuy2 | 縮小方法が違う。実機の GPU（GC320）の縮小フィルターは非公開で、SIM は輝度を 2 × 2 画素の平均、色差を横に並んだ 2 個の平均で近似 |
| `camera/gal_gray` | sensor_msgs/msg/Image | 640 × 360 の mono8。`camera/gal_yuy2` の輝度 | 同上 |
| `camera/image_yuy2` | fixedsized_msgs/msg/FixedImage360pYuy2 | `camera/gal_yuy2` と同じ画素。Zenoh アプリの `camera_yuy2` に届く | 同上。IPC グループへの直接配信はない（SIM は Zenoh だけ） |

`S1_SIM_CAMERA` を既定以外の大きさにすると `s1_camera` は動かず、SIM の Python が `camera/image_raw` と `camera/image_color` だけを配信します。このとき `camera/gal_yuy2`、`camera/gal_gray`、`camera/image_yuy2` はありません。

| 相対名 | SIM の値 |
|---|---|
| `sdk/wheels`、`joint_states`、`imu`、`odom`、`tf`、`battery`、`sdk/chassis_flags` | 50 Hz。MuJoCo の値を機体と同じ 151 バイトの通知に詰め、実機と同じ変換で配信。電池は簡易モデル |
| `audio` | 約 100 Hz。四輪の回転数に応じたモーター音、`cmd_sound` の音、小さな雑音の合成 |
| `sdk/raw`、`sdk/system` | CPU、メモリ、起動時間は PC の値。`wlan0` の通信量は PC の既定経路のインターフェースの値。温度（45 ℃）、無線の強さ、シリアル通信は固定値 |
| `sdk/services` | Launcher 起動後を想定した固定値。`dji_camera`、`dji_vision`、`dji_hdvt_cls` が停止、ほかは動作中 |
| `sdk/inputs` | キーは押されていない状態、ヘッドセットは未接続の状態 |
| `sdk/ack` | 実機と同じ `s1_onboard` の応答。SIM のバスは常に 0（受け付けた）を返すので、純正ファームウェアによる拒否は現れない。SIM だけの指令の結果は `sim/ack` |
| `cmd_vel`、`local/follow_rates`、`sdk/cmd_wheels`、`cmd_gimbal`、`leds/color` | 実機と同じ上限、停止条件、監視期限（第 3 節）。走行許可は `s1 sim` では常にあり、共有の SIM では `s1 project start NAME --supervised --sim` の間だけ（[01 の第 6 節](01-s1-architecture.md)）。許可がなければ実機と同じく `bench session required`。常駐の起動（`start --sim`）のアプリの指令は許可があっても捨てる |

| 対象 | 相対名 |
|---|---|
| 実機のみ | `sdk/auth/imu`、`sdk/auth/odom`。このため `relay_auth` は SIM で使えません。SIM は常に Zenoh なので、第 5・6 節のうち Native アプリと機体内中継を使う入力（輝度画像など）も SIM では使えません |
| SIM のみ（映像） | `camera/image_decoded`（BGR8。購読中だけ復号）、`camera/image_color/ffmpeg`、`camera/image_h264` |
| SIM のみ（計測・表示） | `clock`、`tf_static`、`markers`、`connected`、`state`、`diagnostics` のうち SIM ドライバー `robomaster_driver` が出す状態（監視、通信、ボタン、アプリとのつながり。アプリが自分で配信する `diagnostics` は実機にもある）、`hit`、`sim/state`（シミュレーションの生値とカメラの設定。10 Hz の JSON）、`sim/ack`、`sim/ball`（ボールのある世界だけ。下記）、`sdk/watchdog`、`sdk/wheel_speeds`、`sdk/encoders`、`sdk/buttons`、`sdk/chassis`、`sdk/contact`、`sdk/impulse`、`sdk/ir_hit`、`sdk/display` |
| SIM のみ（指令） | `cmd_wheels`（WheelSpeeds、周速 m/s）、`leds/effect`、`cmd_sound`、`blaster_led`、`blaster/fire_ir`、`blaster/fire_gel` |

- 画素を使う推論で SIM と実機の両方を使うなら、両方にある `camera/image_raw` を選ぶと前処理を共通にできます。
- SIM のカメラには、選択中の機体のキャリブレーション結果（K、D）でレンズの歪みを付けます。広い画角で描画した画像を plumb_bob モデルで歪ませたものです。歪ませた画像は `camera/image_raw` だけでなく、そこから作る `camera/gal_yuy2`、`camera/gal_gray`、`camera/image_yuy2` にも使います。つまりアプリの信号 `camera_yuy2` も歪んだ画像です（[sim_camera.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/sim_camera.py) の `update`）。H.264 の映像（`camera/image_color` と SIM だけの H.264 トピック）は、その画像を実機用の補正（`rectify.hpp`）と同じ写像で戻してから符号化します。歪みを付けるのは `s1 config` の `sim.camera` が `robot`（既定）で、選択中の機体にその解像度の校正値があるときだけです。`sim.camera` を `pinhole` にするか、環境変数 `S1_SIM_LENS=pinhole` を付けるか、校正値がなければ、どれも歪みなしです。校正の操作は [01　セットアップとデモ](../../User/RoboMaster-S1/01-drive.md) にあります。
- `sim/state` の `camera` は SIM のカメラに付けたレンズの設定です。`d` は `camera/image_raw` と YUY2・輝度の画像の歪み係数で、補正済みの `camera/image_color` には当てはまりません。歪みを付けていないときは `null` です。
- 描画の負荷を下げるには、SIM を起動する端末で `S1_SIM_CAMERA` を `幅x高さ@fps` の形（例 `640x360@10`）で指定します。幅と高さは偶数で 16～1920 × 16～1080、フレームレートは 1～50 です。ライブの SIM は物理計算と別のスレッドで等間隔に描画し、`s1 sim` の自動試験は結果を再現できるよう 50 Hz の物理計算に合わせて画像を取り出します。

### ボールのある世界と `sim/ball`

SIM の世界は `arena`（既定。壁と色付きのパネル）と `ball`（床にボールを 1 個置く）から選べます（[scene.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/scene.py)）。`s1 sim NAME --world ball`、起動引数 `world:=ball`、環境変数 `S1_SIM_WORLD=ball` のどれでも指定できます。

| 環境変数 | `s1 sim` のオプション | 値（既定） |
|---|---|---|
| `S1_SIM_BALL` | `--ball` | `static`（止まる）、`circle`（円を描く）、`line`（左右に往復）。既定 `static` |
| `S1_SIM_BALL_AT` | `--ball-at X,Y` | ボールの位置、または経路の中心。odom 座標の m。既定 `0.8,0` |
| `S1_SIM_BALL_SPAN` | なし | 円の半径、または往復の片側の長さ（m）。既定 `0.3` |
| `S1_SIM_BALL_SPEED` | なし | 経路上の速さ（m/s）。既定 `0.15` |
| `S1_SIM_BALL_COLOR` | `--ball-color` | `red`、`green`、`blue`、`yellow`、`magenta`、`cyan`、または `R,G,B`。既定 `red` |

- `--ball`、`--ball-at`、`--ball-color` は `--world ball` と一緒にだけ指定できます。
- ボールは車体と接触しません。位置は SIM の時刻だけで決まります。
- SIM だけのトピック `sim/ball`（`geometry_msgs/msg/PointStamped`、frame `sim/odom`）が、SIM のセンサー通知と同じ周期（通常 50 Hz）でボールの正解の位置を出します。`s1 sim` はこれも MCAP に記録します（[s1-lichtblick](../../../../sdk/tools/s1-lichtblick) の記録対象）。

SIM で再現していないことは、センサーの雑音・取付誤差・通信の遅れや欠落、温度・無線・純正サービス・キー操作の変化、実機のマイクの実際の音、H.264 エンコーダーの違い（実機は機体のハードウェア、SIM は libx264 で、画質とデータ量は一致しない）、ジンバルのモーター特性とファームウェアの制限です。物理モデルの詳細は [01 の第 9 節](01-s1-architecture.md) にあります。

### 記録するトピック

MCAP に記録するトピックは、[s1-lichtblick](../../../../sdk/tools/s1-lichtblick) の `TOPICS` の一覧（以下「標準の一覧」。`camera/image_yuy2` は含まない）を基本に、コマンドごとに次のものを加えます（`recording_topics`、`recording_regex` と [observe.py](../../../../sdk/observation/observe.py) の `sim_recorder`）。

| コマンド | 記録するもの |
|---|---|
| `s1 sim`（一時実行。`sessions/NAME/sim-日時/recording/`） | 標準の一覧、アプリの `io.yaml` で選んだ信号のトピック、`clock`、`sim/state`、`sim/ack`、`sim/ball`、さらに `/sim` の下の全トピック（`local/...` のノード間トピックや、アプリが自分で作ったトピックを含む）。`camera/` の下は一覧と信号にあるものだけで、Microduck の観測ノードのトピックは含まない。`--no-camera` では `camera/` の下を記録しない |
| `s1 bench`（実機の一時実行） | 機体の名前空間の、標準の一覧と信号のトピック、PC に届く `名前空間/local/...` |
| `s1 record`（実機） | 機体の名前空間の、標準の一覧と、PC に届く `名前空間/local/...`。Native のノード同士の `local/...` は機体の中だけで届くので記録されない。`camera/image_yuy2` も記録しない |
| `s1 record --sim` | 標準の一覧、`camera/image_yuy2`、`clock`、`sim/state`、`sim/ack`（`/sim` の下）。常駐の SIM（`s1 project start NAME --sim`）が対象のときは `/sim/local/...` も記録する |

## 05　機体内の画像入力

S1 の機体用アプリは、H.264 に符号化する前のカラー画像を受け取れます。輝度画像（`camera_gray`、`camera_patches`、`camera_small`）を受け取れるのは Native アプリ（`--backend native` でビルドし、機体内中継と一緒に配布するアプリ）だけです。PC への画素の転送はありません。カメラ内部の処理は [02　サービス構成と映像処理](02-s1-services.md)、配布物の構成は [12　Wi-Fi 配布と機体内実行](12-s1-deployment.md) にあります。

| io.yaml の信号名 | トピック | 形式 | 作り方 |
|---|---|---|---|
| `camera_yuy2` | `/camera/image_yuy2` | 640 × 360、yuv422_yuy2、step 1280、460,800 バイト | GPU で縮小したカラー画像。2 画素で Y0 U Y1 V。Native・Zenoh 共通 |
| `camera_gray` | `/camera/image_gray` | 640 × 360、mono8、step 640、230,400 バイト | `camera/gal_gray` をそのまま |
| `camera_patches` | `/camera/patches` | 320 × 30、mono8、step 320、9,600 バイト | 縮小画像を 40 列 × 30 行の区画に分け、各区画から 8 画素。区画 (i, j) の k 番目は縮小画像の (16i + k, 12j + 6)。添字は 0 始まり。明部検出専用の配置 |
| `camera_small` | `/camera/image_small` | 160 × 90、mono8、step 160、14,400 バイト | 4 × 4 画素の区画ごとに中央 2 × 2 画素を平均 |

### カラー画像 `camera_yuy2` の届き方

`camera_yuy2` の型は、どちらの通信方式でも `fixedsized_msgs/msg/FixedImage360pYuy2`（大きさの決まったメッセージ）、トピックは `camera/image_yuy2` です。アプリのソースと `io.yaml` は方式によらず同じです。届け方は次の 3 通りです（[preview.hpp](../../../../sdk/robot/s1/onboard/preview.hpp) の `NativeCamera`）。

| アプリ | 届け方 | `io.yaml` |
|---|---|---|
| Zenoh アプリ | `s1_camera` が Zenoh の共有メモリから領域を借りて書き、配信する。購読者がいる間だけ書く | `relay` は不要 |
| IPC グループの Native アプリ | `s1_camera` が 500 ms ごとに `/tmp/s1-native-*` を探してグループに参加し、LWRCL Native の共有メモリに直接書く。購読者がいるグループにだけ書く | `relay.zenoh_to_native` に書かない（書くと拒否） |
| グループ外の Native アプリ | 機体内中継が `camera/gal_yuy2`（`sensor_msgs/msg/Image`）を Zenoh の共有メモリで受け、検査してから Native へ渡す | `relay.zenoh_to_native: [camera_yuy2]` が必要（ないとビルドで拒否） |

`s1_camera` はカメラのメモリから貸し出し領域へ 1 回コピーし、所有権を移して publish します。中継も同じく `borrow_loaned_message()` が貸し出す領域へ 1 回コピーします。Native の送受信間では共有メモリ上の固定長データを参照し、CDR への変換と復元は行いません。アプリは `on_camera_yuy2_` で受信し、コールバックの終了後に画素への生ポインターを保持しないでください。PC や中継のために、`s1_camera` は `camera/gal_yuy2`（`sensor_msgs/msg/Image`）も購読者がいる間は配信します。

表の 3 通りとも、今のソースでは実機で動かしていません。`s1_camera` が Zenoh で `camera/image_yuy2` を配信する処理（1 行目）、IPC グループへの直接配信（2 行目、`NativeCamera`）、中継（3 行目。グループのクレームロックを含む）は、ソースを機種共通にまとめ直した後、実機で実行していません。IPC グループへの直接配信を実機で測った記録（[15](15-ball-pair.md)）は、それより前のソースでのものです。反映には `s1 setup` と機体の再起動が必要です。1・2 行目に自動試験はありません。

### 輝度画像の使い方

輝度画像を使う条件は次のとおりです。

- `relay.zenoh_to_native` にその信号名を書き、`--backend native` でビルド・配布します。どちらかが欠けるとエラーになります。
- 機体内中継は `camera/gal_gray` または `camera/gal_yuy2` を共有メモリで受け、信号ごとの画像形式と時刻を検査します。時刻が未来・重複・逆順のもの、200 ms より古いものは捨てます。中継を通らない直接配信（上の表の 1 行目と 2 行目）では、この検査はかかりません。
- 共有メモリで届いたことは送信元の認証になりません。画像に HMAC 署名はなく、`relay_auth` と同時には使えません。
- 画像の時刻 `header.stamp` は、カメラの FIFO から 1 フレームを読み終えた時点です。露光から読み出し完了までの時間は含みません。

```yaml
robot: s1
inputs:
  camera_small: /camera/image_small
outputs: {}
timers: {}
relay:
  zenoh_to_native: [camera_small]
```

`camera_gray` などを選ぶと、生成された `node.hpp` に `std::function` 型のメンバー `on_camera_gray_`、`on_camera_patches_`、`on_camera_small_` ができ、画像を受信するたびに購読コールバックと同じスレッドで呼ばれます。画像の到着と同時に処理するときは、上の例のように `timers: {}` で周期処理を省き、`node.hpp` の `USER CODE BEGIN init` 区画で登録します。追加のヘッダーは同じファイルの `USER CODE BEGIN includes` 区画で読み込みます。コールバックの中で形式を確かめ、長い処理やブロッキング I/O を避けてください。

```cpp
on_camera_small_ = [](const sensor_msgs::msg::Image& image) {
    if (image.width != 160 || image.height != 90 || image.step != 160 ||
        image.encoding != "mono8" || image.data.size() != 14400) return;
    auto found = ball::detect(image.data.data());
    // found.x、found.y、found.diameter をここで利用する。diameter が 0 なら検出なし
};
```

### 同梱の検出モデル

| モデル | 宣言 | 入力 | 出力 |
|---|---|---|---|
| 明部検出 | [model.hpp](../../../../sdk/robot/s1/vision/model.hpp) の `s1::vision::infer_gray`、`infer_patches`（ほかに YUY2 用 `infer`、NV12 用 `infer_nv12`） | `camera_gray` または `camera_patches` の `data.data()` | `Result{x, y, score}`。位置は左上原点の正規化座標。`score` が 0 なら検出なし |
| ボール検出 | [detector.hpp](../../../../sdk/robot/s1/vision/ball/detector.hpp) の `ball::detect(image, filter = true, evaluated = nullptr)` | `camera_small` の `data.data()` | `Detection{x, y, diameter, logit}`。入力画素での中心と直径。直径 0 は検出なし |

- 明部検出は同じディレクトリの `model.cpp` と `weights.hpp` を一緒にビルドします。
- ボール検出は暗い背景上の明るいボール 1 個を想定した例です。直径 8、16、24 画素相当の窓（全 1,724 個）を探索し、ロジットが 4 を超える候補のうち最も高いものを返します。`logit` は確率ではありません。標準では中心の明るさ、内部の一様性、周囲との明暗差で候補を絞り、`filter` を `false` にすると全窓でネットワークを評価します（負荷測定用）。
- ボール検出のネットワークは 144 → 32 → 1 の全結合で、`train.py` が合成パッチで学習して `weights.hpp` を出力します。アプリには `detector.cpp`、`detector.hpp`、`weights.hpp` を組み込み、S1 用ビルドでは `detector.cpp` に `-O3 -mfpu=neon` を指定します。
- 暗い物体、部分的に隠れた物体、強い影や反射を含む環境での精度は評価していません。
- [sdk/tests/raw_vision/run.sh](../../../../sdk/tests/raw_vision/run.sh) は、ネットワークを隔離したコンテナで合成した YUY2 と mono8 の画像を発行し、機体内中継と同じプログラムを通して、Native の入力からカラーの全バイトと明部の位置と信頼度を検査します。

## 06　Native の一時追従アプリ

ボール追従の例題 [sdk/examples/s1-ball-follow](../../../../sdk/examples/s1-ball-follow/) の駆動版（`s1 project new P --example ball-drive`）を Native で配布したときの、計画ノードの指令の経路です。認識ノードは IPC グループの中でカメラ画像を直接受け取り、検出結果 `local/ball` を計画ノードに直接送ります（[15](15-ball-pair.md)）。操作手順は [RoboMaster S1 開発ガイド](../../User/RoboMaster-S1/00-start.md) の 07〜11 にあります。

```mermaid
flowchart TD
  J["joint_states"] --> R["機体内中継"]
  R -->|"joint_states"| A["計画ノード（P-plan）"]
  A -->|"local/follow_rates"| R
  A -->|"leds/color"| R
  R -->|"ColorRGBA"| T
  R -->|"linear.x・linear.y・angular.x"| V["cmd_vel"]
  R -->|"angular.z・angular.y"| G["cmd_gimbal"]
  V & G --> T["s1_telemetry"]
```

| 項目 | 仕様 |
|---|---|
| 入力 | 計画ノードは `ball`（IPC グループの中で直接）と `joints`（`/joint_states`、中継）。中継は `joint_states` の要素数 6 と関節名、数値の有限性、時刻（200 ms 以内）を検査する。HMAC 署名は検証しない |
| 点灯 | `led_color`（`/leds/color`、ColorRGBA）。RGB 各成分を 0～1 で送り、機体側が 8 ビットに丸めて全灯に適用する。計画ノードは検出結果が届くたびに送る |
| 出力 | `follow_rates`（`/local/follow_rates`、geometry_msgs/msg/TwistStamped）。中継が `linear.x`・`linear.y` を `cmd_vel` の前後・左右速度、`angular.x` を車体の `angular.z`、`angular.z` と `angular.y` を `cmd_gimbal` の `yaw_speed` と `pitch_speed` に変換する |
| 起動条件 | `relay.native_to_zenoh` に `follow_rates` を書いたアプリの中継は、`S1_ONESHOT=1`（一時実行）のときだけ起動する（[relay.cpp](../../../../sdk/robot/relay/relay.cpp) の `follow`）。常駐登録の起動では中継が `follow requires a temporary session` で終わり、アプリも起動しない |
| Zenoh アプリの場合 | `follow_rates` は Zenoh アプリからも送れる。中継を通らず、`s1_telemetry` が `local/follow_rates` を直接購読し（[controls.hpp](../../../../sdk/robot/s1/onboard/controls.hpp)）、同じ変換で車輪とジンバルに渡す。下の走行許可が有効な間だけ動く。常駐登録で起動したアプリ（`S1_ONESHOT` なし）の `follow_rates`、`cmd_vel`、`sdk/cmd_wheels`、`cmd_gimbal` は、Launcher が付けた Zenoh ID の目印で見分けて捨てるので、別のセッション（`s1 bench`、ほかのアプリの `start --supervised`）が許可を持つ間も動かない（[01 の第 6 節](01-s1-architecture.md)、[motion_source.hpp](../../../../sdk/robot/s1/motion_source.hpp)）。PC の試験だけで、実機では未確認（反映には `s1 setup` と再起動が必要） |
| 追従速度 | 並進は合成 1.5 m/s、車体旋回・ジンバル左右・上下は各 90°/s まで。各軸の指令はモデルが直接出力する。ジンバルは可動範囲の端の 1° 手前から外向きの成分を 0 にする（[gimbal_travel.hpp](../../../../sdk/robot/s1/gimbal_travel.hpp)） |
| ゼロ指令にする条件 | 時刻の逆行・重複・未来、80 ms 超の遅延、非有限値、`linear.z` が 0 以外。中継と `s1_telemetry` は同じ検査 [follow_rates.hpp](../../../../sdk/robot/s1/follow_rates.hpp) を使う |
| 指令の送り方 | `cmd_vel` は入力ごとに送る。`cmd_gimbal` のゼロは 3 回続けて送った後は省く |
| 走行許可 | PC は走行試験中だけ `BENCH_KEEP` で許可を更新する。許可 400 ms、車輪 200 ms、ジンバル 300 ms の監視は第 3 節のとおり |

### 画像入力と学習済みモデル

[visual.py](../../../../sdk/training/ball-follow/visual.py) は MuJoCo または Isaac Lab から車体の姿勢を取得し、動く球をカメラに投影します。[backgrounds.py](../../../../sdk/training/ball-follow/backgrounds.py) が各環境に独立したカラー背景を用意します。俯瞰動画の S1 メッシュは記録の再生に使います。

モデルは [image_actor.py](../../../../sdk/training/ball-follow/image_actor.py) の 2 つで、既定の `sim.sh train` では 2 段階に分けて学習します（[15 の「学習から書き出しまで」](15-ball-pair.md#学習から書き出しまで)）。

| 段階 | 仕様 |
|---|---|
| 認識の入力 | `yuy2` は uint8 [N, 360, 1280]。1 枚 460,800 バイト |
| 画像処理 | 8 × 4 バイト（8 × 8 画素）ごとに平均化し、正規化した幅 80、高さ 45 の YUV 画像を生成（モデルの中） |
| 畳み込み | 1 × 1 で 12 チャンネル、3 × 3 で 12 チャンネル、1 × 1 で 1 チャンネル。最初の 2 層は ReLU。さらに 12 チャンネルの特徴に膨張率 2、3 の 3 × 3 畳み込みを順に適用し、1 × 1 で得たスコアを加算 |
| 注意機構 | sigmoid の 2 乗を重みにして特徴 12、YUV 3、位置とその 2 乗、重み総和の対数の 20 成分を集約。中心、直径、色はこの 20 成分から計算し、球の有無は 20 → 32 → 1 の全結合層（左右反転した入力と平均）で判定 |
| 認識の出力（`vision.onnx`） | `action`（0 = 球が 1 個見えている、1 = 見えていない）、中心 x、y（画素）、直径（画素）、色 r、g、b（0〜1） |
| 計画の入力（`plan.onnx`） | 認識の出力 7 値とジンバルの左右、上下の角度（rad）。中心は画像中心からのずれ、直径は止まる大きさとの比の対数に正規化（モデルの中） |
| 計画のネットワーク | 9 → 64 → 48 → 7 の全結合層（ReLU）。左右反転した入力と平均し、左右の球に対して旋回とジンバル左右の符号だけが反転する |
| 計画の出力 | 前後（m/s、最大 1.5）、車体旋回、ジンバル左右、上下（rad/s、最大 90°/s）、LED の赤・緑・青（0〜1）。動きの 4 値には、モデルの中で「見えている」（`action` が 0）を掛ける。LED は見えていなければ消えるように学習する |

既定の `train`（`train-vision` と `train-plan`）では、まず合成マスクと背景・床の模様を描いた画像で認識のモデルだけを教師あり学習します（物理シミュレーターと PPO は使いません）。次に認識のモデルを固定し、模範指令で計画のモデルを合わせてから、動く球の追従報酬を使う PPO で学習します。PPO は平均化した画像を再利用します。

### 変換と機体内実行

[export.py](../../../../sdk/training/ball-follow/export.py) は 2 つのモデルを ONNX に書き出し、onnx2c で C にして、PyTorch・ONNX Runtime・C の出力を照合します（[15 の「書き出し前の確認」](15-ball-pair.md#書き出し前の確認)）。プロジェクトでは、各ノードの `model.c` が `io.yaml` の `model:` の仕組みで呼ばれます。関節の可動端、通信異常、非常停止の監視は機体側で行います。

認識ノードは画像が届くたび（`model.trigger: camera_yuy2`）、計画ノードは検出結果が届くたび（`model.trigger: ball`）にモデルを実行します。各ノードは 30 回に 1 回、`vision seen=…`、`plan seen=…` の行をログに出します。PC（Core i7-14700K）で、認識のモデルの C（`-O3`）は 1 枚あたり約 4.7 ms でした。機体（ARMv7、`-O3 -mfpu=neon`）での時間は測っていません。

### 背景の生成と検証

試行ごとに背景専用の乱数生成器を初期化し、色と輝度勾配のある壁に最大 8 個の物体を重ねます。矩形・楕円・三角形の中心、寸法、角度、色と彩度を変えます。画像平面上で固定される背景なので、カメラの移動による視差はありません。球の投影マスクを正解とし、背景の色は正解に影響しません。YUY2 の画素対で片方だけ球に含まれるときは、球と背景の色差を等しく混ぜます。

PPO の各反復で各環境の背景を更新します。認識のモデルの学習と模範指令での合わせ込みでも背景を合成します。

[background_test.py](../../../../sdk/training/ball-follow/background_test.py) は両エンジンのモデルを同一の CPU 生成画像で評価します。乱数シードは 985103 から 985126 まで、各 12 組です。球の中心の正解は投影マスクの重心です。別途、`play` は球のない背景での判定を `background_only` に、動く球の評価を `idle` と `policy` に記録します。

PC に中継ノードは置きません。入力は署名されていないため、信頼できる隔離ネットワークで使ってください。

## 07　関連

- 信号名と `io.yaml` の書き方: [io.yaml と信号](../../User/signals.md)
- 診断トピック `diagnostics` を配信するアプリ: [診断](../../User/diagnostics.md)
- 観測と記録: [05　Lichtblick での観測](05-s1-lichtblick.md)
- アプリの API と入出力: [07　ネイティブ SDK の API](07-s1-api.md)
- 信号の一覧（実装）: [signals.yaml](../../../../sdk/policy/signals.yaml)、中継の生成: [relay/build](../../../../sdk/robot/relay/build)、中継の検査: [guard.hpp](../../../../sdk/robot/relay/guard.hpp)
