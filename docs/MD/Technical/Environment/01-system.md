# 01　開発環境のシステム構成

この章では、PC 上の開発環境を構成するコンテナ、ブラウザから使う公開ポート、コンテナ間と機体との通信経路を説明します。対象は、開発環境の動きを理解したい開発者と保守担当者です。セットアップの手順は [リポジトリ直下の README](../../../../README.md)、`run-dev` のコマンド一覧は [開発環境のコンテナ構成と run-dev](../../../../dev-env/README.md) にあります。

## 概要

ビルド、シミュレーション（SIM）、学習、可視化、記録は PC の Docker コンテナで行い、実機には対象 CPU 用にビルドしたアプリだけを配ります。ホストに必要なのは Docker Engine、Docker Compose v2、操作用のシェルとブラウザです。ROS 2 Jazzy、Python、クロスコンパイラは各コンテナに入っています。GPU を使う処理（Isaac Lab、Microduck の mjlab 学習、NVENC）には、ホストの NVIDIA ドライバーと NVIDIA Container Toolkit が必要です。

GPU は、ほかに次の場所でも使います。どれも GPU がなければ CPU やソフトウェア処理で動きます。

- **s1-sim コンテナ。** `./dev-env/scripts/workspace` は、ホストに `/dev/nvidiactl`（Linux）か、`/dev/dxg` と `libcuda.so.1`（WSL 2）があると [compose.s1-sim-nvidia.yaml](../../../../dev-env/compose.s1-sim-nvidia.yaml) を重ね、GPU を 1 台渡します（`NVIDIA_DRIVER_CAPABILITIES: graphics,utility,compute`）。イメージには `MUJOCO_GL=egl` が設定されているので（[S1Simulation.Dockerfile](../../../../dev-env/containers/S1Simulation.Dockerfile)）、MuJoCo のカメラ画像は画面なしの EGL で描画され、GPU を渡したときは GPU で描画されます。
- **s1 train の PyTorch。** s1-sim のイメージに入る PyTorch は、既定では CPU 版です。CUDA 版にするには、イメージを作る前に `S1_SIM_TORCH=cu128` を設定します。CUDA 版はイメージが約 10 GB 大きくなり、この SDK の例では CPU より速くならなかったため、既定にしていません（[workspace](../../../../dev-env/scripts/workspace) のコメント）。CUDA 版でも、GPU のない PC では CPU で計算します。
- **ブラウザとデスクトップの画面配信。** 下の「追加設定」の表のとおりです。

用語: ROS 2 の通信には Zenoh（`rmw_zenoh_cpp`）を使います。LWRCL は ROS 2 互換の軽量 C++ ライブラリで、SDK のアプリが使います。LWRCL には通信方式（バックエンド）が複数あり、この開発環境では Zenoh と Native を使います。Native は、同じ機体（同じホスト）の中のプロセスだけを共有メモリでつなぐ方式で、Zenoh ルーターもネットワークも使いません。Native のアプリを PC や別の機体から見るときは、機体の上の中継（relay）が Zenoh へ渡します。MCAP は時刻付きの記録ファイル、Lichtblick は記録とライブデータの表示アプリ、MCAP Navigator は記録ファイルを選んで Lichtblick で開く Web アプリです。

次の 2 つの図は、ブラウザからの入口（gateway の転送先）と、Compose 内の通信、アプリをビルドする使い捨てのコンテナ、PC と機体の間の経路をまとめたものです。点線は、必要なときだけ `docker run` で起動して終わると消えるコンテナです。

ブラウザからの経路は次のとおりです。

