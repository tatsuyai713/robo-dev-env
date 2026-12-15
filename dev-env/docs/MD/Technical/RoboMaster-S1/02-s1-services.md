# 02　S1 のサービス構成と映像処理

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

## Wi-Fi Launcher の起動順序

Scratch が復旧マーカーを確認した後、Launcher は純正サービスの稼働を最大約 25 秒待ちます。TLS 待受を準備した後、最初の接続を受け付ける前に s1_restore が dji_vision、dji_camera の順に停止します。dji_sw_uav は停止しません。ユーザーアプリを終了しても Launcher は常駐します。停止途中の失敗や Launcher プロセス終了時は、監視プロセスが停止を要求した対象だけを逆順に再起動します。監視プロセス自体の異常終了や Launcher のハングは検出できません。ADB は起動条件に含みません。[microSD での復旧](04-robomaster-s1.md) は Wi-Fi が使用できない場合にも利用できます。

`s1_hw` は UID 0 の SDK 内部専用プロセスです。カメラとマイクは別の補助プロセスが担当します。Launcher は Wi-Fi 接続を受ける前に UID 29051 に切り替わり、ユーザーアプリも UID 29051 で起動します。

`launch` と `app-run` は PC の ROS 2 ブリッジとルーターを自動起動します。ユーザーアプリは `ZENOH_CONNECT` が指す機体内の TCP 接続先を使って ROS 2 トピックを購読・配信します。Zenoh の通信は既存のペアリング済み Wi-Fi TLS 接続を通して PC へ中継されます。[アプリの配置と起動](04-robomaster-s1.md) と [API 第 25 節](07-s1-api.md) を参照してください。

### 状態の見分け方

| サービス | 純正起動・microSD 復旧時 | Launcher 待受準備完了後 |
|---|---|---|
| dji_camera、dji_vision | running | stopped |
| dji_sw_uav、dji_network、dji_hdvt_uav | running | running |
| dji_scratch、dji_monitor、dji_sys、dji_blackbox | running | running |
| dji_hdvt_cls | stopped | stopped |

停止の途中で失敗した場合も、今回停止を要求した対象だけを復元します。両方を停止した場合はカメラ、画像認識の順で各最大 3 回の起動を試みます。復元されない場合は [導入ガイド第 5 節](04-robomaster-s1.md) の手順で確認してください。

実機のルーターモードでは、2 サービスを手動で停止した状態で Xperia の純正アプリを再起動し、再接続と電池残量の受信を確認しました。SDK の待受は TCP 38652、純正アプリの接続先は UDP 10607 です。同時操作、停止中の純正映像、監視プロセスによる実機の自動復元は未検証です。

## SDK 用の起動設定

対象はこの L1860 の Android 4.4.4 です。Launcher の稼働中は純正の画像認識が停止します。自作アプリや Zenoh は PC から必要なときに起動します。

```mermaid
flowchart TD
  A[Android init] --> B[純正サービス群]
  B --> C[dji_scratch.py 初期化]
  C --> D[microSD 復旧判定]
  D -->|通常起動| E[純正サービス稼働を確認]
  E --> J[待受準備後に vision と camera を停止]
  D -->|復旧| I[Launcher を起動しない]
  B --> F[dji_hdvt_uav 維持]
  F --> G[IMU・ESC・姿勢・電池]
  G --> H[SDK のセンサー購読]
```

### HDVT と計測の依存関係

dji_hdvt_uav は IMU、四輪の ESC、姿勢と電池のデータを SDK に供給します。通常運用では有効のままにします。純正カメラが稼働中は SDK の直接撮影とマイク取得は使用できません。

| 確認対象 | 正常時 | 問題がある場合 |
|---|---|---|
| 通信 | wifi-status で TLS 応答 | 機体 ID、Wi-Fi、登録 IP を確認 |
| 車体計測 | /odom、/imu、/sdk/wheels が更新 | /sdk/watchdog の motion_age_ms を確認 |
| 映像 | 要求中に /camera/image_color/ffmpeg が更新 | 他のセッションの有無と圧縮パケットの受信を確認 |

純正の画像認識に戻す場合は [導入と復旧](04-robomaster-s1.md) の第 5 節を参照してください。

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
flowchart LR
 C["1280×720 NV12"] -->|標準| E["Hantro H1"]
 C -->|縮小を指定| G["GC320 FilterBlit"]
 G -->|640×360 YUY2| E
 E -->|H.264| W["Wi-Fi TLS → Zenoh"]
 W --> R["ROS 2 ffmpeg → Lichtblick"]
 O["odom と目標"] --> N["ARM NEON 推論"]
 N --> V["rl/cmd_vel 速度候補"]
