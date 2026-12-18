# 01　RoboMaster S1 のシステム構成と通信

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 01　全体像と各部の役割

この文書では、S1 の SDK を構成するプログラムがどこで動き、どの経路で通信し、どの安全機構で走行を止めるかを説明します。対象は S1 のアプリを作る開発者と SDK の保守担当者です。操作手順は [User の S1 ガイド](../../User/RoboMaster-S1/00-start.md) にあります。

ボール追従では、S1 内で GPU が縮小したカラー画像を機体内中継が LWRCL Native の共有メモリに渡し、ARM アプリが CNN 推論と制御判断を行います。PC は学習、Wi-Fi 配布、実行管理とログ取得を担当します。[画像トピックと性能計測](06-s1-topics.md) に各区間の仕様があります。

対象の機体は L1860（Android 4.4.4、API 19、ARMv7）です。アプリは S1 の Android 上で一般ユーザー（UID 29051）として動きます。PC でクロスコンパイルした C++17 の実行ファイル（[クロスビルド環境](../Environment/04-cross.md)）を Wi-Fi で配布し、SIM では同じソースを x86_64 用にビルドします。

| 構成要素 | 場所 | 役割 |
|---|---|---|
| 純正サービス | S1 | 車体の駆動と、姿勢・車輪・電池の計測。`dji_hdvt_uav` が SDK に計測値を供給 |
| Launcher（`s1_wifi`） | S1 | 起動処理、純正の画像認識とカメラの停止・復元、Wi-Fi の TLS 接続、走行許可と停止の管理 |
| アプリ管理（`units.py`） | S1 | 配布データの展開、アプリの起動・停止・自動起動 |
| 配信ノード 4 つ | S1 | `s1_hw`、`s1_camera`、`s1_mic`、`s1_telemetry`。計測・映像・音声の配信と指令の受信 |
| ユーザーアプリ | S1 | `io.yaml` から生成した C++ の ROS 2 ノード。常駐登録または一時実行 |
| 機体内中継（`onboard_relay`） | S1 | Native アプリだけに付属。`io.yaml` で指定した信号だけを中継 |
| `s1` コマンドと開発コンテナ | PC | ビルド、配布、観測、記録、SIM、学習 |

用語: LWRCL は rclcpp 互換の API を持つ軽量な ROS 2 実装で、機体のノードとアプリはこれで書かれています。Zenoh はピア同士が TCP で直接つながる通信方式で、PC 側の ROS 2 は rmw_zenoh で参加します。

| 知りたいこと | 参照先 |
|---|---|
| 起動順序、権限、カメラと映像の処理 | [02　サービス構成と映像処理](02-s1-services.md) |
| コマンドの一覧 | [03　s1 コマンド](03-s1-development.md) |
| 機体の登録、純正状態への復旧 | [04　機体の登録と復旧](04-robomaster-s1.md) |
| 観測と記録 | [05　Lichtblick での観測](05-s1-lichtblick.md) |
| トピックの名前・型・指令の上限 | [06　ROS 2 トピック](06-s1-topics.md) |
| アプリの API | [07　ネイティブ SDK の API](07-s1-api.md) |
| 配布データの形式、展開先、起動条件 | [12　Wi-Fi 配布と機体内実行](12-s1-deployment.md) |

## 02　PC と機体の通信経路

