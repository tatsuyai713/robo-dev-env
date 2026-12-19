# 動作環境と版の対応表

この開発環境が前提にしている PC、コンテナ、ライブラリ、機体の版を、リポジトリに書かれていることだけでまとめた表です。「出典」の列のファイルが根拠です。リポジトリに書かれていないものは「リポジトリに記載なし」としています。

## PC（ホスト）

| 項目 | 版・条件 | 出典 |
|---|---|---|
| OS | Ubuntu 24.04 | [README](../../../README.md#セットアップ) |
| Windows | WSL から VS Code で接続する手順あり（Windows の版はリポジトリに記載なし） | [VS Code と WSL の接続](../../../dev-env/VSCode-WSL.md) |
| Git、Docker | Git、Docker Engine、Docker Compose v2（Docker の版の番号はリポジトリに記載なし） | [README](../../../README.md#セットアップ)、[doctor](../../../dev-env/scripts/doctor) |
| GPU | Isaac Sim / Isaac Lab には NVIDIA GPU が必要。Microduck の歩行学習（`duck stock train`）は NVIDIA GPU を予約して使う。MuJoCo の学習は GPU なしでも進められる（S1 のボール追従の MuJoCo は GPU を使わない。Microduck の `duck train` は `--device cpu` を選べる） | [06　強化学習](../Technical/Environment/06-learning.md#isaac-sim-510--isaac-lab-231)、[10　ポリシー開発](../Technical/Microduck/10-microduck.md#ポリシー開発)、[S1 00 の確認に通らないとき](RoboMaster-S1/00-start.md#確認に通らないとき)、[Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| NVIDIA ドライバー | 版の番号はリポジトリに記載なし（「対応するドライバー」とだけあり、Isaac Sim 5.1.0 の要件ページを参照） | [06　強化学習](../Technical/Environment/06-learning.md#isaac-sim-510--isaac-lab-231) |
| NVIDIA Container Toolkit | Isaac を使うときに必要。KDE の画面配信は、これと NVIDIA ドライバーを見つけると NVENC、見つからなければ CPU の x264 を使う | [06　強化学習](../Technical/Environment/06-learning.md#isaac-sim-510--isaac-lab-231)、[KDE の画面配信と NVENC](../Technical/Environment/05-simulation.md#kde-の画面配信と-nvenc) |
| 測定に使った PC | RTX A2000 Laptop GPU（8 GB）、Core i7-14700K。文書の所要時間はこの PC の値で、必要条件ではない | [06　強化学習](../Technical/Environment/06-learning.md#計算に使う装置) |

## コンテナのイメージ

| イメージ | 版・タグ | 出典 |
|---|---|---|
| 開発用（dev、router など） | `robot-dev:jazzy`、`robot-dev-ros:jazzy`。土台は `ros:jazzy-ros-base`（版を固定しない） | [compose.yaml](../../../dev-env/compose.yaml)、[Dockerfile](../../../dev-env/containers/Dockerfile)、[02　版を固定している場所](../Technical/Environment/02-components.md#版を固定している場所) |
| S1 の SIM と学習 | `robot-dev-s1-sim:jazzy` | [compose.yaml](../../../dev-env/compose.yaml)、[S1Simulation.Dockerfile](../../../dev-env/containers/S1Simulation.Dockerfile) |
| KDE デスクトップ | `robot-dev-desktop:kde`。共通層 `ghcr.io/tatsuyai713/robot-kde-base:1.0.2`、その上流 `webtop-kde-base-amd64-u24.04:1.2.0` | [desktop-base.sh](../../../dev-env/scripts/desktop-base.sh)、[build-desktop-base](../../../dev-env/scripts/build-desktop-base)、[02　主な外部コンポーネントと版](../Technical/Environment/02-components.md#主な外部コンポーネントと版) |
| Isaac Sim / Isaac Lab | `robot-dev-isaac:2.3.1`。土台は `nvcr.io/nvidia/isaac-sim` 5.1.0 | [compose.isaac-build.yaml](../../../dev-env/compose.isaac-build.yaml) |
| Microduck の歩行学習 | `robot-dev-microduck:cuda12.9`。土台は `nvidia/cuda:12.9.1-runtime-ubuntu24.04` | [MicroduckTraining.Dockerfile](../../../dev-env/containers/MicroduckTraining.Dockerfile) |
| Microduck の疑似機体 | `robot-dev-duck-fake-robot:trixie`（Debian 13） | [10　Microduck の SIL](../Technical/Microduck/10-microduck.md) |
| Lichtblick | `robot-dev-lichtblick:local`。土台は `node:24-bookworm` | [compose.yaml](../../../dev-env/compose.yaml)、[Lichtblick.Dockerfile](../../../dev-env/containers/Lichtblick.Dockerfile) |
| S1 の機体用ビルド（Android） | `robot-dev-s1:ndk-r23c`（ARMv7、API 19）、`robot-dev-android:ndk-r28c`（ARM64、API 31） | [16　ビルドが LWRCL を取る場所](../Technical/Environment/16-lwrcl-images.md#ビルドが-lwrcl-を取る場所)、[11　Android ARMv7 は API 19、ARM64 は API 31](../Technical/Microduck/11-lwrcl-yocto.md#android-armv7-は-api-19arm64-は-api-31) |
| LWRCL の Android イメージ | `lwrcl-android-sdk`、`lwrcl-android` の `armv7-api19-r23c-arm64-api31-r28c-642286e-shm1` | [02　主な外部コンポーネントと版](../Technical/Environment/02-components.md#主な外部コンポーネントと版)、[04　使うイメージ](../Technical/Environment/04-cross.md#使うイメージ) |
| LWRCL の Yocto イメージ | `lwrcl-yocto-sdk`、`lwrcl-yocto` の `wrynose-642286e` | [setup-lwrcl-yocto](../../../dev-env/scripts/setup-lwrcl-yocto)、[LwrclYocto.Dockerfile](../../../dev-env/containers/LwrclYocto.Dockerfile)、[ci/native.sh](../../../ci/native.sh) |

## LWRCL の版

| 何が指す LWRCL | コミット | 出典 |
|---|---|---|
| サブモジュール `dev-env/vendor/lwrcl` | `c6e3a5c`（`v0.5.0-24-gc6e3a5c`） | [16　今の状態](../Technical/Environment/16-lwrcl-images.md#今の状態2026-年-12-月-20-日に確認) |
| Android の 2 つのイメージ | `642286e` | [lwrcl-android.rev](../../../dev-env/config/lwrcl-android.rev) |
| Yocto の 2 つのイメージ | `642286e`（タグ `wrynose-642286e`） | [setup-lwrcl-yocto](../../../dev-env/scripts/setup-lwrcl-yocto) |
| `robot-kde-base:1.0.2` | `642286e` | [16　今の状態](../Technical/Environment/16-lwrcl-images.md#今の状態2026-年-12-月-20-日に確認) |

S1 の機体用のビルドはビルド済みの Android の LWRCL を、Microduck の `--backend native` はビルド済みの Yocto の LWRCL を、PC の SIM と Microduck の既定の機体用ビルドはサブモジュールの LWRCL を使います。サブモジュールは `c6e3a5c`、ビルド済みのイメージ（Android、Yocto、デスクトップと CI の土台 `robot-kde-base:1.0.2`）は作り直すまで `642286e` です。2 つの違いは LWRCL の中の作りの整理と Native のグラフの発見の追加で、API とデータ型は同じです。ビルドごとの違いは [どのビルドがどの LWRCL を使うか](../Technical/Environment/16-lwrcl-images.md#どのビルドがどの-lwrcl-を使うか) にあります。

## ROS 2、シミュレーター、学習ライブラリ

| 項目 | 版 | 出典 |
|---|---|---|
| ROS 2 | Jazzy（apt の版。番号は固定しない） | [02　主な外部コンポーネントと版](../Technical/Environment/02-components.md#主な外部コンポーネントと版) |
| MuJoCo（dev、desktop） | mujoco 3.10.0、gymnasium 1.2.3 | [simulation.requirements.txt](../../../dev-env/config/simulation.requirements.txt) |
| MuJoCo（S1 の SIM コンテナの `/opt/sim`） | mujoco 3.3.7 | [S1Simulation.Dockerfile](../../../dev-env/containers/S1Simulation.Dockerfile) |
| PyTorch（`s1 train`） | torch 2.9.1（既定は CPU 版） | [S1Simulation.Dockerfile](../../../dev-env/containers/S1Simulation.Dockerfile) |
| RSL-RL、TensorDict（`s1 train`） | rsl-rl-lib 3.0.1、tensordict 0.10.0 | [S1Simulation.Dockerfile](../../../dev-env/containers/S1Simulation.Dockerfile) |
| Isaac Sim、Isaac Lab | Isaac Sim 5.1.0、Isaac Lab 2.3.1（ソースは IsaacLab の `5c2ec81`） | [compose.isaac-build.yaml](../../../dev-env/compose.isaac-build.yaml)、[sources.lock](../../../dev-env/config/sources.lock) |
| PyTorch、RSL-RL、TensorDict（Isaac） | torch は Isaac Sim 5.1 に入っている 2.7、rsl-rl-lib 3.0.1、tensordict 0.8.3 | [Isaac.Dockerfile](../../../dev-env/containers/Isaac.Dockerfile) |
| Microduck の歩行学習（`duck stock train`） | mjlab 1.3.0、mujoco-warp 3.8.1、warp-lang 1.12.0、torch 2.9.1（CUDA 12）、rsl-rl-lib 5.0.1 | [10　ポリシー開発](../Technical/Microduck/10-microduck.md#ポリシー開発) |
| ONNX、ONNX Runtime | onnx 1.19.1、onnxruntime 1.24.4（Microduck） | [simulation.requirements.txt](../../../dev-env/config/simulation.requirements.txt)、[microduck.requirements.txt](../../../dev-env/config/microduck.requirements.txt) |
| NumPy | numpy 1.26.4 | [simulation.requirements.txt](../../../dev-env/config/simulation.requirements.txt) |
| Python | 3.12（S1 の SIM の `/opt/sim`、Microduck の歩行学習）。dev コンテナと Isaac の Python の版はリポジトリに記載なし | [s1-sim-runtime](../../../dev-env/scripts/s1-sim-runtime)、[MicroduckTraining.Dockerfile](../../../dev-env/containers/MicroduckTraining.Dockerfile) |

## 機体

| 項目 | 版・条件 | 出典 |
|---|---|---|
| S1 の機体（L1860） | Android 4.4.4、API 19、armeabi-v7a | [S1 純正プロセスの解析: 対象機と基準バイナリ](../Research/RoboMaster-S1/stock-analysis.md#対象機と基準バイナリ) |
| S1 の照合基準 | 2026-12-14 に実機から取得した `dji_hdvt_uav`（SHA-256 `19d957e9…`） | [S1 純正プロセスの解析: 対象機と基準バイナリ](../Research/RoboMaster-S1/stock-analysis.md#対象機と基準バイナリ) |
| S1 のファームウェアのリリース番号 | リポジトリに記載なし（ハッシュからは分からない。DJI の 2020-09-16 のリリースノートにある v00.06.0500 が最新かどうかも確かめていない） | [ファームウェア配布状況と個体差の確認](../Research/RoboMaster-S1/stock-analysis.md#ファームウェア配布状況と個体差の確認) |
| Microduck のソース（robotd など） | pollen-robotics/microduck の `7ebe9ae2`（通信 API の版 78）、microduck_rl の `5cb94ac` | [sources.lock](../../../dev-env/config/sources.lock)、[03　robotd の通信と機体 I/O](../Technical/Microduck/03-robotd-internals.md) |
| Microduck の純正 OS | 調査で参照したのは OS の構成 `fca0be14a95c`、アプリケーション `0a42f5e62858`。出荷機に入っている版は未確認 | [Microduck 純正 OS と robotd の調査範囲](../Research/Microduck/source-audit.md) |
| Microduck の機体用ビルド | Yocto（`--target yocto`、aarch64） | [16　ビルドが LWRCL を取る場所](../Technical/Environment/16-lwrcl-images.md#ビルドが-lwrcl-を取る場所) |
