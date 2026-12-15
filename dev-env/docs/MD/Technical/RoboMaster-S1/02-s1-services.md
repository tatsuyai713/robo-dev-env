# 02　S1 のサービス構成と映像処理

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## Wi-Fi Launcher の起動順序

Scratch が復旧マーカーを調べた後、Launcher は純正サービスが動き出すのを最大約 25 秒待ちます。続いて TLS の待受を準備し、最初の接続を受け付ける前に、s1_restore が dji_vision、dji_camera の順に止めます。dji_sw_uav は止めません。Launcher は、ユーザーアプリが終了しても常駐を続けます。停止の途中で失敗したときや Launcher のプロセスが終了したときは、監視プロセスが、停止を要求した対象だけを逆の順に再起動します。ただし、監視プロセス自体の異常終了と Launcher のハングは検出できません。ADB は起動の条件に入っていません。Wi-Fi が使えないときでも、[microSD での復旧](04-robomaster-s1.md) は使えます。

`s1_hw` は UID 0 で動く SDK 内部専用のプロセスで、カメラとマイクは別の補助プロセスが受け持ちます。Launcher は Wi-Fi 接続を受ける前に UID 29051 に切り替わり、ユーザーアプリも UID 29051 で起動します。

`launch` と `app-run` は、PC の ROS 2 ブリッジとルーターを自動で起動します。ユーザーアプリは、`ZENOH_CONNECT` が指す機体内の TCP 接続先を使って ROS 2 トピックを購読、配信します。この Zenoh の通信は、既存のペアリング済み Wi-Fi TLS 接続を通って PC へ中継されます。詳しくは [アプリの配置と起動](04-robomaster-s1.md) と [API 第 25 節](07-s1-api.md) を見てください。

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

ここで扱う起動設定は、この L1860 の Android 4.4.4 を対象にしています。Launcher が動いている間、純正の画像認識は止まります。自作アプリや Zenoh は、必要なときに PC から起動します。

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

dji_hdvt_uav は、IMU、四輪の ESC、姿勢と電池のデータを SDK に供給しているので、通常の運用では有効のままにします。純正カメラが動いている間は、SDK の直接撮影とマイク取得は使えません。

| 確認対象 | 正常時 | 問題がある場合 |
|---|---|---|
| 通信 | wifi-status で TLS 応答 | 機体 ID、Wi-Fi、登録 IP を確認 |
| 車体計測 | /odom、/imu、/sdk/wheels が更新 | /sdk/watchdog の motion_age_ms を確認 |
| 映像 | 要求中に /camera/image_color/ffmpeg が更新 | 他のセッションの有無と圧縮パケットの受信を確認 |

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
flowchart LR
 C["1280×720 NV12"] -->|標準| E["Hantro H1"]
 C -->|縮小を指定| G["GC320 FilterBlit"]
 G -->|640×360 YUY2| E
 E -->|H.264| W["Wi-Fi TLS → Zenoh"]
 W --> R["ROS 2 ffmpeg → Lichtblick"]
 O["odom と目標"] --> N["ARM NEON 推論"]
 N --> V["rl/cmd_vel 速度候補"]