```mermaid
flowchart TB
  subgraph S["S1 本体 Android API 19"]
    subgraph F["DJI 純正"]
      D["車体サービス dji_hdvt_uav"]
      X["Scratch 起動処理"]
    end
    subgraph K["この SDK"]
      L["Launcher s1_wifi"]
      U["units.py"]
      T["s1_telemetry"]
      H["s1_hw"]
      I["s1_camera"]
      M["s1_mic"]
      A["Zenoh アプリ"]
      N["Native アプリと中継"]
    end
    X -->|導入時に追加した呼び出し| L
    L -->|起動・管理要求| U
    U -->|起動| T & H & I & M
    U -->|配布・起動| A & N
    L -->|走行許可| T
    D <--> T
    T & H & I & M <-->|"Zenoh（共有メモリ）"| A & N
  end
  subgraph P["開発 PC"]
    C["s1 コマンド"]
    R["ROS 2・記録・Lichtblick"]
  end
  C -. USB で導入と復元 .-> K
  C <-->|"TLS 38652 管理 / 38653 停止"| L
  T & H & I & M <-->|"Zenoh TCP（Wi-Fi）"| R
  A & N <-->|アプリ別ポート| R
```

- USB を使うのは、SDK を導入・更新する `s1 setup` と、純正の起動状態に戻す `s1 restore` だけです。登録後は、アプリの配布・起動・停止・観測を Wi-Fi で行います。
- アプリの管理は Launcher の TLS 接続を通り、機体ごとの鍵で認証します。計測・映像・指令などのトピックは、PC が機体の各ノードへ Zenoh で直接接続して受け渡します。PC に制御用の中継プロセスはありません。
- 常駐登録したアプリは PC を切断した後も動き続けます。一時実行のアプリは TLS 接続が切れると停止し、機体から撤去されます。
- `sdk/raw` などの機体トピックは、実機では配信ノードが、SIM ではシミュレーターが配信します（第 8 節）。

## 03　ポートと通信方式

| TCP ポート | 待ち受け | 用途 |
|---|---|---|
| 38652 | Launcher（`wlan0` のアドレス） | TLS。アプリ管理（`APP1`）、走行許可の更新（`BENCH_KEEP`）、機体情報、校正、スピーカー、再起動 |
| 38653 | Launcher（`wlan0` のアドレス） | TLS。ソフトウェア停止（`s1 estop`）専用。管理接続の処理を待たない |
| 17674 | `s1_hw` | Zenoh。機体情報・負荷 |
| 17675 | `s1_camera` | Zenoh。映像 |
| 17676 | `s1_mic` | Zenoh。音声 |
| 17677 | `s1_telemetry` | Zenoh。車輪・姿勢・電池・指令 |
| 17678 以降 | ユーザーアプリ | Zenoh。空いている番号をアプリごとに割り当て |

- TLS は 1.2、暗号スイートは `TLS-PSK-WITH-AES-128-GCM-SHA256`、鍵は登録時に作る機体ごとの 32 バイトの事前共有鍵です。証明書は使いません。
- 配信ノードは全インターフェースで待ち受け、マルチキャスト探索を使いません。アプリは機体内のループバックと、Wi-Fi の IPv4 アドレスが取れればそのアドレスで待ち受け、4 つの配信ノードと起動済みのアプリへループバックで接続します。
- 機体内の Zenoh は共有メモリ（`/tmp/s1-zenoh`）でペイロードを渡します。領域は `s1_camera` が 6 MiB、ほかの配信ノードが 256 KiB、各アプリが 1 MiB で、機体の 32 MiB の tmpfs を共有します。接続直後や領域不足のときは TCP 転送に戻る場合があります。
- PC は `peer-ros2.bash` などで、登録済みの全機体の 17674～17677 と、管理応答で受け取ったアプリのポート（`app-ports.json`）へ接続します。
- **Zenoh のトピック通信は暗号化も認証もされていません。** 信頼できるネットワークで使ってください。IMU とオドメトリだけは、署名付きのトピックを Native アプリで検証できます（[Robot SDK の認証付きテレメトリ](../Robot-SDK.md)）。

## 04　ROS 2 の名前空間と PC からの参加

