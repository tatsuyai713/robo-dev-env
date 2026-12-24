# 02　S1 のサービス構成と映像処理

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## Wi-Fi Launcher の起動順序

Scratch は microSD の復旧マーカーを最初に確認します。通常起動時は USB ADB が無効な場合だけ純正の有効化処理を呼び、adbd の稼働と USB の機能一覧を照合します。両方が確認できた場合にランチャーを起動します。ランチャーは Wi-Fi の待ち受けを準備し、純正サービスを停止する直前にも ADB を再確認します。Vision とカメラの停止が完了すると、実機の配信ノードと自動起動対象のアプリを開始します。途中で確認に失敗した場合は停止済みの純正サービスを再開します。

機体の状態を照会する内部プロセス `s1_hw_query` は UID 0 で動きます。機体情報を Zenoh に配信する `s1_hw` は UID 29051 です。Launcher は Wi-Fi 接続を受け付ける前に UID 29051 に切り替わります。アプリの展開と起動も一般権限で行います。

起動時の ADB 確認は機体内で行います。通常起動に PC との USB ケーブル接続は不要です。Wi-Fi での配布には Launcher の TLS 接続を使います。[機体内の配置と実行手順](12-s1-deployment.md) にファイル、権限、起動環境をまとめています。

プロジェクトは LWRCL の Zenoh または LWRCL Native で通信します。[機体内と PC の接続](01-s1-architecture.md) を参照してください。

### 機体内のプロセス配置

Launcher（`s1_wifi`）は root で起動し、権限が必要な補助プロセスを先に fork（プロセスの複製）してから、自身は UID 29051 に切り替わります。次の図は fork の順番（①〜⑤）と、各プロセスの UID と CPU です。UID 29051 はアプリと配信ノード、UID 29052 はカメラとマイクの取得処理に使う一般ユーザーです。CPU の番号は [cpu_placement.h](../../../../sdk/robot/s1/cpu_placement.h) の定義（`S1_MEDIA_CPU` が CPU 3、`S1_DEFAULT_HW_CPU` が CPU 4）です。

```mermaid
flowchart TD
  W["s1_wifi（Launcher）root → 最後に UID 29051、グループ inet"]
  W -->|"① guard::spawn"| G["s1_restore　root。dji_vision と dji_camera を止め、Launcher の終了後に起動し直す"]
  W -->|"② capture::start（映像）"| CB["s1_cam_hal（カメラのブローカー）root"]
  CB -->|"セッションごとに fork・exec"| HAL["test_cam_hal（純正 HAL）root、CPU 3"]
  CB -->|"セッションごとに fork"| CW["カメラのワーカー　UID 29052、CPU 3"]
  W -->|"③ capture::start（音声）"| MB["s1_mic_tls（マイクのブローカー）UID 29052、グループ audio"]
  W -->|"④ hardware::start"| HQ["s1_hw_query　root、CPU 4（S1_HW_CPU4、既定 ON）"]
  W -->|"⑤ onboard::prepare"| PY["Python の管理プロセス　root で待機。Launcher が UID 29051 になった後に開始"]
  PY -->|"fork（グループ inet、audio）"| UM["units.py boot（マイク用）UID 29051"]
  UM --> MIC["s1_mic　UID 29051、CPU 3"]
  PY -->|"fork（グループ inet）"| UW["units.py wifi（アプリ管理）UID 29051"]
  PY --> UB["units.py boot　UID 29051"]
  UB --> HW["s1_hw　UID 29051、CPU 3"]
  UB --> CAM["s1_camera　UID 29051、CPU 3"]
  UB --> TEL["s1_telemetry　UID 29051、CPU 4"]
  UB -->|"自動起動が有効な登録アプリ"| APP["ユーザーアプリ　UID 29051、CPU は SDK が指定しない"]
  UW -->|"start などの要求"| APP
```

