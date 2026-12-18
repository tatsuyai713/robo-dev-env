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
- `s1 topic` と `s1 node` は Wi-Fi 上の機体を確認するコマンドで、`list`、`info`、`echo` だけを受け付けます。指令は送れません。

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

SIM は、カメラを除き、実機の配信プログラム（`sdk/robot/s1/onboard`）を同じソースから PC 用にビルドして動かします。機体のバスの代わりに MuJoCo の値を渡すので、次のトピックは名前空間を除いた名前、型、QoS、周期、単位、JSON の項目、指令の上限と応答が同じです。`s1 ros2 test` は実機のソースからトピック、型、QoS を読み取り、SIM が一致しているかを検査します。

| 相対名 | SIM の値 |
|---|---|
| `camera/image_color` | H.264、Annex B、1 メッセージ 1 フレーム、各 IDR の前に SPS と PPS。既定は 1280 × 720、30 Hz、2.4 Mbit/s、Baseline、IDR は 30 フレームごと |
| `camera/image_raw` | NV12。既定は 1280 × 720、1 枚 1,382,400 バイト。購読中だけ配信。大きさは `width`、`height`、`step` から読み取る |
| `sdk/wheels`、`joint_states`、`imu`、`odom`、`tf`、`battery`、`sdk/chassis_flags` | 50 Hz。MuJoCo の値を機体と同じ 151 バイトの通知に詰め、実機と同じ変換で配信。電池は簡易モデル |
| `audio` | 約 100 Hz。四輪の回転数に応じたモーター音、`cmd_sound` の音、小さな雑音の合成 |
| `sdk/raw`、`sdk/system` | CPU、メモリ、起動時間は PC の値。`wlan0` の通信量は PC の既定経路のインターフェースの値。温度（45 ℃）、無線の強さ、シリアル通信は固定値 |
| `sdk/services` | Launcher 起動後を想定した固定値。`dji_camera`、`dji_vision`、`dji_hdvt_cls` が停止、ほかは動作中 |
| `sdk/inputs` | キーは押されていない状態、ヘッドセットは未接続の状態 |
| `sdk/ack` | 実機と同じ応答。SIM だけの指令の結果は `sim/ack` |
| `cmd_vel`、`sdk/cmd_wheels`、`cmd_gimbal`、`leds/color` | 実機と同じ上限、停止条件、監視期限。走行は常に許可 |

| 対象 | 相対名 |
|---|---|
| 実機のみ | `camera/gal_gray`、`sdk/auth/imu`、`sdk/auth/odom`。このため第 5・6 節の Native 画像入力と `relay_auth` は SIM で使えません |
| SIM のみ（映像） | `camera/image_decoded`（BGR8。購読中だけ復号）、`camera/image_color/ffmpeg`、`camera/image_h264` |
| SIM のみ（計測・表示） | `clock`、`tf_static`、`markers`、`connected`、`state`、`diagnostics`、`hit`、`sim/state`（シミュレーションの生値とカメラの設定。10 Hz の JSON）、`sim/ack`、`sdk/watchdog`、`sdk/wheel_speeds`、`sdk/encoders`、`sdk/buttons`、`sdk/chassis`、`sdk/contact`、`sdk/impulse`、`sdk/ir_hit`、`sdk/display` |
| SIM のみ（指令） | `cmd_wheels`（WheelSpeeds、周速 m/s）、`leds/effect`、`cmd_sound`、`blaster_led`、`blaster/fire_ir`、`blaster/fire_gel` |