- S1、Microduck、SIM はいずれも ROS 2 の既定ドメイン（0）を使います。`ROS_DOMAIN_ID` は設定しません。
- 実機の名前空間は `/s1_機体ID`、S1 の SIM は `/sim` です。機体 ID は登録時に決まり、ハイフンはアンダースコアに変わります。アプリには環境変数 `S1_NAMESPACE` で渡されます。
- 同じドメインでも、Zenoh の接続先が異なるノード同士は互いを見つけられません。PC の端末は、機体の接続先を設定してから ROS 2 を使います。

| PC での参加方法 | 内容 |
|---|---|
| `s1 topic`、`s1 node` | `list`、`info`、`echo` だけを受け付ける確認用コマンド |
| `s1 live`、`s1 record`、`s1 lichtblick real` | 観測と記録（[05](05-s1-lichtblick.md)） |
| `source /sdk/tools/peer-ros2.bash s1` | 標準の `ros2` コマンドを使う端末の設定。`RMW_IMPLEMENTATION=rmw_zenoh_cpp` を選び、`ROS_DOMAIN_ID` を消し、登録済みの機体とアプリのポートを接続先にする |
| `ROBOT_ZENOH_PEER=HOST:PORT` | Docker や WSL の NAT でマルチキャストが通らないときの接続先の明示 |

