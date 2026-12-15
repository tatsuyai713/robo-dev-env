# RoboMaster S1 ｜ ROS 2 と 3D SIM

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

ROS 2 アプリを同じトピックで SIM と実機に接続できます。PC で動く `s1_ros2` が SIM の運動計算または実機の Zenoh ゲートウェイと通信します。SIM は機体・USB・ADB・外部リポジトリがなくても動きます。

標準の表示には [Lichtblick と MCAP Navigator](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) を使用します。3D モデル、カメラ、四輪速度、IMU、診断状態を同じ画面で確認できます。RViz は明示的に指定した場合のみ起動します。

## 初回準備

Ubuntu 24.04、ROS 2 Jazzy Desktop、colcon、Python 3.12 の環境で確認しました。システムの Python で ROS 2、rmw_zenoh_cpp、xacro、NumPy、robot_state_publisher が使える状態にします。以下はリポジトリのルートから実行します。既存の S1 用 venv は依存パッケージを更新して使います。

```bash
sudo apt update
sudo apt install ros-jazzy-diagnostic-msgs ros-jazzy-image-transport ros-jazzy-ffmpeg-image-transport \
  ros-jazzy-ffmpeg-image-transport-msgs ros-jazzy-rosbag2-storage-mcap libegl1 libegl-mesa0
python3 -m venv dev-env/artifacts/s1-venv
dev-env/artifacts/s1-venv/bin/pip install -r sdk/robot/s1/ros2/requirements.txt
./sdk/s1 ros2 build
./sdk/s1 ros2 test
./sdk/s1 ros2 smoke
```

ビルド対象は sdk/robot/s1/ros2 内の 3 パッケージです。生成先は dev-env/artifacts/s1-ros2-jazzy で、S1_ROS_WS で変更できます。別の robomaster_msgs を含む環境は重ねないでください。smoke は専用の名前空間で SIM と TF を起動し、走行、停止、LED、画像、H.264 を自動確認します。

## Lichtblick の初回準備

Docker と Compose v2 を使います。開発環境を導入済みの場合は [Lichtblick の手順書](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) の更新手順に進みます。新品の開発環境では次を実行します。

```bash
./dev-env/scripts/run-dev setup
./sdk/s1 lichtblick prepare
./dev-env/scripts/run-dev gui
./sdk/s1 lichtblick test
```

## 3D モデルの材質とテクスチャ