- 画素を使う推論で SIM と実機の両方を使うなら、両方にある `camera/image_raw` を選ぶと前処理を共通にできます。
- SIM の `camera/image_raw` には、選択中の機体のキャリブレーション結果（K、D）でレンズの歪みを付けます。広い画角で描画した画像を plumb_bob モデルで歪ませたものです。H.264 の映像は、その画像を実機用の補正（`rectify.hpp`）と同じ写像で戻してから符号化します。測定値がなければどちらも歪みなしです。校正の操作は [01　セットアップとデモ](../../User/RoboMaster-S1/01-drive.md) にあります。
- `sim/state` の `camera` は `camera/image_raw` に付けたレンズの設定です。`d` は `camera/image_raw` の歪み係数で、補正済みの `camera/image_color` には当てはまりません。歪みを付けていないときは `null` です。
- 描画の負荷を下げるには、SIM を起動する端末で `S1_SIM_CAMERA` を `幅x高さ@fps` の形（例 `640x360@10`）で指定します。幅と高さは偶数で 16～1920 × 16～1080、フレームレートは 1～50 です。ライブの SIM は物理計算と別のスレッドで等間隔に描画し、`s1 sim` の自動試験は結果を再現できるよう 50 Hz の物理計算に合わせて画像を取り出します。

SIM で再現していないことは、センサーの雑音・取付誤差・通信の遅れや欠落、温度・無線・純正サービス・キー操作の変化、実機のマイクの実際の音、H.264 エンコーダーの違い（実機は機体のハードウェア、SIM は libx264 で、画質とデータ量は一致しない）、ジンバルのモーター特性とファームウェアの制限です。物理モデルの詳細は [01 の第 9 節](01-s1-architecture.md) にあります。

## 05　機体内の画像入力（Native）

S1 の Native アプリ（`--backend native` でビルドし、機体内中継と一緒に配布するアプリ）は、H.264 に符号化する前のカラー画像と輝度画像を受け取れます。PC への画像転送はありません。カメラ内部の処理は [02　サービス構成と映像処理](02-s1-services.md)、配布物の構成は [12　Wi-Fi 配布と機体内実行](12-s1-deployment.md) にあります。

| io.yaml の信号名 | Native のトピック | 形式 | 作り方 |
|---|---|---|---|
| `camera_yuy2` | `/camera/image_yuy2` | 640 × 360、yuv422_yuy2、step 1280、460,800 バイト | GPU 縮小後の `camera/gal_yuy2`。2 画素で Y0 U Y1 V |
| `camera_gray` | `/camera/image_gray` | 640 × 360、mono8、step 640、230,400 バイト | `camera/gal_gray` をそのまま |
| `camera_patches` | `/camera/patches` | 320 × 30、mono8、step 320、9,600 バイト | 縮小画像を 40 列 × 30 行の区画に分け、各区画から 8 画素。区画 (i, j) の k 番目は縮小画像の (16i + k, 12j + 6)。添字は 0 始まり。明部検出専用の配置 |
| `camera_small` | `/camera/image_small` | 160 × 90、mono8、step 160、14,400 バイト | 4 × 4 画素の区画ごとに中央 2 × 2 画素を平均 |

`camera_yuy2` の型は `fixedsized_msgs/msg/FixedImage360pYuy2` です。機体内中継は Zenoh で受けた画素を LWRCL の `borrow_loaned_message()` が貸し出す領域へ 1 回コピーし、所有権を移して publish します。Native の送受信間では共有メモリ上の固定長データを参照し、CDR への変換と復元は行いません。アプリは `on_camera_yuy2_` で受信し、コールバックの終了後に画素への生ポインターを保持しないでください。

使う条件は次のとおりです。

- `relay.zenoh_to_native` にその信号名を書き、`--backend native` でビルド・配布します。どちらかが欠けるとエラーになります。
- 機体内中継は `camera/gal_gray` または `camera/gal_yuy2` を共有メモリで受け、信号ごとの画像形式と時刻を検査します。時刻が未来・重複・逆順のもの、200 ms より古いものは捨てます。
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

[sdk/examples/s1-ball-follow](../../../../sdk/examples/s1-ball-follow/motion.yaml) の `motion.yaml` は、カメラ画像でボールを追う一時実行用の構成です。操作手順は [RoboMaster S1 開発ガイド](../../User/RoboMaster-S1/00-start.md) にあります。

```mermaid
flowchart LR
  C["camera/gal_yuy2"] --> R["機体内中継"]
  J["joint_states"] --> R
  R -->|"camera/image_yuy2・joint_states"| A["Native アプリ"]
  A -->|"local/follow_rates"| R
  A -->|"leds/color"| R
  R -->|"ColorRGBA"| T
  R -->|"linear.x・linear.y・angular.x"| V["cmd_vel"]
  R -->|"angular.z・angular.y"| G["cmd_gimbal"]
  V & G --> T["s1_telemetry"]
```

