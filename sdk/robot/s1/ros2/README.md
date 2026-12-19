# RoboMaster S1 の ROS 2 とシミュレーション

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

このディレクトリには PC 側の SIM と ROS 2 の表示用リソースがあります。実機は [機体内のノード](../onboard/main.cpp) が計測値を直接配信します。トピックの先頭は SIM が `/sim`、実機が `/s1_シリアル番号` です。

## 初回準備

[ユーザーガイド](../../../../docs/MD/User/RoboMaster-S1/01-drive.md) の手順で開発デスクトップを起動し、KDE または VS Code の開発コンテナ内で実行します。

```bash
s1 ros2 build
s1 ros2 test
s1 ros2 smoke
s1 lichtblick prepare
```

ROS 2 Jazzy と colcon、rmw_zenoh_cpp、xacro、ffmpeg_image_transport は開発イメージに含まれます。ビルド結果は標準で `/robo-dev-env/dev-env/artifacts/s1-ros2-container-jazzy/` に保存されます。表示と記録については [Lichtblick と MCAP Navigator](../../../../docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) を参照してください。

## 3D モデルの材質とテクスチャ

[jeguzzi/robomaster_ros の S1 モデル](https://github.com/jeguzzi/robomaster_ros/tree/a8cdf42b5a7157fa3699eaa9dbb6ae021570c9c3/robomaster_description) を使っています。原本は robomaster_description/urdf と meshes に保存してあり、ビルド時に RViz 表示用の rviz_meshes を生成します。robomaster_s1.urdf.xacro は起動時に展開します。

通常表示では、DAE のゴムと樹脂を別の材質として扱い、車輪のボルト色はボルトだけに適用します。また、頂点の白黒マスクを表示色から除外し、拡散色を sRGB に変換します。上部コントローラーと左右のアンテナは、原本の TOP_Base_Color.png を参照します。標準の RobotModel では、法線マップによる凹凸は再現していません。形状、法線、UV、関節は原本のままです。

RViz 2 で材質を比べたいときだけ、現在の SIM を終了してから `s1 ros2 sim rviz:=true mesh_materials:=false` を実行します。この設定では、Xacro の材質指定をそのまま使います。

### ROS 2 で機体のノードを確認する

S1、Microduck、SIM は ROS 2 の既定ドメイン（0）を使います。`ROS_DOMAIN_ID` の設定は不要です。 S1 の機体は `/s1_<シリアル番号>/`、S1 の SIM は `/sim/` で区別します。同じドメインでも、Zenoh の接続先が異なると相互に探索できません。

開発デスクトップの端末で、機体の種類に応じて一覧を確認します。

```bash
s1 topic list
duck topic list
```

標準の ROS 2 CLI で確認する場合は、新しい Bash 端末で次を実行します。Microduck の場合は 1 行目の末尾を `duck` に替えます。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 node list --no-daemon
ros2 topic list --no-daemon -t
```

`peer-ros2.bash` は `rmw_zenoh_cpp` を選び、S1 はペアリング先とアプリの登録ポート、Microduck は実行時・登録時に保存した接続先を使います。ドメインは変更しません。以前の端末で値が設定されている場合は `unset ROS_DOMAIN_ID` を実行します。コンテナ起動時の環境に旧設定がある場合は、更新後の Compose 設定でコンテナを再作成してください。

## SIM で走行する

一つ目の端末で次を実行すると、Lichtblick と MCAP 記録が同時に起動します。画面や記録が要らなければ、代わりに `s1 ros2 sim` を使います。

```bash
s1 lichtblick sim
```

二つ目の端末に SIM と同じドメインを設定し、前進、LED の点灯、位置表示を試します。実機と SIM は名前空間で区別します。

```bash
s1 ros2 topic pub -r 20 -t 20 /sim/cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
s1 ros2 topic pub -1 /sim/leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.85, b: 1.0}'
s1 ros2 topic pub -r 20 -t 40 /sim/cmd_gimbal robomaster_msgs/msg/GimbalCommand \
  '{yaw_speed: 0.2}'
