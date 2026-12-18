# 01　開発環境のシステム構成

この章では、PC 上の開発環境を構成するコンテナ、ブラウザから使う公開ポート、コンテナ間と機体との通信経路を説明します。対象は、開発環境の動きを理解したい開発者と保守担当者です。セットアップの手順は [リポジトリ直下の README](../../../../README.md)、`run-dev` のコマンド一覧は [開発環境のコンテナ構成と run-dev](../../../../dev-env/README.md) にあります。

## 概要

ビルド、シミュレーション（SIM）、学習、可視化、記録は PC の Docker コンテナで行い、実機には対象 CPU 用にビルドしたアプリだけを配ります。ホストに必要なのは Docker Engine、Docker Compose v2、操作用のシェルとブラウザです。ROS 2 Jazzy、Python、クロスコンパイラは各コンテナに入っています。GPU を使う処理（Isaac Lab、Microduck の mjlab 学習、NVENC）には、ホストの NVIDIA ドライバーと NVIDIA Container Toolkit が必要です。

用語: ROS 2 の通信には Zenoh（`rmw_zenoh_cpp`）を使います。LWRCL は ROS 2 互換の軽量 C++ ライブラリで、SDK のアプリが使います。MCAP は時刻付きの記録ファイル、Lichtblick は記録とライブデータの表示アプリ、MCAP Navigator は記録ファイルを選んで Lichtblick で開く Web アプリです。

```mermaid
flowchart LR
  Browser[ホストのブラウザ]
  subgraph Compose[Compose プロジェクト robot-dev-env]
    Gateway[gateway TLS 終端]
    Desktop[desktop KDE と Selkies]
    Chrome[browser Chrome]
    Lichtblick[lichtblick]
    Navigator[mcap-navigator]
    Foxglove[foxglove WebSocket]
    Router[router Zenoh]
    Dev[dev ROS 2 と SIL]
    Sim[s1-sim と robotd]
    Train[isaac と microduck-train]
  end
  Files[(workspace と artifacts)]
  Robot[実機 S1 と Microduck]
  Browser -->|HTTPS と WSS| Gateway
  Gateway --> Desktop
  Gateway --> Lichtblick
  Gateway --> Navigator
  Gateway --> Foxglove
  Chrome -->|X11| Desktop
  Foxglove --- Router
  Dev --- Router
  Sim --- Router
  Desktop --- Router
  Navigator -->|読み取り専用| Files
  Dev --> Files
  Sim --> Files
  Train --> Files
  Desktop -->|Wi-Fi と SSH| Robot
```

## Compose のサービス

定義は [compose.yaml](../../../../dev-env/compose.yaml) です。プロファイルが空欄のサービスは常に起動対象、それ以外は `--profile` を指定したときや `compose run` で使います。