| 項目 | 仕様 |
|---|---|
| 入力 | `camera_yuy2` と `joints`（`/joint_states`）。中継は `joint_states` の要素数 6 と関節名、数値の有限性、時刻（200 ms 以内）を検査する。HMAC 署名は検証しない |
| 点灯 | `led_color`（`/leds/color`、ColorRGBA）。RGB 各成分を 0～1 で送り、機体側が 8 ビットに丸めて全灯に適用する。通常は 100 ms 間隔で、点灯と消灯の切り替えは即時 |
| 出力 | `follow_rates`（`/local/follow_rates`、geometry_msgs/msg/TwistStamped）。中継が `linear.x`・`linear.y` を `cmd_vel` の前後・左右速度、`angular.x` を車体の `angular.z`、`angular.z` と `angular.y` を `cmd_gimbal` の `yaw_speed` と `pitch_speed` に変換する |
| 起動条件 | 中継は `S1_ONESHOT=1`（一時実行）のときだけ起動する。常駐登録では中継が起動せず、アプリも起動しない |
| 追従速度 | 並進は合成 1.5 m/s、車体旋回・ジンバル左右・上下は各 90°/s まで。各軸の指令はモデルが直接出力する |
| ゼロ指令にする条件 | 時刻の逆行・重複・未来、80 ms 超の遅延、非有限値、`linear.z` が 0 以外 |
| 指令の送り方 | `cmd_vel` は入力ごとに送る。`cmd_gimbal` のゼロは 3 回続けて送った後は省く |
| 走行許可 | PC は走行試験中だけ `BENCH_KEEP` で許可を更新する。許可 400 ms、車輪 200 ms、ジンバル 300 ms の監視は第 3 節のとおり |

### 画像入力と学習済みポリシー

[visual.py](../../../../sdk/examples/s1-ball-follow/visual.py) は MuJoCo または Isaac Lab から車体の姿勢を取得し、動く球をカメラに投影します。[backgrounds.py](../../../../sdk/examples/s1-ball-follow/backgrounds.py) が各環境に独立したカラー背景を用意します。俯瞰動画の S1 メッシュは記録の再生に使います。

[ImageActor](../../../../sdk/examples/s1-ball-follow/image_actor.py) は、画像とジンバル左右角から車体・ジンバル・LED の指令を直接学ぶ E2E ポリシーです。

| 段階 | 仕様 |
|---|---|
| 入力 | `yuy2` は uint8 [N, 360, 1280]。1 枚 460,800 バイト。`pan` は float32 [N]。実機では `joint_states.position[4]` のラジアン値 |
| 画像処理 | 8 × 8 画素ごとに平均化し、正規化した幅 80、高さ 45 の YUV 画像を生成 |
| 畳み込み | 1 × 1 で 12 チャンネル、3 × 3 で 12 チャンネル、1 × 1 で 1 チャンネル。最初の 2 層は ReLU。さらに 12 チャンネルの特徴に膨張率 2、3 の 3 × 3 畳み込みを順に適用し、各 8 チャンネルから 1 × 1 で得たスコアを加算 |
| 注意機構 | sigmoid の 2 乗を重みにして特徴 12、YUV 3、位置とその 2 乗の 4 成分を集約。重み総和の対数変換と左右角を加えて 21 成分 |
| 全結合層 | 64、48 ユニットの ReLU 層から 12 値を出力。左右を反転した特徴にも同じ重みを使い、方向の符号をそろえて平均する |
| `policy` | ジンバル左右・上下、前後、RGB、左右移動、車体旋回の 8 値、球の存在スコア、ログ用の正規化した中心 x、y と直径 |
| `commands` | 前後・左右（m/s）、車体旋回・ジンバル左右・上下（rad/s）、RGB（0～1）の順。存在スコアが 0 以下のときは全成分が 0 |