```

圧縮の設定値は標準で 2.4 Mbit/s、縮小時は 0.8 Mbit/s、両方とも 15 fps、キーフレーム間隔 15 枚です。撮影、Wi-Fi、ROS 2 の受信間隔は別々に測定してください。アプリからは ROS 2 のトピックを使います。専用デバイスのオープンと初期化はカメラ用プロセスが行い、フレーム処理前に UID 29052 に切り替えます。機体用 Launcher は OpenH264 への切り替えを行いません。H1 の初期化や符号化に失敗した場合は撮影エラーを返します。

## 通信と負荷の記録を読み分ける

- `./sdk/s1 wifi-status` は一時的な接続エラー時に最大 2 回再試行します。配布や実行の再送、切断したセッションの再開は行いません。
- センサー購読時の `vbus.reception` で、最後の受信からの時間（age_ns）、50 Hz の基準周期 20 ms からの平均絶対偏差（mean_abs_jitter_ns）を確認します。単位はナノ秒です。連番の飛び（wire_seq_skipped）は欠落の手がかりです。受信キューで実際に破棄した件数は queue_dropped です。
- ゲートウェイの標準エラーに出る `S1_VIDEO` は PC で受信が完了したフレームを集計します。interval_p95_ms と publish_p95_ms は直近最大 150 回の受信間隔と配信処理時間の 95 パーセンタイルです。撮影から画面表示までの遅延は含みません。
- `system.cpu_core_busy_pct` は CPU 0〜4 の順です。初回やカウンターが戻った区間の null は欠測です。稼働率 0% とは区別します。

### PC で接続を監視し、負荷を記録する

新版の Launcher を登録済みの機体で、リポジトリ直下から実行します。USB は不要です。まず次のコマンドで 60 秒間、約 2 秒おきに接続を確認します。監視中は同じ機体のアプリを配布・実行できません。

```bash
./sdk/s1 wifi-status --watch --seconds 60
```

一時的な通信断から戻ると Wi-Fi reconnected が表示されます。連続 3 回の通信失敗で終了します。監視が終わってから次を実行してください。ファイル名は毎回変えます。既存のログは上書きできません。

```bash
./sdk/s1 wifi-gateway --seconds 60 --metrics-jsonl s1-run01.jsonl
python3 sdk/robot/s1/capacity/report.py s1-run01.jsonl
```

CPU 0〜4 の周波数は最大毎秒 1 回取得します。集計結果の min_core_freq_khz と max_core_freq_khz は各コアの最小値と最大値です。未対応の機体や停止中のコアは null になります。受信統計はログの raw.reception に保存されます。

映像も計測する場合はゲートウェイに `--camera live` を追加します。標準エラーの S1_VIDEO で要求から最初の復号済みデータまでの時間（poll_to_first_chunk_p95_ms）と、そこからフレーム検証完了までの時間（first_chunk_to_frame_p95_ms）を確認します。各区間の 95 パーセンタイルを足しても全体の 95 パーセンタイルにはなりません。

### 保存済みの計測ログを集計する

リポジトリ直下で次を実行します。末尾は手元の計測ファイルに置き換えます。長時間の記録には、1 行に 1 件の JSON を保存する JSONL を使います。

```bash
python3 sdk/robot/s1/capacity/report.py dev-env/artifacts/s1-capacity/idle.jsonl
```

従来の JSON 配列も読み込めます。core_samples と thermal_samples は有効な計測件数です。温度はドライバーの生値で、摂氏への換算はしていません。通信カウンターが途中で減少した場合や値が欠けた場合、その項目の差分は null です。機体の稼働時間が戻った記録は再起動の前後でファイルを分けてください。

## 純正の取得 API と機体内 SDK の対応調査

[DJI の S1 Programming Guide](https://www.dji.com/robomaster-s1/programming-guide) に記載された LAB の読み取り機能を、機体内 SDK と PC 側の処理に照らして分類しました。LAB で利用できることだけでは、外部アプリから同じ関数を呼べることや、どの純正プロセスが提供しているかまでは分かりません。

| 純正 LAB の機能 | この SDK で確認できた範囲 |
|---|---|
| chassis_ctrl.get_attitude / get_position_based_power_on | 姿勢と位置の配信値を取得。純正関数と座標原点・軸・単位が一致するかは別途比較が必要 |
| gimbal_ctrl.get_axis_angle | 角度の原値と換算値を公開。純正の基準角との照合が必要 |
| chassis_ctrl.is_impact | 車体状態と加速度変化からの判定あり。純正と同じ判定条件かは未確認 |
| vision_ctrl.get_marker_detection_info / get_line_detection_info | 純正のマーカー・ライン認識結果の受信経路は未実装 |
| vision_ctrl.get_people_detection_info / get_car_detection_info / get_pose_detection_info | 人物・他の S1・ジェスチャーの純正認識結果は未実装 |
| vision_ctrl.get_env_brightness | 純正の環境明度は未取得。独自の bright_region は画像中の明るい領域を表す |
| 拍手パターン認識イベント | PCM 音声取得は実装済み。純正の認識イベントは未連携 |
| mobile_ctrl.get_attitude / get_accel | スマホ側のセンサー。機体 IMU とは別で、PC への転送は未実装 |

### コードと実測を照合する

- `sdk/robot/s1/subscription.hpp` は 10 個の購読 ID を一括で要求します。`feedback.py` が 151 バイトのフレームから四輪、位置、速度、IMU、姿勢、状態、ジンバル、入力、サーボ、電池の各値を取り出します。購読 ID の数は公開 API 数を表しません。
- `feedback.py` には ToF と累積走行距離・時間のデコーダーがあります。通常のゲートウェイでこれらを継続取得する経路は確認できませんでした。テスト用の入力を解析できることと、実機から値が届くことは別々に検証します。
- 参照 ROS パッケージのメッセージ定義だけでは機体側の対応を判断できません。純正認識を調べる場合は、まず純正サービス稼働時の LAB 出力を基準にします。現行 Launcher は dji_vision と dji_camera を停止します。

保存済みの s1-service-trial-vm6ezsjp を sensor_frame で再解析した結果です。各区間は約 0.7 秒で、下表は読み出し回数を数えています。

| 記録 | 読み出し | フレームあり | 車体データ有効 |
|---|---:|---:|---:|
| baseline | 12 | 12 | 12 |
| paused | 12 | 0 | 0 |
| restored | 12 | 12 | 0 |

この試験では全区間で dji_vision が停止し、paused では dji_hdvt_uav も停止していました。現行 Launcher での再現は未確認です。restored の電池値 0 を残量 0% と解釈せず、chassis_valid と各値の更新時刻を確認してください。サーボの接続マスクはフレームのある全件で 0 でした。