```mermaid
flowchart LR
  Browser["ホストのブラウザ"]
  Gateway["gateway（nginx、TLS 終端）"]
  Desktop["desktop（KDE と Selkies）"]
  Lichtblick["lichtblick"]
  Foxglove["foxglove"]
  S1Fox["s1-foxglove"]
  DuckFox["duck-foxglove"]
  Navigator["mcap-navigator"]
  Chrome["browser（Chrome）"]
  Browser -->|"https :6443"| Gateway
  Browser -->|"https :8080、:8081、wss :8765"| Gateway
  Gateway -->|":6443"| Desktop
  Gateway -->|":8080 /"| Lichtblick
  Gateway -->|":8080 /live と :8765"| Foxglove
  Gateway -->|":8080 /s1-live"| S1Fox
  Gateway -->|":8080 /duck-live"| DuckFox
  Gateway -->|":8081"| Navigator
  Chrome -->|"X11"| Desktop
```

ROS 2 の通信、ビルド、保存先、機体との経路は次のとおりです。

```mermaid
flowchart LR
  subgraph Compose["Compose プロジェクト robot-dev-env"]
    Router["router（Zenoh、TCP 7447）"]
    Dev["dev（ROS 2、SIL、CLI）"]
    S1Sim["s1-sim（S1 の SIM と学習）"]
    Robotd["robotd（Microduck の SIM）"]
    Viewers["foxglove、s1-foxglove、duck-foxglove"]
    Train["isaac、microduck-train"]
    Adb["s1-adb（ADB）"]
    Navigator["mcap-navigator"]
  end
  Build["ビルド用コンテナ（build-project が起動）"]
  Files[("workspace と dev-env/artifacts")]
  S1["RoboMaster S1"]
  Duck["Microduck"]
  Viewers --- Router
  Dev --- Router
  S1Sim --- Router
  Robotd --- Router
  Dev -.->|"docker run"| Build
  Build -->|"artifacts/bin"| Files
  Navigator -->|"読み取り専用"| Files
  Dev --> Files
  S1Sim --> Files
  Train --> Files
  Adb -->|"USB（導入と復元）"| S1
  Dev -->|"TLS 38652（管理）、38653（停止）"| S1
  S1 -->|"Zenoh TCP 17674〜17677 ほか"| Dev
  Dev -->|"SSH（配布とソケット転送）"| Duck
  Duck -->|"Zenoh（duck_bridge）"| Dev
```

