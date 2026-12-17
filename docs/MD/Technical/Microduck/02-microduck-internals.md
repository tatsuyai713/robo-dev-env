# 02　Microduck 純正 OS と歩行制御

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](03-robotd-internals.md) ｜ [PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf) を見てください。

純正の歩行制御は、機体内の Linux だけで完結します。Rust 製の `robotd` が胴体 IMU と関節の状態を読み、学習済み ONNX モデルを毎秒 50 回実行して、各サーボに目標角を送ります。ROS 2、DDS、Zenoh、MCAP は、この制御経路に必須の要素ではありません。PC から操作する場合も、通信越しに送るのは歩行速度や頭部の向きなどの指令で、各周期の関節制御は機体が担います。

以下の内容は、[公式 OS の構成][os] と [公開アプリケーションのソース][app] のそれぞれで確認済みで、既定値はリンク先の版に基づきます。個別の出荷機に搭載されたソフトウェアの版、追加パッケージ、実測周期は未確認です。

## 電源投入から歩行まで

```mermaid
flowchart TB
  boot["U-Boot → Linux 6.1 → systemd"] --> robot
  pad["ゲームパッド・遠隔操作"] --> svc["padd / netpadd など"]
  svc -->|"Unix ソケット・JSON-RPC"| cmd
  subgraph robot["機体内 Linux ・ robotd"]
    cmd["速度・頭部指令の調停と平滑化"] --> obs
    read["Dynamixel 一括読出し"] --> obs["座標変換・観測ベクトル生成"]
    obs --> net["ONNX Runtime 推論"]
    net --> target["基準角 + スケール × 行動"]
    target --> safe["安全判定・関節範囲の制限"]
    safe --> write["Goal Position 一括書込み"]
    net -->|"前回の行動として次周期へ"| obs
    read --> state["robot.state"]
    safe --> state
  end
  imu["胴体 IMU → imu_to_dxl"] -->|"角速度・姿勢"| read
  motors["XL330 × 15 ・ 内部位置制御"] -->|"現在角・速度・電流"| read
  write -->|"目標角"| motors
  state -->|"購読通知"| client["robotctl・外部の観測クライアント"]
  camera["カメラ・音声"] --> media["mediad ・ WebRTC"]
  tof["距離センサー"] --> depth["tofd ・ 深度データ"]
```

図は通常歩行時の信号経路を示しています。カメラと距離センサーは別の経路で処理します。これらは上位の行動判断には利用できますが、下記の歩行モデルに画像や深度マップを直接渡すことはありません。

### OS とボード

[工場用イメージ][os] は、Yocto Project で構築する組み込み Linux です。Rockchip RK3566 用のベンダー BSP と Linux 6.1 を使い、起動後に systemd が各サービスを立ち上げます。歩行ポリシーもこのイメージに含まれます。

| 公式のビルド対象 | 機体側の構成 | 起動媒体 |
|---|---|---|
| `microduck-zero3` | 代替開発ボード Radxa Zero 3W | SD カード |
| `microduck-beta` | 独自の初期基板 | eMMC |
| `microduck-face-board-v1` | beta 基板と V1.0 顔基板。公式が工場書き込み対象と明記 | eMMC |

OS の更新には、RAUC の署名付き A/B 方式を使います。稼働していない側にカーネル、デバイスツリー、ルートファイルシステムを書き込み、新しい側が正常に起動しなければ U-Boot が元に戻します。ユーザーデータは別のパーティションに置きます。