s1 ros2 topic echo /sim/joint_states --once
s1 ros2 topic echo /sim/odom --once
```

車体は 4 m 四方の領域の中央から走り始めます。MuJoCo は 2 ms 刻みで、四輪の回転、メカナムの駆動力、車体の移動、壁との接触を計算します。通常の SIM は、IMU、オドメトリ、車輪とジンバルの関節角を 50 Hz で配信します。`joint_states` には四輪に続いて `gimbal_joint`（左右）と `blaster_joint`（上下）が入ります。`cmd_gimbal` の `yaw_speed` は左、`pitch_speed` は砲身が下がる側が正で、単位は rad/s です。車体が壁に接触すると、SIM は現在の駆動指令を解除し、`/sim/sdk/contact` に通知します。

四輪、IMU、電池、マイク、OS の情報と、`cmd_vel` などの指令は、実機の配信プログラムを PC 用にビルドした `s1_onboard` が処理します。実機側のソースを変更したときは、`s1 ros2 build` で作り直してください。

カメラはジンバルの左右、上下の回転に追従し、実機と同じ 1280×720、30 fps で描画します。校正値がないときのカメラは焦点距離 640 px（1280×720、水平画角 90°）の理想ピンホールで、位置と向きはロボットモデルの `camera_optical_link`（床から 0.235 m、光軸は砲身より 2.4° 上）と同じです。起動前に `export S1_SIM_CAMERA=640x360@10` を設定すると負荷を下げられます。映像の処理には EGL と PyAV の libx264 が必要なので、既存の環境でも requirements.txt のインストールと ROS 2 ビルドをやり直してください。実機のカメラ校正、ローラー個々の接触、段差、転倒、センサー雑音は再現していません。バッテリーは簡易的な負荷モデルです。

### ボールのある SIM（ボール追従の例題の確認）

起動する端末で `export S1_SIM_WORLD=ball` を設定するか、`s1 ros2 sim world:=ball` を実行すると、[ボール追従の学習](../../../training/ball-follow/visual.py) と同じ半径 5 cm、同じ 6 色のボールが車体の前の床に置かれます。壁は無彩色の灰色になり、色付きのパネルはなくなります。照明はほぼ均一で、カメラ側を向いたボールの面は学習と同じ色（BT.601 の YUV）で写ります。設定しなければ従来の SIM（`arena`）のままです。`s1 sim`（`s1 project start --sim`）でも、同じ端末で設定した環境変数を SIM が引き継ぎます。

| 環境変数 | 値（既定） |
|---|---|
| `S1_SIM_BALL` | `static`（止まる）、`circle`（`S1_SIM_BALL_AT` を中心に左回り）、`line`（`S1_SIM_BALL_AT` から左右に往復）。既定 `static` |
| `S1_SIM_BALL_AT` | ボールの位置、または経路の中心。odom 座標 `X,Y`（m）。既定 `0.8,0` |
| `S1_SIM_BALL_SPAN` | 円の半径、または往復の片側の長さ（m）。既定 `0.3` |
| `S1_SIM_BALL_SPEED` | 経路上の速さ（m/s）。既定 `0.15` |
| `S1_SIM_BALL_COLOR` | `red`、`green`、`blue`、`yellow`、`magenta`、`cyan`、または `R,G,B`。既定 `red` |

ボールの位置は SIM の時刻だけで決まり、物理計算の刻みごとに更新します。車体とは接触しません。SIM だけのトピック `sim/ball`（`geometry_msgs/msg/PointStamped`、frame `sim/odom`）が正解の位置です。ボール追従の学習は、この SIM と同じカメラの模型で画像を作ります。値はすべて [optics.py](../../../training/ball-follow/optics.py) にあります。焦点距離は 640×360 の画像で 320 px（水平画角約 90°）、カメラの位置と向きはロボットモデルの `camera_optical_link` と同じ（ジンバルの上下の回転軸より前と上、光軸は 2.38° 上向き）、ボールは半径 0.05 m で床に置きます。この焦点距離は校正した値ではありません。根拠は、実機の記録 1 コマに写った砲身の先端の位置と大きさです（`optics.py` のコメント）。レンズのゆがみも再現していません。ジンバルの下向きの限界は 20° なので、床のボールを画面の中央に捉えられるのは、車体の中心から約 0.58 m より遠いときだけです（`optics.py` のコメント。学習が扱う距離と止まる距離も `optics.py` の定数です）。この変更より前に学習した結果は、焦点距離 480 px と浮いたボールで学習していたため、ボールに近づきすぎて止まります。学習をやり直してください（[10　認識と行動計画を 2 つのノードで動かす](../../../../docs/MD/User/RoboMaster-S1/10-ball-pair.md)）。

## SIM の H.264 と ROS 2 の計測

上の SIM を起動したまま、別の開発コンテナ端末で次を確認します。

```bash
s1 ros2 topic type /sim/camera/image_color
s1 ros2 topic echo /sim/camera/image_color --once --field format
s1 ros2 topic echo /sim/camera/image_raw --once --field encoding
s1 ros2 topic echo /sim/camera/image_decoded --once --field width
s1 ros2 topic echo /sim/sdk/wheels --once
s1 ros2 topic echo /sim/imu --once
s1 ros2 topic echo /sim/diagnostics --once
```

`camera/image_color` は実機と同じ `foxglove_msgs/msg/CompressedVideo`（H.264）、`camera/image_raw` は NV12 です。SIM だけの `camera/image_decoded` は、購読している間だけ `camera/image_color/ffmpeg`（`ffmpeg_image_transport_msgs/msg/FFMPEGPacket`）を BGR8 に復号します。復号画像が出ない場合は `s1 ros2 run image_transport list_transports` で ffmpeg の購読プラグインを確認し、次のキーフレームを待ちます。車輪角は rad、角速度は rad/s です。

カメラの配信は実機の `s1_camera`（`onboard/preview.hpp`）そのものです。`camera/image_raw`、`camera/image_color`、`camera/gal_yuy2`、`camera/gal_gray`、`camera/image_yuy2`（`fixedsized_msgs/msg/FixedImage360pYuy2`、LWRCL アプリの `camera_yuy2`）を実機と同じ型、QoS、frame_id、時刻、購読者がいるときだけの描画で出します。描画はドライバーが実機のカメラ HAL の代わりに行います。640×360 YUY2 は実機の GC320 縮小の近似（2×2 平均）です。`S1_SIM_CAMERA` で 1280×720 以外にすると `s1_camera` は動かず、`camera/image_raw` と `camera/image_color` だけを Python が出します。

## 実機で計測する

SIM を Ctrl+C で終了します。機体の登録後は Wi-Fi で実機のノードを直接購読できます。

```bash
s1 id
s1 topic list -t
s1 lichtblick real --seconds 60
```

[機体のトピック一覧](../../../../docs/MD/Technical/RoboMaster-S1/06-s1-topics.md) と照合し、選択した機体の `sdk/wheels`、`joint_states`、`imu`、`odom` を確認します。SIM と共通のトピックと、一方にしかないトピックも同じページにあります。

## 実機と SIM の一致を確認する

`s1 ros2 test` は、実機のソースからトピック、型、QoS、JSON の項目を読み取り、起動した SIM と比べます。実機には接続しません。

実機と同じ LWRCL 版のプログラムも、PC 上で同じ検査にかけられます。Docker を使えるホストで実行してください。

```bash
bash sdk/robot/s1/ros2/s1_ros2/test/lwrcl_contract.sh
```

## 実機と SIM で同じ C++ を試す

[プロジェクト作成手順](../../../../docs/MD/User/RoboMaster-S1/02-project.md) に従って `myapp` を作成し、`s1 sim myapp --live` で試します。登録済みの実機では Wi-Fi 接続を維持し、四輪を浮かせて機体を固定してから `s1 bench myapp --raised --live` で一時転送・実行します。実機側の C++ アプリが終了したら、今回の実行用コピーを撤去します。

### 配布先と ROS 2 の接続先

| 操作 | 実行場所 | PC が観測する名前空間 |
|---|---|---|
| `s1 sim myapp` | 開発環境の x86_64 プロセス | `/sim/` |
| `s1 bench myapp --raised` | S1 の一時ディレクトリ | `/s1_<機体ID>/` |
| `s1 project deploy myapp` | S1 の常駐登録先 | `/s1_<機体ID>/` |

PC は TLS で Launcher に管理要求を送り、トピックは機体上の Zenoh ピアから直接受信します。配布が成功してもトピックが見えない場合は、`s1 project status myapp` で稼働状態とポートを、`s1 topic list -t` で名前空間と型を確認します。

[技術資料 12](../../../../docs/MD/Technical/RoboMaster-S1/12-s1-deployment.md) で、実行パス、共有ライブラリの探索先、機体内の入出力を確認できます。
