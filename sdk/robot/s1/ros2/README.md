# RoboMaster S1 の ROS 2 とシミュレーション

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

ROS 2 アプリは、同じトピックのまま SIM にも実機にも接続できます。PC で動く `s1_ros2` が、SIM の運動計算か、実機の Zenoh ゲートウェイのどちらかと通信する仕組みです。SIM は、機体、USB、ADB、外部リポジトリのどれがなくても動きます。

標準の表示には [Lichtblick と MCAP Navigator](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) を使います。3D モデル、カメラ、四輪速度、IMU、診断状態を一つの画面で見られます。RViz は、明示的に指定した場合だけ起動します。

## 初回準備

動作は Ubuntu 24.04、ROS 2 Jazzy Desktop、colcon、Python 3.12 の環境で確認しました。システムの Python から ROS 2、rmw_zenoh_cpp、xacro、NumPy、robot_state_publisher が使える状態にしておきます。以下のコマンドはリポジトリのルートから実行します。S1 用の venv がすでにある場合は、依存パッケージを更新してそのまま使います。

```bash
sudo apt update
sudo apt install ros-jazzy-diagnostic-msgs ros-jazzy-image-transport ros-jazzy-ffmpeg-image-transport \
  ros-jazzy-ffmpeg-image-transport-msgs ros-jazzy-rosbag2-storage-mcap libegl1 libegl-mesa0
python3 -m venv dev-env/artifacts/s1-venv
dev-env/artifacts/s1-venv/bin/pip install -r sdk/robot/s1/ros2/requirements.txt
s1 ros2 build
s1 ros2 test
s1 ros2 smoke
```

ビルドするのは sdk/robot/s1/ros2 内の 3 パッケージです。生成先は dev-env/artifacts/s1-ros2-jazzy で、S1_ROS_WS で変更できます。別の robomaster_msgs を含む環境は重ねないでください。smoke は、専用の名前空間で SIM と TF を起動し、走行、停止、LED、画像、H.264 を自動で検査します。

## Lichtblick の初回準備

Docker と Compose v2 を使います。開発環境を導入済みの場合は、[Lichtblick の手順書](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) の更新手順に進んでください。開発環境をまだ導入していない場合は、次を実行します。

```bash
./dev-env/scripts/run-dev setup
s1 lichtblick prepare
./dev-env/scripts/run-dev gui
s1 lichtblick test
```

## 3D モデルの材質とテクスチャ