| サービス | プロファイル | イメージ | 役割 |
|---|---|---|---|
| `gateway` | — | `robot-dev-gateway:local` | nginx の TLS リバースプロキシ。下の公開ポートを受け持つ |
| `router` | — | `robot-dev-ros:jazzy` | Zenoh ルーター（`rmw_zenohd`）。内部ネットワークの TCP 7447 |
| `dev` | — | `robot-dev:jazzy` | ROS 2 Jazzy の開発シェル、Microduck の MuJoCo SIL、MCAP の記録と再生 |
| `certificates`、`setup-tools` | setup | `robot-dev-gateway:local`、`robot-dev-setup:24.04` | TLS 証明書の作成、外部ソースとモデルの取得 |
| `desktop` | gui | `robot-dev-desktop:kde` | KDE デスクトップ。Robot Control Center、開発ターミナル、RViz |
| `browser` | gui | `robot-dev-desktop:kde` または `robot-dev-browser:nvidia` | Chrome。KDE の X11 に表示 |
| `lichtblick`、`mcap-navigator` | gui | `robot-dev-lichtblick:local` | ライブ表示と、保存した MCAP の閲覧 |
| `foxglove` | gui | `robot-dev-ros:jazzy` | Foxglove Bridge。ROS 2 を WebSocket（8765）で中継 |
| `s1-sim`、`s1-foxglove` | s1-view | `robot-dev-s1-sim:jazzy`、`robot-dev-ros:jazzy` | S1 の MuJoCo SIM と学習（`s1 train`）、S1 用の WebSocket 中継 |
| `robotd`、`microduck-app`、`duck-foxglove` | robotd | `robot-dev-robotd:local` ほか | Microduck 純正 robotd の SIL、Microduck アプリの x86_64・ARM64 ビルド、Microduck 用の WebSocket 中継 |
| `lwrcl`、`microduck-observer` | lwrcl | `robot-dev-lwrcl:jazzy` | LWRCL の診断ノードと Microduck 関節状態の観測 |
| `lwrcl-sdk`、`lwrcl-arm64` | yocto | `robot-dev-lwrcl-cross:local`、`robot-dev-lwrcl:yocto` | [Yocto のクロスビルドと ARM64（QEMU）実行](../Microduck/11-lwrcl-yocto.md) |
| `s1-adb`、`s1-observer` | s1 | `robot-dev-s1-adb:local`、`robot-dev:jazzy` | USB・TCP 経由の ADB、S1 のテレメトリを ROS 2 と MCAP に変換 |
| `android` | cross | `robot-dev-android:ndk-r28c` | Android ARM64 のクロスビルド。[04　クロスコンパイル](04-cross.md) |
| `microduck-train` | microduck-training | `robot-dev-microduck:cuda12.9` | Microduck の学習（mjlab の GPU PPO と `duck train`） |
| `isaac` | isaac | `robot-dev-isaac:2.3.1` | Isaac Sim 5.1.0 / Isaac Lab 2.3.1。[06　学習の実行基盤](06-learning.md) |

`./dev-env/scripts/workspace` は、ホストに NVIDIA GPU があると次の追加設定を重ねます。

| 追加設定 | 条件 | 内容 |
|---|---|---|
| `compose.browser-nvidia.yaml` | Docker が NVIDIA GPU を公開していて、`ROBOT_BROWSER_GPU` が `software` でない | Chrome の WebGL を Vulkan で処理し、NVDEC の復号サービスを起動 |
| `compose.desktop-nvidia.yaml` | NVIDIA の DRM レンダーノードがあり、`ROBOT_DESKTOP_ENCODER` が `software` でない | KDE の画面配信を NVENC で圧縮 |
| `compose.s1-sim-nvidia.yaml` | `/dev/nvidiactl`、または WSL2 の `/dev/dxg` と `libcuda.so.1` がある | s1-sim コンテナに GPU を渡す |
| `compose.isaac-build.yaml` | Isaac イメージの構築時 | Isaac Lab の上流 Dockerfile からベースを作る |

## 公開ポートと URL

ブラウザ向けの入口は `gateway` だけで、ホストの `127.0.0.1` にだけ公開します。TLS は gateway で終端し、Compose 内部は HTTP と WS です。証明書は開発用のローカル CA が署名します（[18　開発環境の設定](18-workspace-details.md)）。

| URL | ポートの変数（既定） | 転送先 |
|---|---|---|
| `https://127.0.0.1:6443/` | `DESKTOP_TLS_PORT`（6443） | desktop の KDE（Selkies） |
| `https://127.0.0.1:8080/` | `LICHTBLICK_PORT`（8080） | lichtblick。`/live` は foxglove、`/s1-live` は s1-foxglove、`/duck-live` は duck-foxglove の WebSocket |
| `https://127.0.0.1:8081/` | `MCAP_NAVIGATOR_PORT`（8081） | mcap-navigator |
| `wss://127.0.0.1:8765/` | `FOXGLOVE_PORT`（8765） | foxglove の WebSocket |

Zenoh ルーター（7447）は外部に公開していません。接続先は `./dev-env/scripts/run-dev urls` で表示できます。

## コンテナから見えるフォルダ

| コンテナ内のパス | ホストの場所 | 使うサービス |
|---|---|---|
| `/robo-dev-env/dev-env` | `dev-env/` | 開発系の全サービス |
| `/robo-dev-env` | リポジトリ直下 | desktop |
| `/sdk` | `sdk/` | 開発系の全サービス（browser は読み取り専用） |
| `/samples` | `samples/`（読み取り専用） | 開発系の全サービス |
| `/robo-dev-env/workspace` | 作業領域（[20　作業データの置き場所](20-workspace-data.md)） | 開発系の全サービス |
| `/bags/workspace/s1`、`/bags/workspace/microduck`、`/bags/samples` | 作業領域の機種別フォルダと `samples/`（読み取り専用） | mcap-navigator。`settings/` は渡さない |
| `/workspace/isaaclab/logs` | `dev-env/artifacts/isaac/` | isaac |

