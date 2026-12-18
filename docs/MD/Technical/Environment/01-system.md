# 01　開発環境のシステム構成

ビルド、可視化、記録は機体の外で行い、実機には対象 CPU 用のアプリを配布します。PC、SDK、純正ソフトウェアの通信経路は、機種別の構成図に示します。

| 機種 | PC から機体へ | 機体内の SDK と純正側の接点 |
|---|---|---|
| [Microduck](../Microduck/01-microduck-architecture.md) | SSH で配布・ソケット転送。lwrcl 版は Zenoh でも通信 | 純正 robotd の Unix ソケットで JSON-RPC |
| [RoboMaster S1](../RoboMaster-S1/01-s1-architecture.md) | 導入と復元は USB、アプリ管理は Wi-Fi TLS、観測は Wi-Fi Zenoh（TCP 17674～17677 とアプリ別ポート）、TLS は TCP 38652 | 純正 Scratch の起動処理と DUSS の計測配信 |

## PC 上の開発環境

この開発環境は、Microduck のシミュレーションと学習、RoboMaster S1 の Android アプリ開発に対応しています。観測の基盤になる ROS 2、Zenoh、MCAP は両機種で共有します。ホストで使うのは Docker Engine と Compose、それに操作用のシェルとブラウザで、ROS 2、Python、クロスコンパイラは各コンテナの中に入っています。ただし、GPU を使う処理を動かすホストには、対応するドライバーと NVIDIA Container Toolkit が必要です。

```mermaid
flowchart LR
  Host["ホスト<br/>Compose CLI・ブラウザ"]
  subgraph Compose["Docker Compose · 開発環境"]
    Gateway[TLS リバースプロキシ gateway]
    Browser[Google Chrome]
    Setup["setup-tools<br/>固定リビジョンと公式モデルの取得"]
    KDE["desktop<br/>KDE / Selkies・Robot Control Center・RViz"]
    Dev["dev<br/>ROS 2 Jazzy・MuJoCo SIL・Isaac リレー"]
    Body["MuJoCo · body_server"] <-->|TCP 7801| Daemon["純正 robotd --sim"]
    Daemon -->|Unix socket| State["robot.state → ROS 2"]
    State --> Router
    State -->|rosbag2| Files
    Router["router<br/>Zenoh"]
    GHCR["GHCR · lwrcl-yocto-sdk / lwrcl-yocto"] --> SDKYocto
    GHCR --> ARM
    KDE --> Project["CMake · RobotSDK"]
    Project -->|Android NDK| NDK["S1 · ARMv7 / ARM64"]
    NDK --> Client["S1 アプリの Wi-Fi 配布"]
    KDE --> Peer["S1 を直接購読する Zenoh ピア"]


    Project -->|sil| SILNode["x86_64 · CTest / duck_node"]
    SILNode <-->|状態・速度指令| Router
    SILNode <--> Daemon
    Project -->|stock| Stock["ARM64 静的リンク"]

    Project -->|yocto| SDKYocto["lwrcl-sdk · Yocto クロスビルド"]

    SDKYocto -->|ARM64 ELF| ARM["lwrcl-arm64 · Yocto rootfs / QEMU"]
    ARM --> Middleware["Cyclone DDS + RouDi / Fast DDS / Zenoh"]
    Lwrcl["lwrcl 観測ノード<br/>MuJoCo / Isaac の関節状態"]
    Bridge["foxglove<br/>ROS 2 → WebSocket"]
    Viz["lichtblick<br/>ライブ 3D"]
    Nav["mcap-navigator<br/>記録の再生"]
    Isaac["isaac<br/>USD 変換・PhysX・PPO・目標追従"]
    RL["microduck-train<br/>mjlab GPU"]
    Cross["android<br/>クロスコンパイル"]
  end
  SDK[("sdk/<br/>実機・シミュレーションソース")]
  Share[("Host Shared Files")]
  Src[("vendor/<br/>Microduck・学習資産・lwrcl")]
  Files[("workspace/ 自分のアプリ・結果・MCAP<br/>artifacts/ ビルド出力・キャッシュ")]
  Stock -->|SSH| Robot["Microduck 実機・追加アプリ"]
  Robot -->|Unix JSON-RPC| Factory["Microduck 純正 robotd"]
  Factory -->|SSH ソケット転送| State
  SDKYocto -->|SSH| Custom["Microduck 独自 OS 構成"]
  Client <-->|Wi-Fi TLS| S1["S1 実機・Launcher"]
  S1 <-->|DUSS| DJI["DJI 純正サービス"]
  KDE -->|純正 SIL| Daemon
  Host -->|起動・操作| Compose
  Host -->|HTTPS / WSS| Gateway
  Gateway --> KDE
  Gateway --> Nav
  Nav -->|任意・rclone 読み取り| Archive["クラウド録画"]
  Gateway --> Viz
  Gateway --> Bridge
  KDE -->|ホスト Docker ソケット| Compose
  SDK --> Build["sdk/build · C++17"]
  User["ユーザーコード・ONNX"] --> Build
  Build --> Bin["artifacts/bin · Linux 実行ファイル"]
  KDE -->|実行ファイル選択| Bin
  Bin -->|制御プロセス| Dev
  Share <-->|読み書き| KDE
  KDE -->|起動| Browser
  Isaac -->|PhysX テレメトリ| Dev
  Browser -->|HTTPS / WSS| Gateway
  Browser -->|X11| KDE
  Setup --> Src
  Src --> Dev
  Src --> Isaac
  Src --> RL
  KDE <-->|ROS 2| Router
  Dev <-->|ROS 2| Router
  Router --> Lwrcl
  Lwrcl -->|診断| Router
  Router --> Bridge
  Isaac -->|時系列ファイル| Files
  Files -->|Isaac リレー| Dev
  Dev -->|記録| Files
  Files -->|読み取り専用| Nav
  RL --> Files
  Cross --> Files

```

