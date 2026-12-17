# 02　S1 のサービス構成と映像処理

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## Wi-Fi Launcher の起動順序

Scratch は microSD の復旧マーカーを最初に確認します。通常起動時は USB ADB が無効な場合だけ純正の有効化処理を呼び、adbd の稼働と USB の機能一覧を照合します。両方が確認できた場合にランチャーを起動します。ランチャーは Wi-Fi の待ち受けを準備し、純正サービスを停止する直前にも ADB を再確認します。Vision とカメラの停止が完了すると、実機の配信ノードと自動起動対象のアプリを開始します。途中で確認に失敗した場合は停止済みの純正サービスを再開します。

機体の状態を照会する内部プロセス `s1_hw_query` は UID 0 で動きます。機体情報を Zenoh に配信する `s1_hw` は UID 29051 です。Launcher は Wi-Fi 接続を受け付ける前に UID 29051 に切り替わります。アプリの展開と起動も一般権限で行います。

起動時の ADB 確認は機体内で行います。通常起動に PC との USB ケーブル接続は不要です。Wi-Fi での配布には Launcher の TLS 接続を使います。[機体内の配置と実行手順](12-s1-deployment.md) にファイル、権限、起動環境をまとめています。

プロジェクトは LWRCL の Zenoh で通信します。[機体内と PC の接続](01-s1-architecture.md) を参照してください。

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
flowchart LR
 C["1280×720 NV12"] -->|標準| E["Hantro H1"]
 C -->|縮小を指定| G["GC320 FilterBlit"]
 G -->|640×360 YUY2| E
 E -->|H.264| W["s1_camera ・ Zenoh TCP"]
 W --> R["ROS 2 ffmpeg → Lichtblick"]
 O["odom と目標"] --> N["ARM NEON 推論"]
 N --> V["rl/cmd_vel 速度候補"]
```

圧縮の設定値は、標準で 2.4 Mbit/s、縮小時は 0.8 Mbit/s です。常設の `s1_camera` が配信する `camera/image_color` は 30 fps 設定です。個別の撮影処理には 15 fps 設定の経路もあります。撮影、Wi-Fi、ROS 2 の受信間隔は、別々に測ってください。アプリからは ROS 2 のトピックを使います。専用デバイスを開いて初期化するのはカメラ用プロセスで、フレームの処理を始める前に UID 29052 に切り替えます。機体用 Launcher は OpenH264 へ切り替えないので、H1 の初期化や符号化に失敗したときは撮影エラーを返します。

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