- 図の順番は [main.cpp](../../../../sdk/robot/s1/wifi/main.cpp) の `main` の処理順です。①〜⑤の後、Launcher は UID 29051 に切り替わり、TLS の待ち受けを準備してから、Python の管理プロセスに開始を知らせます（[onboard.hpp](../../../../sdk/robot/s1/wifi/onboard.hpp) の `boot`）。
- `s1_hw`、`s1_camera`、`s1_mic`、`s1_telemetry` は同じ実行ファイル `telemetry/s1_telemetry` で、起動時の名前（argv[0]）で役割が決まります（[sdk/tools/robot_units.py](../../../../sdk/tools/robot_units.py)）。CPU は各プロセスが Zenoh のスレッドを作る前に指定します（[onboard/main.cpp](../../../../sdk/robot/s1/onboard/main.cpp)）。
- カメラのワーカーは純正 HAL のエンコーダーを開いた後で UID 29052 に切り替わり、ビルド設定 `S1_CAMERA_GAL`（既定 ON）では GPU を使うためにグループ graphics を持ちます。
- `s1_camera` はブローカーとの間のソケット（環境変数 `S1_PREVIEW_FD`）を受け継ぎます。走行許可（`BENCH`・`RESIDENT`・`IDLE`）は Launcher から Python の管理プロセスの標準入力を経て、`s1_telemetry` だけが読みます。

### 状態の見分け方

| サービス | 純正起動・microSD 復旧時 | Launcher 待受準備完了後 |
|---|---|---|
| dji_camera、dji_vision | running | stopped |
| dji_sw_uav、dji_network、dji_hdvt_uav | running | running |
| dji_scratch、dji_monitor、dji_sys、dji_blackbox | running | running |
| dji_hdvt_cls | stopped | stopped |

停止の途中で失敗した場合も、復元するのは今回停止を要求した対象だけです。両方を止めていた場合は、カメラ、画像認識の順に、それぞれ最大 3 回まで起動を試みます。それでも復元されないときは、[導入ガイド第 5 節](04-robomaster-s1.md) の手順で状態を調べてください。

2 サービスを止めた状態でも、純正アプリが再接続でき、電池残量を受信できることは、実機で確認済みです（条件: ルーターモード、2 サービスを手動で停止、Xperia の純正アプリを再起動）。SDK の待受は TCP 38652、純正アプリの接続先は UDP 10607 です。一方、同時操作、停止中の純正映像、監視プロセスによる実機の自動復元は未検証です。

## SDK 用の起動設定

ここで扱う起動設定は、この L1860 の Android 4.4.4 を対象にしています。Launcher が動いている間、純正の画像認識は止まります。配信ノードと自動起動が有効な常駐アプリは、機体上で起動します。

```mermaid
flowchart TD
  A[Android init] --> B[純正サービス群]
  B --> C[dji_scratch.py 初期化]
  C --> D[microSD 復旧判定]
  D -->|通常起動| E[純正サービス稼働を確認]
  E --> J[待受準備後に vision と camera を停止]
  J --> K["機体内の配信ノードと管理プロセス"]
  K --> L["自動起動が有効な登録アプリ"]
  D -->|復旧| I[Launcher を起動しない]
  B --> F[dji_hdvt_uav 維持]
  F --> G[IMU・ESC・姿勢・電池]
  G --> H[SDK のセンサー購読]
```

### HDVT と計測の依存関係

dji_hdvt_uav は、IMU、四輪の ESC、姿勢と電池のデータを SDK に供給しているので、通常の運用では有効のままにします。純正カメラが動いている間は、SDK の直接撮影とマイク取得は使えません。

| 確認対象 | 正常時 | 問題がある場合 |
|---|---|---|
| 通信 | wifi-status で TLS 応答 | 機体 ID、Wi-Fi、登録 IP を確認 |
| 車体計測 | 対象機の odom、imu、sdk/wheels が更新 | 機体名と受信時刻を確認 |
| カメラ校正 | s1 calib start の画面で画像を受信 | ほかの撮影セッションの有無を確認 |

純正の画像認識に戻す手順は、[導入と復旧](04-robomaster-s1.md) の第 5 節にあります。

## 実機の 2D GPU と H.264 エンコーダー

### 処理の分担

| 処理 | 実行場所 | 確認方法 |
|---|---|---|
| 1280×720 の入力 | test_cam_hal から NV12 を受信 | 標準設定で縮小回数が 0 |
| 640×360 への縮小 | Vivante GC320 rev 5303 | libGAL.so の FilterBlit で NV12 から YUY2 に変換。実機の専用試験で色を照合 |
| H.264 圧縮 | Hantro H1 | 実機の libOMX.hantro.H1.video.encoder.so をロード。両解像度で Annex B を復号 |
| 目標位置への速度推論 | ARM CPU | 128 入力で精度を照合し、NEON とスカラーの実測で選択 |
| 映像の復号 | PC | ros-jazzy-ffmpeg-image-transport と Lichtblick |