Radxa 向けの[手動開発手順](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/robot/install-dev.md#L16-L17) には Armbian 26.2.1 Minimal も登場します。また、このリポジトリの Ubuntu 24.04 は開発コンテナの OS です。どちらも、工場イメージの OS を示すものではありません。IMU 基板やサーボ内部のファームウェアが使う OS は、ここで確認したホスト側のコードからは特定できません。

### ROS の代わりにプロセス間で何を使うか

[各サービスの役割](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/design/architecture.md#L54-L98) と [IPC の実装](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L1-L26) の両方に基づく説明です。機体内では、Unix ドメインソケット上に JSON-RPC 2.0 のメッセージを 1 行ずつ流します。`robotd` の窓口は `/run/robotd.sock` です。`robot.move` や `robot.head` で指令を送り、`robot.subscribe` で状態を購読すると、`robot.state` 通知が届きます（[RPC 定義](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L855-L1403)）。

| プロセス | 担当 |
|---|---|
| `robotd` | サーボバスの所有、指令の調停、推論、安全判定、状態配信 |
| `padd` / `netpadd` | ゲームパッド入力、ネットワーク経由の操作入力 |
| `mediad` / `btd` | 映像・音声の WebRTC 配信、Bluetooth Low Energy 通信 |
| `tofd` / `mapd` / `autod` | 距離計測、地図作成、上位の自律動作 |
| `configd` / `updaterd` | 機体設定とソフトウェア更新 |

表は公開コード上の分担を示しています。どのサービスが有効になるかは、基板やイメージによって変わります。[制御ライブラリの依存関係](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/Cargo.toml#L32-L45) には、シリアル通信、Dynamixel 用の `rustypot`、ONNX Runtime 用の `ort` があります。

## 20 ms の制御周期で何をするか

[既定設定](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L96-L110) は 50 Hz です。[専用スレッド](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/main.rs#L1576-L1591) の [Tokio タイマー](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/main.rs#L2601-L2616) は、処理が遅れた場合に、過ぎてしまった周期をスキップします。20 ms は目標周期であって、ハードリアルタイムの保証やサーボ内部の制御周期を意味するものではありません。

### 1. 胴体と関節を同じ UART で読む

[バス設定](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L34-L52) と [機体定数](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/model.rs#L120-L122) では、1 Mbps の Dynamixel Protocol 2.0 を使います。Radxa のポートは `/dev/ttyS2` です。対応機器では Fast Sync Read を使い、胴体 IMU 基板を先頭に 15 個のサーボを合わせた 16 台から、アドレス 124 以降の各 12 バイトを一括で取得します。Fast Sync Read に対応していない機器がある場合は、設定で通常の Sync Read に切り替えます（[バス実装](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/bus.rs#L655-L718)）。

| 読み出し元 | 取得内容と処理 |
|---|---|
| 胴体 `imu_to_dxl`、ID 200 | LSM6DSV16X が姿勢を推定。3 軸ジャイロと四元数の x, y, z を受け取り、w を復元。取付方向を補正し、胴体座標の角速度 rad/s と重力の単位ベクトルを得る。直立時の重力は (0, 0, −1) |
| XL330 各軸 | 位置は 4096 カウントで 1 回転、速度は 1 カウント当たり 0.229 rpm。rad と rad/s に変換。電流は絶対値 mA として扱う。現在 PWM も読出し範囲に入るが歩行モデルには渡さない |
| 電圧・温度 | 別レジスタを低頻度で取得。目安は約 1 秒ごと |

[胴体 IMU の復号](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/imu.rs#L1-L45) では、通常の 12 バイトに生の加速度は含まれません。姿勢から求める重力方向と、加速度計の実測値は区別してください（[低頻度センサーの実装](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/bus.rs#L1-L18)）。

頭部 IMU は、胴体 IMU とは別のセンサーです。[頭部の実装](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/head_imu.rs#L1-L24) によると、Zero 3W では `tofd` が I²C の BMI088 を読み、CPU で Madgwick フィルターを実行します。beta 系では `robotd` が顔基板上の LSM6DSV16X を I²C で読み、チップ内の姿勢推定と FIFO を利用します。頭を動かすと胴体との相対姿勢が変わるので、歩行用の胴体角速度と取り違えないようにしてください。

### 2. 入力を組み立てて推論する

[関節順序](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L923-L952) は、左脚 5 軸（ID 20〜24）、首・頭・口 5 軸（30〜34）、右脚 5 軸（10〜14）の順です。左右の脚は股関節 yaw、roll、pitch、膝、足首の順に、中央は首 pitch、頭 pitch、yaw、roll、口の順に並びます。ID の昇順に並べると、学習時の順序とは一致しません。

[観測ベクトル定義](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/obs.rs#L13-L51) にある 2 系統を比べます。添字は 0 起点で、両端を含みます。

| 入力 | 従来型 61 要素 | 口対応型 65 要素 |
|---|---|---|
| 胴体角速度 | 0〜2 | 0〜2 |
| 胴体から見た重力方向 | 3〜5 | 3〜5 |
| 基準姿勢からの関節角の差 | 6〜19 | 6〜20 |
| 関節速度 | 20〜33 | 21〜35 |
| 前回の行動 | 34〜47 | 36〜50 |
| 前後・左右速度、旋回速度、首・頭 4 成分、胴体 6 成分 | 48〜60 | 51〜63 |
| 口の目標 | なし | 64 |

[ONNX Runtime](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/policy.rs#L26-L39) で、学習済みの重みを使って推論します。従来型は `[1,61] → [1,14]` で、口は制御側が別に動かします。口対応型は `[1,65] → [1,15]` です。機体のサーボ数が同じでも、重みの入出力形状と関節の対応を合わせる必要があります。

### 3. 行動を目標角に変換してサーボに送る

[制御処理](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/control.rs#L810-L983) は、通常歩行時に各軸の `目標角 = 基準角 + スケール × 推論出力` を求めます。続いて [安全処理](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/safety.rs#L397-L455) で非有限値を拒否し、目標角をサーボの動作範囲（±π）に収めます。関節ごとの可動範囲では制限しません。操作指令が途絶えた場合は、既定で 500 ms 後に速度指令をゼロにします。これは立位を保つ制御を続けられる動作で、転倒時の脱力とは別の処理です（[タイムアウト設定](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd-params/src/lib.rs#L3497)、[安全設定](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L284-L324)）。

[Sync Write](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/bus.rs#L1-L12) で、各軸の Goal Position をまとめて書き込みます。[XL330 内部の位置制御器](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/#goal-position116) が、現在角と目標角に応じてモーターを駆動します。Linux 側が送るのは位置で、PWM の生成はサーボ側が担当します。次の周期で実際の位置と速度を読み、動作の結果を推論に反映します。

## この開発環境との対応

| 比較項目 | 純正実機 | 純正シミュレーション | このプロジェクトの SDK SIL |
|---|---|---|---|
| 制御本体 | Rust `robotd` | 同じ `robotd --sim` | [Python ランタイム](../../../../sdk/robot/microduck/runtime.py) とユーザー制御プログラム |
| センサーと駆動 | Dynamixel バス | `RemoteIo` 経由で MuJoCo の `duck-body` | MuJoCo と BAM アクチュエータモデル |
| 観測経路 | `robot.state` など | 純正 IPC | [ROS 2 配信](../../../../sdk/sim/microduck/sil.py)、Lichtblick、MCAP |

[純正シミュレーション](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/robot/simulation.md#L1-L20) は、機体 I/O の実装を差し替えて動かします。純正の指令処理や安全判定まで検証したい場合は、こちらが適しています。このプロジェクトの [SDK ビルド](../../../../sdk/build) と [SIL](10-microduck.md) は、従来型の 61 入力・14 出力を使います。ここで生成した実行ファイルを、純正 `robotd` が直接ロードする仕組みはありません。

### 実機のデータを ROS 2 で観測する仕組み

[純正 SIL と実機観測](04-robotd.md) は、共通の変換ブリッジを使います。このブリッジは、`robotd` が所有する UART に別プロセスからアクセスすることはせず、`robot.subscribe` で [RobotState](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L5767-L5917) を購読し、ROS 2 に変換してから Lichtblick と rosbag2 の MCAP 記録に渡します。

| SIL の表示項目 | 純正データを変換する際の注意 |
|---|---|
| `/microduck/joint_states` | 位置と速度を使用。effort には電流を A に換算して入れる（robotd の電流 mA × 0.001。トルク N·m ではない） |
| `/microduck/imu` | 胴体の四元数は w,x,y,z から ROS の x,y,z,w に並べ替える。起動時の yaw は任意。加速度がない場合は `linear_acceleration_covariance[0] = -1` で欠測を示す |
| `/microduck/base_pose` と `/tf` | シミュレーターの世界座標の真値は実機から得られない。オドメトリの推定値と胴体基準のリンク姿勢を区別する |
| 時刻 | `t_ns` は単調時計。収録時に ROS 時刻との対応を記録し、UNIX 時刻として直接扱わない |

[開発環境の全体構成](../Environment/01-system.md) にある ROS 2 の可視化・記録系は、純正の制御ループの外側に位置付けています。

[os]: https://github.com/pollen-robotics/microduck_yocto/blob/fca0be14a95cfc06c7be5176aaa860ce2fceef04/README.md#L1-L44
[app]: https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/README.md