[jeguzzi/robomaster_ros の S1 モデル](https://github.com/jeguzzi/robomaster_ros/tree/a8cdf42b5a7157fa3699eaa9dbb6ae021570c9c3/robomaster_description) を使っています。原本は robomaster_description/urdf と meshes に保存してあり、ビルド時に RViz 表示用の rviz_meshes を生成します。robomaster_s1.urdf.xacro は起動時に展開します。

通常表示では、DAE のゴムと樹脂を別の材質として扱い、車輪のボルト色はボルトだけに適用します。また、頂点の白黒マスクを表示色から除外し、拡散色を sRGB に変換します。上部コントローラーと左右のアンテナは、原本の TOP_Base_Color.png を参照します。標準の RobotModel では、法線マップによる凹凸は再現していません。形状、法線、UV、関節は原本のままです。

RViz 2 で材質を比べたいときだけ、現在の SIM を終了してから `s1 ros2 sim rviz:=true mesh_materials:=false` を実行します。この設定では、Xacro の材質指定をそのまま使います。

## ROS 2 と Zenoh の接続

`s1 ros2` は rmw_zenoh_cpp を選択します。sim と real を単独で実行した場合、ROS 2 用ルーターの既定の接続先は `127.0.0.1:7448` です。Launcher が起動する実機用ルーターは既定で 7458 番を使います。既存のルーターを共有するときは router:=false を付けます。複数の系統を同時に起動するときは、系統ごとに ROS_DOMAIN_ID と S1_ROS_PORT を分けてください。SIM に対して通常の ros2 コマンドを別の端末から使う場合は、その端末で次を実行します。

```bash
source /opt/ros/jazzy/setup.bash
source dev-env/artifacts/s1-ros2-jazzy/install/local_setup.bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
source sdk/robot/s1/ros2/zenoh.bash
```

実機の cmd_vel、cmd_wheels、leds/color は、ROS 2 のシリアライズ済みデータのまま、PC のローカル Zenoh ゲートウェイ（7447 番）から Wi-Fi の TLS 接続で S1 に渡します。S1 では Android 4.4 の Launcher が CDR を復号して機体 API を呼びます。ROS 2 のランタイムとルーターは PC 側で動かします。LED エフェクトと通知音は、PC 側で SDK 要求に変換します。

## 機体上の C++ アプリとトピックで通信する

### 標準の ROS 2 コマンドで確認する

ROS 2 Jazzy の `rmw_zenoh_cpp` からも、LWRCL が ROS 2 互換の型で配信するトピックを検出・購読できます。バックエンドの選択だけでは、マルチキャスト探索が無効な設定や、異なるドメインのノードには接続できません。

開発コンテナの新しい Bash で次を実行します。最初の 1 行は ROS 2 環境、Zenoh の peer モード、マルチキャスト探索、実機のドメインを設定します。設定はその端末だけで有効です。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
ros2 topic echo /diagnostics --once
```

Microduck では 1 行目を `source /sdk/tools/peer-ros2.bash duck` に変更します。S1 はドメイン 78、Microduck は 0 を使います。`--no-daemon` は別の通信設定で起動済みの ROS 2 デーモンを使わずに探索します。SIM には別の端末を使ってください。

Wi-Fi のマルチキャストが WSL や Docker の境界を越えない場合、S1 の起動時に表示された Wi-Fi 側のアドレスを `export ROBOT_ZENOH_PEER=192.168.1.23:17678` のように設定し、再度 source します。自動探索に戻すには `unset ROBOT_ZENOH_PEER` を実行して再度 source します。機体の選択操作は通信を分離しないため、同じネットワーク・ドメインの他機体も探索対象になります。

#### peer-ros2.bash が変更する設定

`source` は現在の Bash に設定を読み込みます。機体への書き込みやルーターの起動は行いません。設定はその端末と、そこから起動するプロセスに引き継がれます。通常の SIM 用設定に戻すには新しい端末を開きます。

S1 を ROS 2 Jazzy で自動探索する場合、スクリプトを使わず次のコマンドを実行しても同じ接続設定になります。Microduck ではドメイン番号を 0 に変更します。

```bash
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=78
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export ZENOH_ROUTER_CHECK_ATTEMPTS=-1
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=true;scouting/multicast/interface="auto";listen/endpoints=["tcp/0.0.0.0:0"];connect/endpoints=[]'
```

| 設定 | 動作 |
|---|---|
| ROS 2 の setup.bash | ROS 2 のコマンドとライブラリを読み込みます。スクリプトは ROS_DISTRO が設定済みならそのディストリビューションを使い、未設定なら jazzy を使います。 |
| ROS_DOMAIN_ID | S1 は 78、Microduck は 0。機体のノードと同じ ROS 2 ドメインを使います。 |
| RMW_IMPLEMENTATION | ROS 2 の通信に rmw_zenoh_cpp を選びます。 |
| ZENOH_ROUTER_CHECK_ATTEMPTS | −1 にして ROS 2 起動時のルーター確認を省きます。 |
| unset | 別の端末設定から引き継いだ固定ルーターやセッション設定ファイルの指定を解除します。 |
| mode と scouting | peer として参加し、自動選択したネットワークインターフェースでマルチキャスト探索を有効にします。 |
| listen/endpoints | PC 側の全 IPv4 インターフェースで TCP 接続を受け付けます。末尾の 0 は OS が空きポートを選ぶ指定です。信頼できるネットワークで使ってください。 |
| connect/endpoints | 自動探索時は接続先を固定しません。 |

**接続先を直接指定する場合**　スクリプトは `ROBOT_ZENOH_PEER` にホスト名または IPv4 アドレスとポートが設定されていると、自動探索用の設定を次の内容に置き換えます。マルチキャスト探索と PC 側の待ち受けを無効にし、PC から指定先へ TCP で接続します。次のアドレスは例です。

```bash
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=false;listen/endpoints=[];connect/endpoints=["tcp/192.168.1.23:17678"]'
```

**設定を確認するには**　次のコマンドで現在の値を表示できます。

```bash
printenv ROS_DOMAIN_ID RMW_IMPLEMENTATION ZENOH_ROUTER_CHECK_ATTEMPTS ZENOH_CONFIG_OVERRIDE
```

## SIM で走行する

一つ目の端末で次を実行すると、Lichtblick と MCAP 記録が同時に起動します。画面や記録が要らなければ、代わりに `s1 ros2 sim` を使います。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
s1 lichtblick sim
```

二つ目の端末に SIM と同じドメインを設定し、前進、LED の点灯、位置表示を試します。実機と SIM を同時に使う場合は、それぞれに別の `ROS_DOMAIN_ID` を設定してください。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
s1 ros2 topic pub -r 20 -t 20 /sim/cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
s1 ros2 topic pub -1 /sim/leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.85, b: 1.0}'
s1 ros2 topic echo /sim/odom --once
```

車体は 4 m 四方の領域の中央から走り始めます。MuJoCo は 2 ms 刻みで、四輪の回転、メカナムの駆動力、車体の移動、壁との接触を計算します。通常の SIM は、IMU、オドメトリ、車輪とカメラの関節角を 50 Hz で配信します。車体が壁に接触すると、SIM は現在の駆動指令を解除し、`/sim/sdk/contact` に通知します。

カメラはジンバルの左右、上下の回転に追従し、640×360、10 fps で描画します。映像の処理には EGL と PyAV の libx264 が必要なので、既存の環境でも requirements.txt のインストールと ROS 2 ビルドをやり直してください。実機のカメラ校正、ローラー個々の接触、段差、転倒、センサー雑音は再現していません。バッテリーは簡易的な負荷モデルです。

## H.264 を受信して Lichtblick に表示する

SIM でも実機でも、PC の `ros-jazzy-ffmpeg-image-transport` を使います。実機の場合は、`s1_ros2` が Zenoh の Annex B バイト列からフレームを組み立て、H.264 のまま ROS 2 に渡します。SIM の場合は、描画した画像を H.264 に符号化して同じトピックに送ります。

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

`sim` と `real` は、復号ノード `s1_video_decoder` も一緒に起動します。このノードは `image_transport::create_subscription` に transport 名 `ffmpeg` を指定して購読し、復号した画像を `camera/image_color` に配信します。Lichtblick の Image には `/camera/image_color` を、転送や圧縮記録には `/camera/image_color/ffmpeg` を選びます。image_transport の購読ノードを自分で書く場合は、ベース名に `camera/image_color`、transport 名に `ffmpeg` を指定します。名前空間を設定した場合は、次の各トピック名の先頭にも付けてください。

実機の映像を表示する場合は、次のどちらか一方を実行します。標準の 1280×720 では縮小処理をしません。通信量を抑えたいときは 640×360 を指定します。どちらのモードでも、機体の Hantro H1 が圧縮し、PC 側で復号します。

```bash
s1 lichtblick real --camera 120 --seconds 40
s1 lichtblick real --camera 120 --camera-size 640x360 --seconds 40
```

受信できているかどうかは、SIM の起動中に別の端末で次のように調べます。実機の場合は、ROS_DOMAIN_ID と S1_ROS_PORT を起動時と同じ値に変更します。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
s1 ros2 topic type /camera/image_color/ffmpeg
s1 ros2 topic echo /camera/image_color/ffmpeg --once --field encoding
s1 ros2 topic echo /camera/image_color --once --field width
s1 ros2 topic hz /camera/image_color
```