desktop には、このほかホストのホーム（`~/host_home`）、共有フォルダ（`/host/shared`）、ホストの Docker ソケットをマウントします。設定と注意点は [18](18-workspace-details.md) にあります。

## PC と機体の通信経路

| 機種 | PC から機体へ | 機体内の SDK と純正ソフトウェアの接点 |
|---|---|---|
| [Microduck](../Microduck/01-microduck-architecture.md) | SSH で配布とソケット転送。LWRCL 版は Zenoh でも通信 | 純正 robotd の Unix ソケット（JSON-RPC） |
| [RoboMaster S1](../RoboMaster-S1/01-s1-architecture.md) | 導入と復元は USB。アプリ管理は Wi-Fi の TLS（TCP 38652）、ソフトウェア停止は TCP 38653、観測は Wi-Fi の Zenoh（TCP 17674〜17677 とアプリ別のポート） | 純正 Scratch の起動処理と DUSS の計測配信 |

## ノード間通信の経路

ROS 2 と LWRCL のノードは、どちらも Zenoh のピアとして直接つながります。同じコンテナや同じ機体の中では共有メモリ（SHM）、それ以外は TCP を使い、Zenoh が接続ごとに切り替えます。[Compose のルーター](../../../../dev-env/config/zenoh-router.json5) はピア同士を引き合わせ、外部クライアントを中継するだけで、ピア間のデータは通りません。

| 範囲 | 経路 | 設定 |
|---|---|---|
| S1 実機の機体内 | SHM | [s1_project_device.py](../../../../sdk/tools/s1_project_device.py) |
| Microduck 実機の追加アプリ同士 | SHM。ロックできるメモリが 16 MiB 未満、または `/dev/shm` に書けない場合は TCP | [duck-peer](../../../../sdk/tools/duck-peer) |
| SIM の同じコンテナ内 | SHM | [zenoh-session.json5](../../../../dev-env/config/zenoh-session.json5)、[zenoh.bash](../../../../sdk/robot/s1/ros2/zenoh.bash) |
| 別のコンテナ、Lichtblick への中継、実機と PC の間 | TCP（コンテナごとに `/dev/shm` が分かれるため） | 同じ設定 |
| Microduck の SDK と純正 robotd | Unix ソケット | 純正の仕様 |

### 共有メモリを使うときの制約

次の 2 点は、実際のコンテナで再現した問題への対策です。

- **memlock を無制限にします。** 受信側は送信元ごとのプール（16 MiB）をすべてメモリに固定します。Docker の既定値 64 MiB では、送信元が 4 つ以上になるとメッセージが警告なしに欠落します。Compose の開発系サービスは `memlock: -1` を設定しています。
- **同じ UID で実行します。** root と一般ユーザーを混ぜると、片方だけが共有メモリを開けてデータが壊れます。root の対話シェルは自動で TCP に切り替わりますが、`docker exec -u root` から直接 `ros2` を実行しないでください。

`sdk/tests/zenoh_shm/run.sh` は専用のコンテナで、同じコンテナ内は SHM、別コンテナは TCP になること、欠落と破損がないことを調べます。

### 画像のコピー回数

S1 実機の `camera/image_raw` などのカメラ画像は、ふつうの `sensor_msgs/msg/Image` として rclcpp の `create_publisher` で送ります。同じ機体内の受信者には、LWRCL が Zenoh の共有メモリへ直接シリアライズして渡します。共有メモリを通ったかは、`const rclcpp::MessageInfo &` を受け取るコールバックの `delivery_path` で確認できます。

## 関連資料

- 機種別の構成: [Microduck のシステム構成と通信](../Microduck/01-microduck-architecture.md)、[RoboMaster S1 のシステム構成と通信](../RoboMaster-S1/01-s1-architecture.md)、[Microduck 純正実機の内部構成](../Microduck/02-microduck-internals.md)
- [02　外部プロジェクトと版の管理](02-components.md)
- [05　SIL、デスクトップ、MCAP の構成](05-simulation.md)