[jeguzzi/robomaster_ros の S1 モデル](https://github.com/jeguzzi/robomaster_ros/tree/a8cdf42b5a7157fa3699eaa9dbb6ae021570c9c3/robomaster_description) を使用します。原本は robomaster_description/urdf と meshes に保存し、ビルド時に RViz 表示用の rviz_meshes を生成します。起動時に robomaster_s1.urdf.xacro を展開します。

通常表示では、DAE のゴムと樹脂を別の材質として扱い、車輪のボルト色をボルトだけに適用します。頂点の白黒マスクを表示色から除外し、拡散色を sRGB に変換します。上部コントローラーと左右のアンテナは原本の TOP_Base_Color.png を参照します。標準の RobotModel では法線マップによる凹凸は再現していません。形状、法線、UV、関節は原本のままです。

RViz 2 で材質を比較するときだけ、現在の SIM を終了し、`./sdk/s1 ros2 sim rviz:=true mesh_materials:=false` を実行します。この設定では Xacro の材質指定をそのまま使います。

## ROS 2 と Zenoh の接続

`./sdk/s1 ros2` は rmw_zenoh_cpp を選択します。sim と real を単独で実行した場合、ROS 2 用ルーターの既定の接続先は 127.0.0.1 の 7448 番です。Launcher が自動起動する実機用ルーターは既定で 7458 番です。既存ルーターを共有するときは router:=false を付けます。同時起動時は各系統で ROS_DOMAIN_ID と S1_ROS_PORT を分けてください。SIM 用に通常の ros2 コマンドを別端末で使う場合は次を実行します。

```bash
source /opt/ros/jazzy/setup.bash
source dev-env/artifacts/s1-ros2-jazzy/install/local_setup.bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
source sdk/robot/s1/ros2/zenoh.bash
```

実機の cmd_vel、cmd_wheels、leds/color は ROS 2 のシリアライズ済みデータを維持したまま、PC のローカル Zenoh ゲートウェイ（7447 番）から Wi-Fi の TLS 接続で S1 に渡します。Android 4.4 の Launcher が CDR を復号して機体 API を呼びます。ROS 2 のランタイムとルーターは PC 側で実行します。LED エフェクトと通知音は PC 側で SDK 要求に変換します。

## 機体上の C++ アプリとトピックで通信する

`launch` と `app-run` は PC の ROS 2 ルーターとブリッジを自動起動します。別のゲートウェイと `ros2 real` を停止してから実行してください。複数台を登録した場合は S1_ID で対象機を選びます。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 app-new my_s1_app
./sdk/s1 launch my_s1_app my_app --seconds 60
```

アプリは `RobotSDK::zenoh_pico` にリンクし、環境変数 `ZENOH_CONNECT` のループバック TCP 接続先を使います。Launcher がペアリング済み Wi-Fi の TLS 接続で Zenoh を PC のルーターまで中継します。PC 側の ROS 2 ノードも同じドメインとポートを使います。

テンプレートの `/s1_app` は `/sdk/raw` を 3 件受信すると `/user/hello` に 3 件送信して終了します。両方とも `std_msgs/msg/String` です。実機なしで同じトピックの送受信を検証するには `./sdk/tools/s1-topic-test` を実行します。この試験は専用のドメインとローカルルーターを使用します。

## SIM で走行する

一つ目の端末で次を実行します。Lichtblick と MCAP 記録を同時に起動します。画面や記録が不要なら代わりに `./sdk/s1 ros2 sim` を使います。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 lichtblick sim
```

二つ目の端末で同じドメインを選び、前進、点灯、位置確認を試します。実機と SIM は別の ROS_DOMAIN_ID に分けてください。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic pub -r 20 -t 20 /cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
./sdk/s1 ros2 topic pub -1 /leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.85, b: 1.0}'
./sdk/s1 ros2 topic echo /odom --once
```

車体は 4 m 四方の中央から開始します。MuJoCo は 2 ms 刻みで四輪の回転、メカナムの駆動力、車体の移動、壁との接触を計算します。通常の SIM は 50 Hz で IMU、オドメトリ、車輪とカメラの関節角を配信します。壁に接触すると現在の駆動指令を解除し、`/sdk/contact` に通知します。

カメラはジンバルの左右・上下の回転に追従し、640×360、10 fps で描画します。映像の処理には EGL と PyAV の libx264 が必要です。既存環境でも requirements.txt のインストールと ROS 2 ビルドを再実行してください。実機のカメラ校正、ローラー個々の接触、段差、転倒、センサー雑音は再現していません。バッテリーは簡易負荷モデルです。

## H.264 を受信して Lichtblick に表示する

SIM と実機はどちらも PC の `ros-jazzy-ffmpeg-image-transport` を使います。実機では `s1_ros2` が Zenoh の Annex B バイト列からフレームを組み立て、H.264 のまま ROS 2 に渡します。SIM は描画した画像を H.264 に符号化して同じトピックに送ります。

```mermaid
flowchart TD
  I["S1 カメラ NV12 1280×720"] -->|標準| A["Hantro H1 で H.264 符号化"]
  I -->|縮小時| V["Vivante GC320 で 640×360 に縮小"]
  V --> A
  A -->|Wi-Fi TLS| B["PC の Zenoh robot/s1/camera/h264"]
  B --> C["s1_ros2 でフレームを組み立て"]
  C --> D["camera/image_color/ffmpeg"]
  E["SIM の仮想カメラ → H.264"] --> D
  D --> F["s1_video_decoder → ffmpeg で復号"]
  F --> G["camera/image_color"]
  G --> H["Lichtblick の Image または画像処理ノード"]