```

圧縮の設定値は、標準で 2.4 Mbit/s、縮小時は 0.8 Mbit/s です。フレームレートは両方とも 15 fps、キーフレーム間隔は 15 枚です。撮影、Wi-Fi、ROS 2 の受信間隔は、別々に測ってください。アプリからは ROS 2 のトピックを使います。専用デバイスを開いて初期化するのはカメラ用プロセスで、フレームの処理を始める前に UID 29052 に切り替えます。機体用 Launcher は OpenH264 へ切り替えないので、H1 の初期化や符号化に失敗したときは撮影エラーを返します。

## 通信と負荷の記録を読み分ける

- `./sdk/s1 wifi-status` は、一時的な接続エラーが起きると最大 2 回まで再試行します。配布や実行の再送と、切れたセッションの再開はしません。
- センサーを購読しているときの `vbus.reception` には、最後の受信からの時間（age_ns）と、50 Hz の基準周期 20 ms からの平均絶対偏差（mean_abs_jitter_ns）が、ナノ秒単位で入っています。連番の飛び（wire_seq_skipped）は欠落を見つける手がかりになります。受信キューで実際に破棄した件数は queue_dropped に出ます。
- ゲートウェイの標準エラーに出る `S1_VIDEO` は、PC で受信が完了したフレームを集計したものです。interval_p95_ms は受信間隔、publish_p95_ms は配信処理時間の 95 パーセンタイルで、どちらも直近最大 150 回分から求めます。撮影から画面表示までの遅延は含みません。
- `system.cpu_core_busy_pct` の値は CPU 0〜4 の順に並びます。初回や、カウンターが戻った区間に出る null は欠測を表すので、稼働率 0% と混同しないでください。

### PC で接続を監視し、負荷を記録する

登録済みの機体を対象に、リポジトリ直下から実行します。USB は要りません。まず次のコマンドで、60 秒間、約 2 秒おきに接続を調べます。監視している間は、同じ機体のアプリを配布することも実行することもできません。

```bash
./sdk/s1 wifi-status --watch --seconds 60
```

一時的な通信断から戻ると Wi-Fi reconnected と表示され、通信に 3 回続けて失敗すると監視は終了します。次のコマンドは、監視が終わってから実行してください。既存のログは上書きできないので、ファイル名は毎回変えます。

```bash
./sdk/s1 wifi-gateway --seconds 60 --metrics-jsonl s1-run01.jsonl
python3 sdk/robot/s1/capacity/report.py s1-run01.jsonl
```

CPU 0〜4 の周波数は、最大で毎秒 1 回取得します。集計結果の min_core_freq_khz と max_core_freq_khz は、各コアの最小値と最大値です。未対応の機体や停止中のコアでは null になります。受信統計は、ログの raw.reception に残ります。

映像も計測する場合は、ゲートウェイに `--camera live` を付けます。標準エラーの S1_VIDEO には、要求から最初の復号済みデータまでの時間（poll_to_first_chunk_p95_ms）と、そこからフレームの検証が終わるまでの時間（first_chunk_to_frame_p95_ms）が出ます。なお、各区間の 95 パーセンタイルを足しても、全体の 95 パーセンタイルにはなりません。

### 保存済みの計測ログを集計する

リポジトリ直下で次を実行します。末尾のパスは、手元の計測ファイルに置き換えてください。長時間の記録には、1 行に 1 件の JSON を保存する JSONL を使います。

```bash
python3 sdk/robot/s1/capacity/report.py dev-env/artifacts/s1-capacity/idle.jsonl
```

拡張子が .json のファイルは、JSON 配列として読み込めます。core_samples と thermal_samples は、有効だった計測の件数です。温度はドライバーの生値のままで、摂氏には換算していません。通信カウンターが途中で減ったり値が欠けたりした項目は、差分が null になります。機体の稼働時間が途中で戻っている記録は、再起動の前と後でファイルを分けてください。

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

- `sdk/robot/s1/subscription.hpp` は 10 個の購読 ID を一括で要求し、`feedback.py` が 151 バイトのフレームから四輪、位置、速度、IMU、姿勢、状態、ジンバル、入力、サーボ、電池の各値を取り出します。購読 ID の数が、そのまま公開 API の数になるわけではありません。
- `feedback.py` には ToF と累積走行距離・時間のデコーダーがありますが、通常のゲートウェイでこれらを継続して取得する経路は見つかりませんでした。テスト用の入力を解析できることと、実機から値が届くことは、別々に検証します。
- 参照した ROS パッケージのメッセージ定義だけでは、機体側が対応しているかどうかを判断できません。純正認識を調べるときは、純正サービスが動いている状態での LAB の出力をまず基準にします。なお、Launcher は dji_vision と dji_camera を止めます。

次の表は、実機で baseline、paused、restored の 3 区間の読み出しを記録し、sensor_frame で解析した結果です。各区間は約 0.7 秒で、表の数字は読み出しの回数です。

| 記録 | 読み出し | フレームあり | 車体データ有効 |
|---|---:|---:|---:|
| baseline | 12 | 12 | 12 |
| paused | 12 | 0 | 0 |
| restored | 12 | 12 | 0 |

この記録では全区間で dji_vision が止まっており、paused では dji_hdvt_uav も止まっています。Launcher の稼働中に同じ結果になるかは未確認です。restored の電池値 0 は残量 0% と読まずに、chassis_valid と各値の更新時刻を見て判断してください。サーボの接続マスクは、フレームのある全件で 0 です。