```mermaid
flowchart TD
 C["1280×720 NV12"] -->|"標準"| E["Hantro H1"]
 C -->|"縮小を指定"| G["GC320 FilterBlit"]
 G -->|"640×360 YUY2"| E
 E -->|"H.264"| W["s1_camera ・ Zenoh TCP"]
 W --> R["ROS 2 ffmpeg → Lichtblick"]
 O["odom と目標"] --> N["ARM NEON 推論"]
 N --> V["rl/cmd_vel 速度候補"]
```

圧縮の設定値は、標準で 2.4 Mbit/s、縮小時は 0.8 Mbit/s です。常設の `s1_camera` が配信する `camera/image_color` は 30 fps 設定です。個別の撮影処理には 15 fps 設定の経路もあります。撮影、Wi-Fi、ROS 2 の受信間隔は、別々に測ってください。アプリからは ROS 2 のトピックを使います。専用デバイスを開いて初期化するのはカメラ用プロセスで、フレームの処理を始める前に UID 29052 に切り替えます。機体用 Launcher は OpenH264 へ切り替えないので、H1 の初期化や符号化に失敗したときは撮影エラーを返します。

## カメラの処理経路

常設の `s1_camera` が配信する映像と画素は、Launcher の中のカメラのブローカーとワーカーが作ります。ブローカー（`s1_cam_hal`）は取得セッションの開始と終了を管理するプロセス、ワーカーは純正 HAL から画像を読み、GPU と H.264 エンコーダーを動かすプロセスです。プロセスの UID と CPU は上の「機体内のプロセス配置」にあります。実装は [capture.hpp](../../../../sdk/robot/s1/wifi/capture.hpp)（ブローカーとワーカー）と [preview.hpp](../../../../sdk/robot/s1/onboard/preview.hpp)（`s1_camera`）です。

```mermaid
sequenceDiagram
  participant C as s1_camera（UID 29051、CPU 3）
  participant B as ブローカー s1_cam_hal（root）
  participant H as test_cam_hal（純正 HAL、root、CPU 3）
  participant W as ワーカー（UID 29052、CPU 3）
  loop 500 ms ごと
    C->>C: 購読者から要求フラグを計算
    C->>B: 要求があれば V（なければ受け取り側を閉じる）
  end
  B->>B: dji_camera の停止を確認し、FIFO を作る
  B->>H: fork と exec（1280×720、30 fps、60,000 フレーム）
  B->>W: fork
  W->>W: FIFO を開き、H1 を初期化し、UID 29052 に切り替え
  W->>C: ashmem のフレーム領域と同期ソケットを SCM_RIGHTS で渡す
  C->>W: 要求フラグ（1 バイト）
  loop フレームごと
    H->>W: FIFO で NV12 の 1 フレーム
    W->>W: 必要な処理だけ実行（GPU で 640×360 に縮小、H.264 符号化）
    W->>C: F（フレーム領域に書き終えた）
    C->>C: Zenoh と IPC グループへ配信
    C->>W: 要求フラグ（領域を返す）
  end
  Note over W: 0 始まりで 8〜23 番目の読み取り待ちが合計 800 ms を超えたら、24 番目で終了コード 3
  Note over B: 2 秒間 V が来なければワーカーと HAL を止める
```

### 要求フラグ

`s1_camera` は 500 ms ごとに各トピックの購読者数を調べ、必要な処理をビットで表した要求フラグ（[camera_frame.hpp](../../../../sdk/robot/s1/camera_frame.hpp) の `Demand`）を作ります。ワーカーはフレームごとにこのフラグを受け取り、要求された処理だけを行います。

| フラグ | 値 | 立つ条件 | ワーカーの処理 |
|---|---|---|---|
| `Video` | 1 | `camera/image_color`（H.264）に購読者がいる | Hantro H1 で H.264 に符号化 |
| `Raw` | 2 | `camera/image_raw`（NV12）に購読者がいる | 1280×720 の NV12 をフレーム領域に残す |
| `Gray` | 4 | `camera/gal_gray` に購読者がいる | GPU（GC320）で縮小し、輝度だけを取り出す |
| `Color` | 8 | `camera/gal_yuy2`、Zenoh の `camera/image_yuy2`、または IPC グループの `camera/image_yuy2` に購読者がいる | GPU で 640×360 の YUY2 に縮小 |

### セッションの開始と終了