型が `ffmpeg_image_transport_msgs/msg/FFMPEGPacket`、encoding の先頭が `h264`、SIM の復号画像の幅が 640 と表示されれば正常です。周波数表示は Ctrl+C で終了します。圧縮トピックだけが届いて復号画像が出ない場合は、`s1 ros2 run image_transport list_transports` で ffmpeg の購読プラグインがあることを確かめ、次のキーフレームを待ちます。実機で、指定した枚数の配信が終わった場合は、ゲートウェイと実機用 launch を再起動します。

### 実機を接続せずに受信を検証する

引数には、保存済みの S1 の Annex B ファイルを指定します。このテストは PC 内だけで Zenoh と ROS 2 を起動し、H.264 を 4093 バイト単位で送って、圧縮パケットと復号画像を数えます。最後のフレームは、映像の終端を示す空の Zenoh サンプルで取り出します。

```bash
s1 ros2 video-test ./live.h264
```



## 縮小画像を使う機体上の NEON 推論

この推論では、機体のカメラ処理を担当する SDK プロセスが、GPU の縮小結果を直接読みます。PC から有効にするには `--vision bright` を付けます。省略すると画像推論は実行されません。次の例は、それぞれ別のセッションで使います。最初は合成カラーバーで試せます。

```bash
s1 wifi-gateway --ros2 --onboard-pattern 60 --vision bright --seconds 25
s1 lichtblick real --camera 120 --vision bright --seconds 40 --no-record
s1 lichtblick real --camera 120 --camera-size 640x360 --vision bright --seconds 40 --no-record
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
- どちらのモードでも、縮小画像から NEON への追加フレームコピーは 0 回です。GPU の書き込み完了を待ち、キャッシュを同期してから、YUY2 の同じアドレスを CPU で読みます。このバッファーは推論が終わると次のフレームで再利用するため、ポインターは保持しません。RGB 変換、JPEG 経由の処理、モデル用画像の確保はありません。

### ROS 2 の出力

| トピック | 型 | 読み方 |
|---|---|---|
| /vision/bright_region | geometry_msgs/msg/PointStamped | 画像左上を原点とし、右向き x、下向き y を 0〜1 に正規化。z は 0 |
| /vision/confidence | std_msgs/msg/Float32 | 採用した領域の平均スコア。0 のフレームの座標は無効 |
| /vision/inference_us | std_msgs/msg/UInt32 | モデル関数の実行時間。縮小、圧縮、通信を除くマイクロ秒 |
| /vision/frame_index | std_msgs/msg/UInt32 | 撮影ごとに 0 から始まる連番 |
| /camera/image_color/ffmpeg | ffmpeg_image_transport_msgs/msg/FFMPEGPacket | 実機で圧縮した H.264 |
| /camera/image_color | sensor_msgs/msg/Image | PC の ffmpeg_image_transport による復号画像 |

位置の header.stamp は圧縮パケットと復号画像に共通の PC 受信時刻で、カメラの露光時刻とは異なります。Float32 と UInt32 にはヘッダーがないので、画像と厳密に照合したいときは PointStamped を使ってください。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
s1 ros2 topic echo /vision/bright_region --once
s1 ros2 topic echo /vision/inference_us --once
```