学習では合成マスクを使った注意機構の初期学習、模範指令による行動模倣、動く球の追従報酬を使う PPO を順に行います。PPO は平均化した画像を再利用し、学習可能な層を再計算します。位置・直径の予測値はログ表示専用です。

### 変換と機体内実行

[export.py](../../../../sdk/examples/s1-ball-follow/export.py) は `visual.json` から ONNX と C++ 用の重みを生成し、PyTorch・ONNX Runtime・C++ の生出力と実際の指令値を照合します。[follow.hpp](../../../../sdk/examples/s1-ball-follow/follow.hpp) では同じ畳み込みと全結合層を実行し、ネットワークの出力を tanh と単位変換で指令にします。並進は合成速度で正規化します。関節の可動端、通信異常、非常停止の監視は制御側で行います。

[motion.hpp](../../../../sdk/examples/s1-ball-follow/motion.hpp) は画像コールバック内で推論し、20 ms 周期の制御処理に判断結果を渡します。50 Hz は制御の設定値です。画像の到着頻度と実際の制御周波数は個別に測定します。

### 性能ログ

[timing.hpp](../../../../sdk/examples/s1-ball-follow/timing.hpp) の `perf` 行に制御周波数、処理した新規画像の周波数、アプリの CPU 使用率（1 コアで 100%）が出ます。中継とカメラ処理の CPU は含みません。時間の統計は項目ごとに直近最大 2,048 件の中央値、95 パーセンタイル、最大値、件数です。接尾辞 `_us` はマイクロ秒を表します。

| 項目 | 計測区間 |
|---|---|
| period | 制御処理の開始間隔 |
| fifo_to_callback | FIFO 読み取り完了から画像コールバック開始まで |
| detect_policy | 画像から指令候補を計算する時間 |
| fifo_to_policy | fifo_to_callback と detect_policy の合計 |
| fifo_to_control | FIFO 読み取り完了から制御側で画像を扱うまで |
| detect_policy_guard | 推論と制御判断の処理時間。タイマー待機を除く |
| fifo_to_decision | FIFO 読み取り完了から判断まで。露光やモーター応答を除く |

### 背景の生成と検証

試行ごとに背景専用の乱数生成器を初期化し、色と輝度勾配のある壁に最大 8 個の物体を重ねます。矩形・楕円・三角形の中心、寸法、角度、色と彩度を変えます。画像平面上で固定される背景なので、カメラの移動による視差はありません。球の投影マスクを正解とし、背景の色は正解に影響しません。YUY2 の画素対で片方だけ球に含まれるときは、球と背景の色差を等しく混ぜます。

PPO の各反復で各環境の背景を更新します。畳み込み層の初期学習と行動模倣でも背景を合成します。[refine.py](../../../../sdk/examples/s1-ball-follow/refine.py) は PPO の重みを初期値として、背景 24 枚と対応する球あり 24 枚の組で 3,200 回更新し、指令出力層を模範指令で調整します。最後に無地に近い背景や明るい青系の球を含む例で出力層を 1,800 回更新します。追加学習で物理シミュレーターを起動する必要はありません。

[background_test.py](../../../../sdk/examples/s1-ball-follow/background_test.py) は両エンジンのモデルを同一の CPU 生成画像で評価します。乱数シードは 985103 から 985126 まで、各 12 組です。球の中心の正解は投影マスクの重心です。別途、`play` は球のない背景での判定を `background_only` に、動く球の評価を `idle` と `policy` に記録します。

PC に中継ノードは置きません。入力は署名されていないため、信頼できる隔離ネットワークで使ってください。

## 07　関連

- 信号名と `io.yaml` の書き方: [io.yaml と信号](../../User/signals.md)
- 診断トピック `diagnostics` を配信するアプリ: [診断](../../User/diagnostics.md)
- 観測と記録: [05　Lichtblick での観測](05-s1-lichtblick.md)
- アプリの API と入出力: [07　ネイティブ SDK の API](07-s1-api.md)
- 信号の一覧（実装）: [signals.yaml](../../../../sdk/policy/signals.yaml)、中継の生成: [relay/build](../../../../sdk/robot/relay/build)、中継の検査: [guard.hpp](../../../../sdk/robot/relay/guard.hpp)