- 要求フラグが 0 でなければ、`s1_camera` は 500 ms ごとにブローカーへ `V` を送ります。ブローカーはセッション中でなければ、純正の `dji_camera` が停止していることを確かめ、FIFO `cam_1280x720_NV12.yuv` を作り、`test_cam_hal` とワーカーを fork します。
- ワーカーは FIFO を開いて H1 を初期化した後で UID 29052 に切り替え、1 フレーム分の ashmem（Android の共有メモリ）と、同期用のソケットの組を作ります。この 2 つのファイル記述子を `SCM_RIGHTS` で `s1_camera` に渡します。`s1_camera` は領域を割り当て（mmap）、最初の要求フラグを送ります。
- 以後、ワーカーは要求フラグを受け取ってから 1 フレームを読み、処理し、`F` を送ります。`s1_camera` は配信の後で要求フラグを返し、これが次のフレームを書いてよい合図になります。画素は ashmem からの 1 回のコピーで各配信先に渡ります。
- 購読者がいなくなると、`s1_camera` は `V` を送るのをやめ、受け取り側を閉じます。ブローカーは 2 秒間 `V` が届かなければ、ワーカーと `test_cam_hal` を止め、FIFO を消します。
- 1 回のセッションは最大 60,000 フレーム（30 fps で約 33 分）です。終わると、次の `V` で新しいセッションを始めます。カメラの歪み補正の設定はセッションごとに読み直します。

### 低速なセッションの再起動

約 4 回に 1 回、純正の ISP がセッションの最初から毎秒 9 フレーム未満でしか画像を出さないことがあります（[15 の測定](15-ball-pair.md)）。ワーカーは HAL からの読み取りを待った時間だけを、セッション開始から 0 始まりで 8〜23 番目（1 始まりで 9〜24 枚目）の 16 フレームについて合計します。`s1_camera` 側の処理の遅れはこの時間に含みません。正常時の合計は約 0.2 秒、低速時は約 1.4 秒です。

- 0 始まりで 24 番目（25 枚目）のフレームを読んだ時点で合計が 800 ms を超えていれば、ワーカーは終了コード 3 で終わります。ブローカーは HAL を止めて、次の `V` で新しいセッションを始めます。
- 再起動は連続 2 回までです。3 回続けて低速なら、暗い場面で露光が長い場合もあるので、そのまま続けます。正常なセッションが 1 回あれば数え直します。
- この再起動を確かめる自動試験はなく、実機でだけ確認しています。反映には `s1 setup` と機体の再起動が必要です。

### 配信先

`F` を受け取った `s1_camera` は、要求に応じて次のトピックに配信します。

- カラー画像は、Zenoh の `camera/image_yuy2`（`FixedImage360pYuy2`、Zenoh の共有メモリから借りた領域に書く）と、購読者がいる IPC グループの `camera/image_yuy2`（LWRCL Native の共有メモリ）に書きます。IPC グループは `/tmp/s1-native-*` を 500 ms ごとに探して見つけます。`camera/gal_yuy2`（`sensor_msgs/msg/Image`）は購読者がいる間だけ配信します。Zenoh の `camera/image_yuy2` と IPC グループへの直接配信（`NativeCamera`）は、どちらも今のソースでは実機で動かしていません（[01 の第 5 節](01-s1-architecture.md)）。
- 配信の失敗で `s1_camera` は止まりません。Zenoh の `camera/image_yuy2` で共有メモリの領域を借りられないなどの例外が出たときは、そのフレームだけを捨て、1 秒に 1 行まで `s1_camera: Zenoh publish: …` を出します。IPC グループへの配信が失敗したときは、そのグループへの書き込みを 1 秒から 8 秒まで倍々に休んでから再び試し、5 秒に 1 行まで `s1_camera: Native group 名前: publish: …` を出します。グループのディレクトリが消されて同じ名前で作り直されたとき（開いたままのディレクトリの `st_dev` と `st_ino` が変わる）は、`… was recreated; rejoining` を出して古い接続を捨て、入り直します。ディレクトリが自分のユーザー専用でないなどで LWRCL が参加を拒否したグループは、再び試しません（[preview.hpp](../../../../sdk/robot/s1/onboard/preview.hpp) の `NativeCamera`）。この振る舞いはコードから読み取ったもので、実機でも PC の試験でも確かめていません。
- 輝度画像は `camera/gal_gray`、H.264 は `camera/image_color`、NV12 は `camera/image_raw` です。NV12 は領域をワーカーに返す前にコピーし、返した後で配信します。

## 通信と負荷の記録を読み分ける

開発コンテナで次を順に実行します。登録済みの機体を Wi-Fi で確認するため、USB は不要です。