```

`sim` と `real` は復号ノード `s1_video_decoder` を一緒に起動します。このノードは `image_transport::create_subscription` に transport 名 `ffmpeg` を指定し、復号した画像を `camera/image_color` に配信します。Lichtblick の Image は `/camera/image_color`、転送や圧縮記録には `/camera/image_color/ffmpeg` を選びます。独自の image_transport 購読ノードではベース名 `camera/image_color` と transport 名 `ffmpeg` を指定します。名前空間を設定した場合は、次の各トピック名の先頭にも付けてください。

実機を表示する場合は、次のどちらか一方を実行します。標準の 1280×720 では縮小処理を行いません。通信量を抑えたいときは 640×360 を指定します。両モードとも機体の Hantro H1 が圧縮し、PC 側で復号します。

```bash
./sdk/s1 lichtblick real --camera 120 --seconds 40
./sdk/s1 lichtblick real --camera 120 --camera-size 640x360 --seconds 40
```

SIM の起動中に別端末で確認します。実機の場合は起動時と同じ ROS_DOMAIN_ID と S1_ROS_PORT に変更します。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic type /camera/image_color/ffmpeg
./sdk/s1 ros2 topic echo /camera/image_color/ffmpeg --once --field encoding
./sdk/s1 ros2 topic echo /camera/image_color --once --field width
./sdk/s1 ros2 topic hz /camera/image_color
```

型は `ffmpeg_image_transport_msgs/msg/FFMPEGPacket`、encoding の先頭は `h264`、SIM の復号画像の幅は 640 です。周波数表示は Ctrl+C で終了します。圧縮トピックだけ届く場合は、`./sdk/s1 ros2 run image_transport list_transports` で ffmpeg の購読プラグインを確認し、次のキーフレームを待ちます。実機の枚数指定が終了した場合はゲートウェイと実機用 launch を再起動します。

### 実機を接続せずに受信を検証する

保存済みの S1 の Annex B ファイルを指定します。テストは PC 内だけで Zenoh と ROS 2 を起動し、H.264 を 4093 バイト単位で送り、圧縮パケットと復号画像を数えます。映像の終端を示す空の Zenoh サンプルで最後のフレームを取り出します。

```bash
./sdk/s1 ros2 video-test ./live.h264
```



## 縮小画像を使う機体上の NEON 推論

機体のカメラ処理を担当する SDK プロセスが、GPU の縮小結果を直接読みます。PC から有効にするには `--vision bright` を付けます。省略すると画像推論は実行されません。次の例はそれぞれ別のセッションで使います。最初は合成カラーバーで試せます。

```bash
./sdk/s1 wifi-gateway --ros2 --onboard-pattern 60 --vision bright --seconds 25
./sdk/s1 lichtblick real --camera 120 --vision bright --seconds 40 --no-record
./sdk/s1 lichtblick real --camera 120 --camera-size 640x360 --vision bright --seconds 40 --no-record
```

```mermaid
flowchart TD
  A["カメラ NV12 1280×720"] --> B["GC320 で 640×360 YUY2 に縮小"]
  A -->|720p 配信| C["Hantro H1"]
  B --> D["GPU 完了待ちとキャッシュ同期"]
  D -->|読み取り専用ビュー| E["ARM NEON で推論"]
  D -->|360p 配信時のみ 1 回コピー| C
  E --> F["推定位置・スコア・時間"]
  C --> G["H.264"]
  F --> H["Wi-Fi で同じフレーム番号とともに送信"]
  G --> H
  H --> I["PC の ROS 2 と Lichtblick"]
```

### コピー範囲とバッファー寿命