### 学習例とモデルの変更

`sdk/robot/s1/vision/train.py` は合成した 12,000 個のパッチでロジスティック回帰を学習します。画像内の 40×30 か所で 8 画素ずつ、輝度の平均と隣接差を調べます。確率 0.8 以上のパッチが 3 個以上あるとき、確率で重み付けした重心を出力します。このモデルは反射や白い壁も検出し、明るい部分が複数あると合算します。逆に、小さい光点は見落とすことがあります。物体の種類や実距離を判定するモデルではありません。

```bash
python3 -B sdk/robot/s1/vision/train.py --header /tmp/s1-weights.hpp
cmp /tmp/s1-weights.hpp sdk/robot/s1/vision/weights.hpp
python3 -B sdk/robot/s1/vision/test_model.py
sdk/tools/s1-vision-test "$(s1 id)"
sdk/tools/s1-vision-test "$(s1 id)" --camera-size 640x360
```

上の最初の 3 行は PC 内だけで実行できます。末尾の 2 行は実機のカメラを使います。

このサンプルの重みは SDK に組み込まれています。別のモデルを使う場合は、SDK 内部の vision/model.cpp と weights.hpp を差し替え、640×360、1 行 1,280 バイトの YUY2 を読み取るようにします。出力の意味や形状が変わる場合は、配信する ROS 2 の型も合わせて更新します。内部モデルを変更するには、Launcher の再ビルドと USB での更新が必要です。一方、一般のユーザーアプリは Wi-Fi で配布し、結果は Zenoh 上の ROS 2 トピックで購読します。アプリに GPU メモリーやカメラのデバイスを公開する必要はありません。

## 車体と上部左右の LED を連動させる

`/leds/color` は、車体 4 面と上部左右の全灯に同じ RGB を送ります。黒を指定すると消灯します。`/leds/effect` の既定値は mask=63、submask=255 で、6 か所すべてを 1 回の指令で設定します。個別に制御する場合の mask は、車体のみが 15、上部左が 16、上部右が 32 です。上部は片側 8 灯で、submask の各ビットを使って選択できます。

次の例では、全灯を青で毎秒 2 回点滅させ、2 秒後に水色の常時点灯に戻します。

```bash
s1 ros2 topic pub -1 /leds/effect robomaster_msgs/msg/LEDEffect \
  '{mask: 63, submask: 255, effect: 3, color: {b: 1.0}, t1: 0.25, t2: 0.25}'
sleep 2
s1 ros2 topic pub -1 /leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.78, b: 0.78}'
```

SIM は起動時に全灯を水色にします。実機では、起動時の指令を送りません。実機に接続しているときの RViz は、ゲートウェイが送信に成功した表示設定から点灯状態を計算して表示します。実際の発光や輝度を読み戻しているわけではありません。

## 実機で計測する

導入手順は [Wi-Fi Launcher の初回導入と復旧](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) を見てください。`gateway` は、ペアリング済みの機体と Wi-Fi で通信します。`wifi-gateway` は `gateway --sensors --hz 20` に相当します。既存のゲートウェイがあれば、終了してから起動してください。