標準の ROS 2 CLI で機体を確認する例です。新しい Bash 端末で実行します。Microduck では引数を `duck` に替えます。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 topic list --no-daemon -t
```

コンテナを古い設定で起動していて `ROS_DOMAIN_ID` が残っている場合は、現在の Compose 設定でコンテナを作り直してください。

## 05　アプリの通信方式（Zenoh と Native）

機体用のアプリは、ビルド時に通信方式を選びます。既定は `zenoh` で、`--backend` または `s1 config set lwrcl.backend native` で変えられます。

| 項目 | `zenoh`（既定） | `native` |
|---|---|---|
| アプリの通信 | アプリ自身が Zenoh のピア。配信ノードと PC に直接つながる | アプリは LWRCL Native（機体内のプロセス間通信）だけを使う。同梱の中継 `lib/onboard_relay` が Zenoh との間をつなぐ |
| `io.yaml` | `relay` は不要 | `relay` に中継する信号名を書く（必須） |
| Zenoh から受け取れる入力 | すべてのトピック | `odom`（`pose`）、`imu`、`joint_states`（`joints`）、カメラの輝度画像だけ。形式と時刻（200 ms 以内、逆行・重複なし）を検査 |
| 専用の機能 | なし | 画像入力 `camera_yuy2`・`camera_gray`・`camera_patches`・`camera_small`、署名検証 `relay_auth`、一時追従 `follow_rates` |
| SIM | `--sim` で使える | 機体内専用。SIM への配布はできない |

Native アプリの実行ファイルは起動時に `lib/onboard_relay` を子プロセスとして起動し、`io.yaml` から計算した契約値が一致することを確かめてから本体を動かします。中継が起動できなければ本体は起動せず、中継が途中で終了すれば本体も止まります。プロセス間通信の場所は `$HOME/ipc`（アプリのディレクトリ内）です。中継は 5 秒ごとに、信号ごとの転送数、破棄数、最大遅延をアプリのログへ書きます。

```bash
s1 project deploy myapp --backend native
s1 project start myapp
```

中継の生成は [relay/build](../../../../sdk/robot/relay/build)、入力の検査は [guard.hpp](../../../../sdk/robot/relay/guard.hpp)、起動の監視は [supervise.cpp](../../../../sdk/robot/relay/supervise.cpp) にあります。画像入力の仕様は [06 の第 5 節](06-s1-topics.md) を見てください。

## 06　走行許可とソフトウェア停止

アプリを起動する権限と、車輪・ジンバルを動かす許可は別です。車輪とジンバルの指令は、次の許可が有効な間だけ実行されます。

| 段階 | 仕様 |
|---|---|
| PC → Launcher | ベンチ試験中の PC（`s1 bench` など）が、TLS 接続で約 100 ms ごとに `BENCH_KEEP` を送る。Launcher は受信のたびに期限を 400 ms 後に延ばす。期限切れ後の `BENCH_KEEP` では復活しない |
| Launcher → `s1_telemetry` | Launcher が 100 ms ごとに許可の有無を通知する。`s1_telemetry` は最後の許可通知から 400 ms だけ指令を実行し、不許可の通知で直ちに止める |
| `s1_telemetry` の監視 | 車輪の指令が 200 ms、ジンバルの指令が 300 ms 途切れると停止。許可がない指令には `bench session required` を返す |
| ソフトウェア停止 | `s1 estop stop` が TCP 38653 の別接続で停止を要求する。Launcher は許可を無効にし、管理接続を切断し、`s1 estop reset` まで新しい管理接続と許可の更新を拒否する |

- 実行状態の照会（`POLL`）だけでは許可は延びません。TLS 接続が切れると、許可の失効、一時アプリの終了、ファイルの撤去が順に起こります。時点はそれぞれ異なります。
- ソフトウェア停止は常駐アプリのプロセスを止めません。停止の状態はメモリ内だけに保持し、再起動で消えます。Wi-Fi、電源、Launcher は通常の経路と共有するので、独立したハードウェア非常停止の代わりにはなりません。詳細は [Robot SDK のソフトウェア停止](../Robot-SDK.md) にあります。
- SIM には守る対象の実機がないため、走行は常に許可されています。指令の上限は [06 の第 3 節](06-s1-topics.md) を見てください。

```bash
s1 estop status
```

## 07　CPU 配置と計算量の目安

純正の `dji_scratch.py` は CPU 0 と 1 を使います。SDK のプロセスは Zenoh のスレッドを作る前に CPU を指定します（[cpu_placement.h](../../../../sdk/robot/s1/cpu_placement.h)）。

| プロセス | 指定する CPU |
|---|---|
| `s1_hw`、`s1_camera`、`s1_mic`、カメラ取得の処理 | CPU 3 |
| `s1_telemetry` | CPU 4 |
| 機体情報の照会処理（`s1_hw_query`） | ビルド設定 `S1_HW_CPU4` が有効なときだけ CPU 4 |
| ユーザーアプリ | SDK は指定しない。Launcher が起動時に CPU 2・3 への配置を試した結果を `s1 wifi-status` の `app_probe` で表示 |

NEON（各 CPU が持つベクトル演算機能）で計算した時間も CPU の使用時間に含まれます。各プロセスが実際に使える CPU の範囲は、プロセスごとに異なります。

| 設計項目 | まず試す構成 |
|---|---|
| 制御周期 | 50 Hz なら 1 周期 20 ms。推論を 5 ms 程度に収め、残りを入出力と遅延に確保 |
| モデル | 単一スレッド、バッチ 1、FP32 の全結合と ReLU で、約 100 万 MAC 以下から開始 |
| メモリ | 重みは 4 MiB 程度から。入力、作業領域、ライブラリを含めた RSS を測る |
| 通信 | 観測の時刻を記録し、受信待ち、前処理、推論、出力の時間を別々に集計 |
| 検証 | 期限超過の件数と最大遅延、センサーの欠落、連続運転中のメモリ増加 |

- 全結合層の入力幅を I、出力幅を O とすると、1 サンプルの積和は I × O 回、FP32 の重みは I × O × 4 バイトです。512 × 512 を 4 層使うと 1,048,576 MAC、重みは 4 MiB です。畳み込みや画像の変換では、積和回数が同じでも時間が変わります。
- この機体では MemAvailable が得られません。MemFree は追加で確保できる量の保証ではないので、重みの読み込み前後と連続実行中に RSS と MemFree を記録します。フレームや履歴を上限なくキューに積まないでください。
- 上の目安は、カメラとマイクを使わない短時間の実測から決めた出発点です。測定条件と結果は [Research の CPU・メモリ・NEON 処理量](../../Research/RoboMaster-S1/capacity.md) にあります。実際のモデルと配信条件で測り直してください。

## 08　PC 上の MuJoCo と SIL

SIL（Software in the Loop）は、機体用と同じアプリのソースを PC でビルドし、SIM の S1 につないで動かす試験です。

```mermaid
flowchart TB
 A["ROS 2 アプリ / 記録シナリオ"] -->|速度・カメラ・LED| D["S1 Driver"]
 P["学習済み C++ アプリ"] -->|速度候補| S["SIL の目標到達試験"]
 S --> D
 D --> M["MuJoCo 500 Hz"]
 M --> I["加速度・角速度・関節角・接触"]
 M --> C["カメラ 1280×720 / 30 fps"]
 C --> H["PyAV / libx264"]
 C -->|NV12| R
 H --> F["ffmpeg_image_transport 購読中だけ復号"]
 I -->|機体と同じ 151 バイトの通知| T["s1_onboard 実機の配信プログラムを PC 用にビルド"]
 T --> R["ROS 2 Jazzy / rmw_zenoh"]
 T -->|車輪・ジンバル・LED の指令| D
 D -->|表示灯| R
 H -->|H.264| R
 F -->|BGR8| R
 R --> L["Lichtblick / MCAP"]
 R -->|オドメトリ| P