- 360p 配信では、FIFO の Y と UV を GPU 入力面に直接読み込みます。縮小結果はモデルとエンコーダーで共用し、H1 の専用メモリーに渡すときだけ 460,800 バイトをコピーします。
- 720p 配信では、FIFO から H1 入力に読み込んだ元の NV12 を保持します。画像推論が有効な場合だけ、GC320 の入力面にも 1,382,400 バイトをコピーします。配信映像の解像度は維持します。
- 両モードで、縮小画像から NEON への追加フレームコピーは 0 回です。GPU の書き込み完了を待ち、キャッシュを同期してから YUY2 の同じアドレスを CPU で読みます。推論終了後に次のフレームで再利用するため、ポインターは保持しません。RGB 変換、JPEG 経由の処理、モデル用画像の確保はありません。

### ROS 2 の出力

| トピック | 型 | 読み方 |
|---|---|---|
| /vision/bright_region | geometry_msgs/msg/PointStamped | 画像左上を原点とし、右向き x、下向き y を 0〜1 に正規化。z は 0 |
| /vision/confidence | std_msgs/msg/Float32 | 採用した領域の平均スコア。0 のフレームの座標は無効 |
| /vision/inference_us | std_msgs/msg/UInt32 | モデル関数の実行時間。縮小、圧縮、通信を除くマイクロ秒 |
| /vision/frame_index | std_msgs/msg/UInt32 | 撮影ごとに 0 から始まる連番 |
| /camera/image_color/ffmpeg | ffmpeg_image_transport_msgs/msg/FFMPEGPacket | 実機で圧縮した H.264 |
| /camera/image_color | sensor_msgs/msg/Image | PC の ffmpeg_image_transport による復号画像 |

位置の header.stamp は圧縮パケットと復号画像に共通の PC 受信時刻で、カメラの露光時刻とは異なります。Float32 と UInt32 にヘッダーはありません。厳密な画像との照合には PointStamped を使ってください。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /vision/bright_region --once
./sdk/s1 ros2 topic echo /vision/inference_us --once
```

### 学習例とモデルの変更

`sdk/robot/s1/vision/train.py` は合成した 12,000 個のパッチでロジスティック回帰を学習します。画像内の 40×30 か所で 8 画素ずつ、輝度の平均と隣接差を調べます。確率 0.8 以上のパッチが 3 個以上あるとき、確率で重み付けした重心を出力します。反射や白い壁も検出し、複数の明るい部分は合算されます。小さい光点を見落とすことがあります。物体の種類や実距離を判定するモデルではありません。

```bash
python3 -B sdk/robot/s1/vision/train.py --header /tmp/s1-weights.hpp
cmp /tmp/s1-weights.hpp sdk/robot/s1/vision/weights.hpp
python3 -B sdk/robot/s1/vision/test_model.py
sdk/tools/s1-vision-test "$(./sdk/s1 id)"
sdk/tools/s1-vision-test "$(./sdk/s1 id)" --camera-size 640x360
```

上の最初の 3 行は PC 内だけで実行できます。末尾の 2 行は実機のカメラを使います。

このサンプルの重みは SDK に組み込まれています。別のモデルでは SDK 内部の vision/model.cpp と weights.hpp を差し替え、640×360、1 行 1,280 バイトの YUY2 を読み取ります。出力の意味や形状が変わる場合は配信する ROS 2 の型も合わせて更新します。内部モデルの変更には Launcher の再ビルドと USB での更新が必要です。一般ユーザーアプリは Wi-Fi で配布し、Zenoh 上の ROS 2 トピックで結果を購読します。アプリに GPU メモリーやカメラのデバイスを公開する必要はありません。

## 車体と上部左右の LED を連動させる

`/leds/color` は車体4面と上部左右の全灯に同じ RGB を送ります。黒を指定すると消灯します。`/leds/effect` の既定値は mask=63、submask=255 です。6か所すべてを1回の指令で設定します。個別制御には車体のみが15、上部左が16、上部右が32です。上部は片側8灯で、submask の各ビットを使って選択できます。

次の例では全灯を青で毎秒2回点滅させ、2秒後に水色の常時点灯に戻します。

```bash
./sdk/s1 ros2 topic pub -1 /leds/effect robomaster_msgs/msg/LEDEffect \
  '{mask: 63, submask: 255, effect: 3, color: {b: 1.0}, t1: 0.25, t2: 0.25}'