ビルド用コンテナは、`robot-dev-s1:ndk-r23c`（S1、ARMv7 API 19）、`robot-dev-android:ndk-r28c`（Android ARM64）、`robot-dev-lwrcl-native:local`（PC の SIL）、`robot-dev-lwrcl-cross:local`（Yocto aarch64）、`robot-dev-microduck-app:local`（Microduck 純正機）です（[16 の「ビルドが LWRCL を取る場所」](16-lwrcl-images.md#ビルドが-lwrcl-を取る場所)）。

図の S1 と Microduck の経路の詳細は、下の「PC と機体の通信経路」と、各機種のシステム構成の章にあります。`desktop` のターミナルからも `s1` と `duck` のコマンドを使えるので、機体への矢印は `desktop` から出ることもあります。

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

このほか、Isaac のイメージを作るとき（`./dev-env/scripts/isaac build`）だけ、[isaac](../../../../dev-env/scripts/isaac) が `compose.isaac-build.yaml` を重ね、Isaac Lab の上流 Dockerfile からベースを作ります。`workspace` はこの設定を重ねません。

## 公開ポートと URL

ブラウザ向けの入口は `gateway` だけで、ホストの `127.0.0.1` にだけ公開します。TLS は gateway で終端し、Compose 内部は HTTP と WS です。証明書は開発用のローカル CA が署名します（[18　ワークスペースの設定と操作](18-workspace-details.md)）。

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
| `/samples` | `samples/` | Compose の共通設定 `x-workspace` を使う開発系のサービス（dev、robotd、s1-sim など）は書き込みもできる。desktop、browser、lwrcl-sdk は読み取り専用（desktop は `/robo-dev-env/samples` も読み取り専用） |
| `/robo-dev-env/workspace` | 作業領域（[20　作業データの置き場所](20-workspace-data.md)） | 開発系の全サービス |
| `/bags/workspace/s1`、`/bags/workspace/microduck`、`/bags/samples` | 作業領域の機種別フォルダと `samples/`（読み取り専用） | mcap-navigator。`settings/` は渡さない |
| `/workspace/isaaclab/logs` | `dev-env/artifacts/isaac/` | isaac |
| `/robot-learning`、`/microduck-isaac`、`/robot-microduck` | `sdk/sim/learning/`、`sdk/sim/microduck/isaac/`、`dev-env/vendor/microduck_rl/`（どれも読み取り専用） | isaac |

desktop には、このほかホストのホーム（`~/host_home`）、共有フォルダ（`/host/shared`）、ホストの Docker ソケットをマウントします。設定と注意点は [18](18-workspace-details.md) にあります。

## PC と機体の通信経路

| 機種 | PC から機体へ | 機体内の SDK と純正ソフトウェアの接点 |
|---|---|---|
| [Microduck](../Microduck/01-microduck-architecture.md) | SSH で配布とソケット転送。LWRCL 版は Zenoh でも通信 | 純正 robotd の Unix ソケット（JSON-RPC） |
| [RoboMaster S1](../RoboMaster-S1/01-s1-architecture.md) | 導入と復元は USB。アプリ管理は Wi-Fi の TLS（TCP 38652）、ソフトウェア停止は TCP 38653、観測は Wi-Fi の Zenoh（TCP 17674〜17677 とアプリ別のポート） | 純正 Scratch の起動処理と DUSS の計測配信 |

## ノード間通信の経路

ROS 2 のノードと、Zenoh バックエンドの LWRCL のノードは、どちらも Zenoh のピアとして直接つながります（Native バックエンドの LWRCL のノードは Zenoh のピアではありません。表の最後の行を見てください）。同じコンテナや同じ機体の中では共有メモリ（SHM）、それ以外は TCP を使い、Zenoh が接続ごとに切り替えます。[Compose のルーター](../../../../dev-env/config/zenoh-router.json5) はピア同士を引き合わせ、外部クライアントを中継するだけで、ピア間のデータは通りません。

| 範囲 | 経路 | 設定 |
|---|---|---|
| S1 実機の機体内 | SHM | [s1_project_device.py](../../../../sdk/tools/s1_project_device.py) |
| Microduck 実機の追加アプリ同士 | SHM。ロックできるメモリが 16 MiB 未満、または `/dev/shm` に書けない場合は TCP | [duck-peer](../../../../sdk/tools/duck-peer) |
| SIM の同じコンテナ内 | SHM | [zenoh-session.json5](../../../../dev-env/config/zenoh-session.json5)、[zenoh.bash](../../../../sdk/robot/s1/ros2/zenoh.bash) |
| 別のコンテナ、Lichtblick への中継、実機と PC の間 | TCP（コンテナごとに `/dev/shm` が分かれるため） | 同じ設定 |
| Microduck の SDK と純正 robotd | Unix ソケット | 純正の仕様 |
| LWRCL Native のアプリ同士（S1 実機、Microduck の Yocto、PC の SIL） | Zenoh を通らない共有メモリ。同じ IPC ディレクトリ（`LWRCL_IPC_DIR`）を開いたプロセスだけがつながる。外とは機体の上の relay が Zenoh で中継 | S1 は [S1 のシステム構成](../RoboMaster-S1/01-s1-architecture.md)、Microduck は [LWRCL を使った機体制御](../Microduck/09-microduck-lwrcl-workflow.md) |

S1 と Microduck の SIM は、同じ Zenoh ルーターにつながり、どちらも名前空間 `/sim` を使います（`/sim/clock` などを両方が配信します）。2 つの機種の SIM を同時に動かさないでください。詳細は [05 の「2 つの機種の SIM は /sim を共有する」](05-simulation.md#2-つの機種の-sim-は-sim-を共有する) にあります。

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