```

- `s1_onboard` は、実機の `s1_telemetry`、`s1_hw`、`s1_mic` と同じソースから PC 用にビルドしたプログラムです。`robomaster_driver` が機体のバスの代わりに応答し、起動時に 3 つのプロセスを開始して、終了時に止めます。実機側のソースを変更すると、次に SIM をビルドしたときに反映されます。
- カメラだけは機体のエンコーダーを使えないため、SIM 用に別に実装しています。
- SIM のトピックと実機との違いは [06 の第 4 節](06-s1-topics.md)、操作は [06　SIL での動作確認](../../User/RoboMaster-S1/06-sil.md) にあります。

## 09　物理モデルと実機の差

物理モデルは [s1.xml](../../../../sdk/robot/s1/ros2/s1_ros2/models/s1.xml) です。時間刻みは 2 ms（500 Hz）です。自由度は、平面上の X・Y・方位、四輪、カメラの左右・上下を合わせた 9 です。駆動力と反力トルクは、各輪の周速と、車体速度をローラー方向に投影した速度との差から、上限付きで求めます。表示用の形状と座標系は S1 の URDF から取っています。

| 経路 | 出力と確認箇所 |
|---|---|
| MuJoCo の accelerometer と gyro | `/imu`。SDK の生値表現を経て ROS の前・左・上の軸へ変換 |
| 四輪の角度と速度 | 1 回転 32768 カウントの ESC 表現。実機と同じ EncoderTracker を通して `/sdk/encoders` に出力 |
| カメラの姿勢 | `/joint_states` の `gimbal_joint` と `blaster_joint`。`robot_state_publisher` がこの値から TF を計算し、MuJoCo は同じ関節姿勢で描画 |
| 実機・SIM 共通の映像 | `camera/image_color` は H.264（CompressedVideo）、`camera/image_raw` は NV12 |
| SIM だけの映像 | `camera/image_color/ffmpeg` と `camera/image_h264` は同じ H.264 を別の型で配信。`camera/image_decoded` は復号した BGR8 で、画素を使う表示向け |
| 表示灯 | `/sdk/display` は要求、`/sim/markers` は各時刻の色と表示状態 |
| 診断 | `/sdk/watchdog` と `/diagnostics`。走行指令が 200 ms 途切れると、実機と同じ処理で停止 |

- センサーの取付誤差やノイズ、通信障害はモデル化していません。
- マイクの音声は、モーターの回転と `cmd_sound` から合成した音です。ボタンは押されていない状態の固定値を返します。
- 物理パラメーターはシミュレーション用に決めた値で、実機との誤差は校正していません。