## このプロジェクトに含まれるもの

| コンテナ・構成 | 機能とソース |
|---|---|
| `setup-tools` | 学習用の外部依存を `config/sources.lock` のコミットで取得。Microduck の公式モデル、BAM を使う推論コード、公式 ONNX チェックポイントを `vendor/` に配置 |
| `dev` / `desktop` | Microduck の MuJoCo ビューアと 50 Hz の公式ポリシー実行、ROS 2 の試験指令、MCAP 記録・再生 |
| `desktop` | KDE / Selkies ベースからユーザーイメージを構築。ベースは GHCR または同梱ソースから取得。開発用ターミナルや RViz を備え、GUI コンテナからシミュレーターを起動可能 |
| `router` / `lwrcl` | ROS 2 Jazzy の `rmw_zenoh_cpp`、lwrcl の C++ 診断と Microduck 関節状態の検査。Microduck の MuJoCo 系と Isaac 系を別トピックで扱う |
| `foxglove` / `lichtblick` / `mcap-navigator` | WebSocket によるライブ観測、tatsuyai713 の MCAP Navigator、Lichtblick の 3D・プロット表示、保存済み MCAP の閲覧 |
| `lwrcl-sdk` / `lwrcl-arm64` | [Yocto クロスビルドと ARM64 実行](../Microduck/11-lwrcl-yocto.md) |
| `microduck-app` | [自作アプリ](../Microduck/06-microduck-app.md)の x86_64・ARM64 ビルド、SSH 転送、実機起動と照合 |
| `robotd` | [純正 SIL と実機観測](../Microduck/04-robotd.md)。MuJoCo、純正 Rust デーモン、ROS 2 ブリッジ、MCAP 収録 |
| `microduck-train` | 公式 Microduck mjlab の GPU 歩行 PPO |
| `isaac` | Isaac Sim 5.1 / Isaac Lab 2.3.1、公式 MJCF の USD 変換、Microduck の目標追従と直立 PPO、S1 の目標追従 PPO と PhysX 並列シーン。[学習の構成](../Isaac-PPO.md) |
| `dev` の Isaac リレー | Isaac の時系列を ROS 2 に中継し、lwrcl と Lichtblick から観測できるようにする。同じ時系列を MCAP として保存 |
| `s1-adb` | USB または TCP 経由の ADB 接続、ABI 判定、転送・照合・実行 |
| `s1-observer` | S1 アプリが送る UDP テレメトリを ROS 2 に変換し MCAP に保存 |
| `android` | lwrcl 診断ノードの Android ARM64 ELF |
| 共有ディレクトリ | `sdk/robot/` は C++ 制御と ROS 観測、`sdk/sim/` はシミュレーターと学習。 `dev-env/` は Compose・コンテナ・設定・操作スクリプト、`vendor/` は外部ソース、`artifacts/` は作り直せるビルド出力とキャッシュ。リポジトリ直下の `workspace/` は利用者のアプリ、学習設定、結果、機体の登録情報、`docs/` は文書 |