sleep 2
./sdk/s1 ros2 topic pub -1 /leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.78, b: 0.78}'
```

SIM は起動時に全灯を水色にします。実機は起動時の指令を送りません。実機接続時の RViz はゲートウェイが送信に成功した表示設定から点灯状態を計算します。実際の発光や輝度は読み戻していません。

## 実機で計測する

[Wi-Fi Launcher の初回導入と復旧](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) を参照してください。`gateway` はペアリング済みの機体と Wi-Fi で通信します。`wifi-gateway` は `gateway --sensors --hz 20` に相当します。既存のゲートウェイは終了してから起動してください。


```bash
# 端末 A。ROS 2 ブリッジを同時に起動
./sdk/s1 wifi-gateway --ros2 --seconds 60 \
  --camera 90 --mic-camera-off --mic-seconds 10

# 端末 B。短い配信を逃さないようあらかじめ準備
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /camera/image_color --once --field width
./sdk/s1 ros2 topic echo /camera/audio_raw --once --field header
```

Lichtblick で表示して記録する場合は、先のゲートウェイを終了してから次を実行します。機体の撮影と録音はオプションを付けた場合だけ有効になります。ユーザーアプリや別のゲートウェイを同時に起動しないでください。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 lichtblick real --seconds 60 --camera 90 --mic-seconds 10
```

既定は車輪指令の計算のみです。LED と音の要求は実機に届きます。実出力は四輪を浮かせた低速診断用です。ROS 2 から Wi-Fi 経由で四輪を浮かせた短時間の回転と停止を確認しました。周囲の安全を確認し、端末 A は `./sdk/s1 gateway --sensors --bench --seconds 60` で起動します。映像・音声の送受信、ユーザーアプリ、外部ルーター、`--ros2` による自動起動は併用できません。端末 B は `./sdk/s1 ros2 real enable_drive:=true` を使います。接続先は tcp/127.0.0.1:7447 に限定されます。車体データが 150 ms 以上途切れた場合や速度指令が 180 ms 以上途切れた場合に停止を要求します。停止後は実機の静止と sdk/ack の結果を確認してください。

## 型付きの車体計測とウォッチドッグ

実機と SIM のどちらでも次のトピックを使えます。既定の QoS は Reliable、Keep Last 10 です。名前空間を指定した場合は各トピックの先頭に付けます。例えば `namespace:=s1` なら `/s1/sdk/wheels` です。