```bash
s1 wifi-status --watch --seconds 60
s1 topic list -t
s1 lichtblick real --no-view --seconds 60
```

1. TLS の応答を確認します。TLS 接続が成功しても、個々の ROS 2 トピックの配信までは保証されません。
2. 機体ごとの `sdk/raw`、`imu`、`sdk/wheels` などがあるかを確認します。
3. 観測画面を開かずに MCAP へ記録します。PC 上の受信件数とヘッダーの時刻を区別してください。計測フレームを受け取ったときに付ける機体の時刻と PC の時刻には差があり得ます。

CPU や温度の集計方法は [負荷の実測](../../Research/RoboMaster-S1/capacity.md)、車輪角度とバッテリーの有効条件は [トピックの仕様](06-s1-topics.md) にあります。

## 純正の取得 API と機体内 SDK の対応調査

[DJI の S1 Programming Guide](https://www.dji.com/robomaster-s1/programming-guide) に記載された LAB の読み取り機能を、機体内 SDK と PC 側の処理に照らして分類しました。LAB で利用できることだけでは、外部アプリから同じ関数を呼べることや、どの純正プロセスが提供しているかまでは分かりません。

| 純正 LAB の機能 | この SDK で確認できた範囲 |
|---|---|
| chassis_ctrl.get_attitude / get_position_based_power_on | 姿勢と位置の配信値を取得。純正関数と座標原点・軸・単位が一致するかは別途比較が必要 |
| gimbal_ctrl.get_axis_angle | `joint_states` の `gimbal_joint` と `blaster_joint` で車体基準の角度を配信。実機での符号とゼロ点の確認が必要。現在の角速度を返す API は確認できていないため、角速度は [角度の差から計算](06-s1-topics.md#ジンバルの角度) |
| gimbal_ctrl のジンバル速度制御 | `cmd_gimbal` で左右と上下の角速度を指令。ベンチ試験中だけ有効で、[実機では未確認](06-s1-topics.md#ジンバルを動かす) |
| chassis_ctrl.is_impact | 車体状態と加速度変化からの判定あり。純正と同じ判定条件かは未確認 |
| vision_ctrl.get_marker_detection_info / get_line_detection_info | 純正のマーカー・ライン認識結果の受信経路は未実装 |
| vision_ctrl.get_people_detection_info / get_car_detection_info / get_pose_detection_info | 人物・他の S1・ジェスチャーの純正認識結果は未実装 |
| vision_ctrl.get_env_brightness | 純正の環境明度は未取得。独自の bright_region は画像中の明るい領域を表す |
| 拍手パターン認識イベント | PCM 音声取得は実装済み。純正の認識イベントは未連携 |
| mobile_ctrl.get_attitude / get_accel | スマホ側のセンサー。機体 IMU とは別で、PC への転送は未実装 |

### コードと実測を照合する

- `sdk/robot/s1/subscription.hpp` は 10 個の購読 ID を一括で要求し、`feedback.py` が 151 バイトのフレームから四輪、位置、速度、IMU、姿勢、状態、ジンバル、入力、サーボ、電池の各値を取り出します。購読 ID の数が、そのまま公開 API の数になるわけではありません。
- `feedback.py` には ToF と累積走行距離・時間のデコーダーがありますが、機体の標準トピックでこれらを継続して取得する経路は見つかりませんでした。テスト用の入力を解析できることと、実機から値が届くことは、別々に検証します。
- 参照した ROS パッケージのメッセージ定義だけでは、機体側が対応しているかどうかを判断できません。純正認識を調べるときは、純正サービスが動いている状態での LAB の出力をまず基準にします。なお、Launcher は dji_vision と dji_camera を止めます。

次の表は、実機で baseline、paused、restored の 3 区間の読み出しを記録し、sensor_frame で解析した結果です。各区間は約 0.7 秒で、表の数字は読み出しの回数です。

| 記録 | 読み出し | フレームあり | 車体データ有効 |
|---|---:|---:|---:|
| baseline | 12 | 12 | 12 |
| paused | 12 | 0 | 0 |
| restored | 12 | 12 | 0 |

この記録では全区間で dji_vision が止まっており、paused では dji_hdvt_uav も止まっています。Launcher の稼働中に同じ結果になるかは未確認です。restored の電池値 0 は残量 0% と読まずに、chassis_valid と各値の更新時刻を見て判断してください。サーボの接続マスクは、フレームのある全件で 0 です。