LeRobot は、取得できる外部ソースとして登録してあります。GPU 用の構成をどこまで検証したかは、[Microduck 手順](../Microduck/10-microduck.md) を見てください。

実機の OS、センサー、歩行推論、サーボ制御については、[Microduck 純正実機の内部構成](../Microduck/02-microduck-internals.md) で説明しています。

## ノード間通信の経路

ROS 2 と LWRCL のノードは、どちらも Zenoh のピアとして直接つながります。同じ環境の中では共有メモリ（SHM）、外との間では TCP を使います。切り替えは Zenoh が接続ごとに自動で行います。

| 範囲 | 経路 | 設定 |
|---|---|---|
| S1 実機の機体内 | SHM | [s1_project_device.py](../../../../sdk/tools/s1_project_device.py) |
| Microduck 実機の追加アプリ同士 | SHM。ロックできるメモリが 16 MiB 未満、または `/dev/shm` に書けない場合は TCP | [duck-peer](../../../../sdk/tools/duck-peer) |
| SIM の同じコンテナ内 | SHM | [zenoh-session.json5](../../../../dev-env/config/zenoh-session.json5)、[zenoh.bash](../../../../sdk/robot/s1/ros2/zenoh.bash) |
| 別のコンテナ、Lichtblick への中継、実機と PC の間 | TCP | 同じ設定。コンテナごとに `/dev/shm` が分かれているため |
| Microduck の SDK と純正 robotd | Unix ソケット | 純正の仕様 |

[Compose のルーター](../../../../dev-env/config/zenoh-router.json5) はピア同士を引き合わせ、外部クライアントを中継します。ピア間のデータは通りません。

Zenoh 1.10.1 で共有メモリを使うときは、次の 2 点を守ります。どちらも実際のコンテナで再現した問題です。

- **memlock を無制限にします。** 受信側は相手ごとのプール（16 MiB）をすべてメモリに固定します。Docker の既定値 64 MiB では、送信元が 4 つ以上になるとメッセージが警告なしに欠落します。Compose では `memlock: -1` を設定しています。
- **同じ UID で実行します。** root と一般ユーザーを混ぜると、片方だけが共有メモリを開けてデータが壊れます。root の対話シェルは自動で TCP に切り替わりますが、`docker exec -u root` から直接 `ros2` を実行しないでください。

動作は `sdk/tests/zenoh_shm/run.sh` で確認できます。専用のコンテナで、同じコンテナ内は SHM、別コンテナは TCP になること、欠落と破損がないことを調べます。

### 画像のコピー回数

S1 実機の `camera/image_raw` は、カメラのメモリから SHM 上の ROS 2 メッセージへ 1 回だけコピーします。[zero_copy.hpp](../../../../sdk/robot/zero_copy.hpp) の `ImagePublisher` を使い、空きがなければ通常のメモリから送ります。受信側で画素のコピーも省く場合は、同じヘッダーの `ImageSubscription` を使います。コールバックは Zenoh のスレッドで動くので、処理は短くしてください。