| トピック | ROS 2 の型 | 値の読み方 |
|---|---|---|
| `/sdk/wheels` | `sensor_msgs/msg/JointState` | 左前、右前、左後、右後の順。角度は rad、回転速度は rad/s。前進方向を正とし、角度は 1 回転で折り返す |
| `/sdk/wheel_speeds` | `robomaster_msgs/msg/WheelSpeeds` | ESC の回転速度から半径 0.05 m で換算した各輪の接線速度（m/s） |
| `/sdk/chassis` | `robomaster_msgs/msg/ChassisStatus` | `/state` と同じ静止、傾斜、持ち上げ、スリップ、衝撃などのフラグ |
| `/sdk/chassis_flags` | `std_msgs/msg/UInt32` | 車体状態の元の 32 ビット値 |
| `/sdk/buttons` | `sensor_msgs/msg/Joy` | `buttons` の添字は Linux のキーコード。確認した機体の GPIO キーは 264 と 265。押下 1、解放 0、未対応の添字は −1。配列長を確認してから参照する |
| `/sdk/watchdog` | `diagnostic_msgs/msg/DiagnosticArray` | 直近の車体計測と速度指令の経過時間、監視状態、停止要求回数、直近の理由 |
| `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | ウォッチドッグ、通信、ボタンの状態。受信待ち件数、未応答件数、タイムアウト累計、無効な入力件数、機体キューの廃棄数を含む |

実機で GPIO を読めない場合はボタンの配信を休止し、`/diagnostics` に理由を記録します。SIM の 2 つのキーは常時解放です。車輪と車体のトピックは計測フレームの受信時に更新し、診断は約 10 Hz で配信します。

`/sdk/watchdog` の `motion_age_ms` と `command_age_ms` は PC の単調時計で測定します。受信前は `unknown` です。車体計測が 150 ms を超えて途切れると `STALE` の `stale_motion`、500 ms で通信状態も `offline` になります。実出力モードでは古い計測値による走行を拒否します。最後の速度指令から 180 ms 経つと停止を要求し、`command_timeout` を記録します。`trips` は自動停止要求の累計です。次の有効な速度指令で警告は解除され、`last_trip` に前回の理由が残ります。物理的な停止は車輪の計測値と実機で確認してください。

```bash
# 起動中の実機用 Launcher の既定値。SIM では起動時と同じ値を指定する
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /sdk/watchdog --once
./sdk/s1 ros2 topic echo /diagnostics --once
./sdk/s1 ros2 topic echo /sdk/wheel_speeds --once
```

## トピックと単位

| 名前 | 内容 |
|---|---|
| cmd_vel | geometry_msgs/Twist。前進 x、左 y は m/s、反時計回り z は rad/s。各軸上限 0.15 m/s、0.4 rad/s |
| cmd_wheels | robomaster_msgs/WheelSpeeds。左前、右前、左後、右後の接線速度 m/s。半径 0.05 m で変換し各輪 4 rad/s に制限 |
| leds/color、leds/effect | std_msgs/ColorRGBA、robomaster_msgs/LEDEffect。RGB は 0〜1 |
| cmd_sound | robomaster_msgs/SpeakerCommand。成功音とド・ミ・ソの単発。SIM は要求の記録のみ |
| cmd_gimbal | robomaster_msgs/GimbalCommand。rad/s、5 Hz 以上で配信。ゲートウェイの --gimbal が必要 |
| blaster_led、blaster/fire_ir、blaster/fire_gel | robomaster_msgs/BlasterLED、std_msgs/Empty。発射はゲートウェイの --blaster が必要。詳細は API 一覧の第 26 節 |
| sdk/raw、user/hello | `std_msgs/msg/String`。計測 JSON とテンプレートからの挨拶 |
| connected、sdk/ack | 接続状態、指令の応答 JSON。実機の車輪出力は wheels.applied で確認 |
| imu、odom、battery、state | 慣性、位置と速度、電池、車体状態 |
| joint_states、joint_states_p | 四輪とカメラ向き。TF は odom → base_link → 各リンク |
| camera/image_color/ffmpeg | ffmpeg_image_transport_msgs/msg/FFMPEGPacket。H.264 の圧縮映像 |
| camera/image_color | sensor_msgs/msg/Image。ffmpeg_image_transport で復号した画像 |
| camera/image_h264 | robomaster_msgs/msg/H264Packet。既存アプリ向けの互換出力 |
| camera/audio_raw、sdk/encoders | 実機のマイクとエンコーダー情報。入力ストリームが必要 |
| sdk/contact、sim/markers | 接触情報、SIM の壁と表示灯 |

元の robomaster_ros から利用するメッセージ 9 種とモデルの出典、ライセンスは robomaster_msgs と robomaster_description に収録しました。互換範囲は上表の機能です。RViz 設定は s1_ros2/rviz/s1.rviz にあります。