```bash
# 端末 A。ROS 2 ブリッジを同時に起動
s1 wifi-gateway --ros2 --seconds 60 \
  --camera 90 --mic-camera-off --mic-seconds 10

# 端末 B。短い配信を逃さないようあらかじめ準備
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
s1 ros2 topic echo /camera/image_color --once --field width
s1 ros2 topic echo /camera/audio_raw --once --field header
```

Lichtblick で表示して記録する場合は、先のゲートウェイを終了してから次を実行します。機体の撮影と録音はオプションを付けた場合だけ有効になります。ユーザーアプリや別のゲートウェイを同時に起動しないでください。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
s1 lichtblick real --seconds 60 --camera 90 --mic-seconds 10
```

既定では、車輪指令は計算するだけです。一方、LED と音の要求は実機に届きます。車輪の実出力は、四輪を浮かせて行う低速の診断用です。四輪を浮かせた状態で、ROS 2 から Wi-Fi 経由で短時間回転させて停止するところまでは確認済みです。実出力を行うときは、周囲の安全を確かめたうえで、端末 A を `s1 gateway --sensors --bench --seconds 60` で起動します。このとき、映像・音声の送受信、ユーザーアプリ、外部ルーター、`--ros2` による自動起動は併用できません。端末 B では `s1 ros2 real enable_drive:=true` を使います。接続先は tcp/127.0.0.1:7447 に限定されます。車体データが 150 ms 以上途切れた場合や、速度指令が 180 ms 以上途切れた場合は、停止を要求します。停止後は、実機が静止していることと sdk/ack の結果を確かめてください。

## 型付きの車体計測とウォッチドッグ

次のトピックは、実機と SIM のどちらでも使えます。既定の QoS は Reliable、Keep Last 10 です。名前空間を指定した場合は、各トピックの先頭に付けます。例えば `namespace:=s1` なら `/s1/sdk/wheels` になります。

| トピック | ROS 2 の型 | 値の読み方 |
|---|---|---|
| `/sdk/wheels` | `sensor_msgs/msg/JointState` | 左前、右前、左後、右後の順。角度は rad、回転速度は rad/s。前進方向を正とし、角度は 1 回転で折り返す |
| `/sdk/wheel_speeds` | `robomaster_msgs/msg/WheelSpeeds` | ESC の回転速度から半径 0.05 m で換算した各輪の接線速度（m/s） |
| `/sdk/chassis` | `robomaster_msgs/msg/ChassisStatus` | `/state` と同じ静止、傾斜、持ち上げ、スリップ、衝撃などのフラグ |
| `/sdk/chassis_flags` | `std_msgs/msg/UInt32` | 車体状態の元の 32 ビット値 |
| `/sdk/buttons` | `sensor_msgs/msg/Joy` | `buttons` の添字は Linux のキーコード。確認した機体の GPIO キーは 264 と 265。押下 1、解放 0、未対応の添字は −1。配列長を確認してから参照する |
| `/sdk/watchdog` | `diagnostic_msgs/msg/DiagnosticArray` | 直近の車体計測と速度指令の経過時間、監視状態、停止要求回数、直近の理由 |
| `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | ウォッチドッグ、通信、ボタンの状態。受信待ち件数、未応答件数、タイムアウト累計、無効な入力件数、機体キューの廃棄数を含む |

実機で GPIO を読めない場合は、ボタンの配信を休止し、`/diagnostics` に理由を記録します。SIM では、2 つのキーは常に解放の状態です。車輪と車体のトピックは計測フレームを受信したときに更新し、診断は約 10 Hz で配信します。

`/sdk/watchdog` の `motion_age_ms` と `command_age_ms` は、PC の単調時計で測定した値です。受信前は `unknown` になります。車体計測が 150 ms を超えて途切れると `STALE` の `stale_motion` になり、500 ms で通信状態も `offline` になります。実出力モードでは、古い計測値による走行を拒否します。また、最後の速度指令から 180 ms 経つと停止を要求し、`command_timeout` を記録します。`trips` は自動停止要求の累計です。警告は次の有効な速度指令で解除されますが、`last_trip` には前回の理由が残ります。車輪が物理的に止まったかどうかは、車輪の計測値と実機を見て確かめてください。

```bash
# 起動中の実機用 Launcher の既定値。SIM では起動時と同じ値を指定する
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
s1 ros2 topic echo /sdk/watchdog --once
s1 ros2 topic echo /diagnostics --once
s1 ros2 topic echo /sdk/wheel_speeds --once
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

元の robomaster_ros から利用するメッセージ 9 種とモデルの出典、ライセンスは robomaster_msgs と robomaster_description に収録しました。互換性があるのは、上の表に挙げた機能の範囲です。RViz の設定は s1_ros2/rviz/s1.rviz にあります。
