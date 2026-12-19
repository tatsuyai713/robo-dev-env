# 02　外部プロジェクトと版の管理

この章では、開発環境が使う外部プロジェクトと、その版をどこで固定しているかを説明します。対象は、依存を更新する開発者と保守担当者です。利用者がふだんの更新で実行するコマンドは [リポジトリ直下の README](../../../../README.md) の「既存の環境を更新する」にあります。

## 版を固定している場所

| 対象 | 固定している場所 | 取得するコマンド |
|---|---|---|
| LWRCL、Lichtblick、MCAP Navigator | 親リポジトリの Git サブモジュール（[.gitmodules](../../../../.gitmodules) とコミット ID） | `dev-env/scripts/fetch-sources submodules`（setup が自動で実行） |
| Microduck、Isaac Lab、onnx2c、任意の参考ソース | [config/sources.lock](../../../../dev-env/config/sources.lock) のコミット ID | `dev-env/scripts/fetch-sources GROUP` または `prepare-assets GROUP` |
| Python パッケージ | [simulation.requirements.txt](../../../../dev-env/config/simulation.requirements.txt)、[microduck.requirements.txt](../../../../dev-env/config/microduck.requirements.txt)、各 Dockerfile の `pip install` | イメージの構築時 |
| ビルド済みイメージ（KDE 共通層、LWRCL の Android・Yocto） | 各スクリプトのタグ | setup が GHCR から取得 |
| Ubuntu と ROS の apt パッケージ、Docker の基底タグ（`ros:jazzy-ros-base`、`ubuntu:24.04` など） | 固定しない | イメージの構築時に最新を取り込む |

## Git サブモジュール

| 配置先 | リポジトリ | 担当する機能 |
|---|---|---|
| `dev-env/vendor/lwrcl` | [tatsuyai713/lwrcl](https://github.com/tatsuyai713/lwrcl) | ROS 2 互換の通信ライブラリ。Linux と Android の Zenoh バックエンド、Native IPC、標準 ROS 型。Zenoh C/C++ のコミットは LWRCL のインストーラーが固定 |
| `dev-env/vendor/lichtblick` | [tatsuyai713/lichtblick-mcap-navigator](https://github.com/tatsuyai713/lichtblick-mcap-navigator) | Lichtblick。テーマ追従、S1 の LED 描画 |
| `dev-env/vendor/mcap-navigator` | [tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) | MCAP の選択とファイル配信 |

ビルドは各ディレクトリのソースを直接使うため、サブモジュール内の未コミットの編集も再ビルドに反映されます。MCAP Navigator が内部で参照する別の Lichtblick は、この環境のビルドでは使いません。`fetch-sources` は、未初期化のサブモジュールと、LWRCL の入れ子のサブモジュール（型定義、yaml-cpp）を浅いクローンで取得します。

### サブモジュールで開発して参照先を更新する

初期化直後のサブモジュールは、ブランチから離れた状態（detached HEAD）です。編集する前に、サブモジュールの中で作業ブランチを作ります。次は LWRCL の例で、リポジトリ直下で実行します。

```bash
git -C dev-env/vendor/lwrcl switch -c feature/my-change
git -C dev-env/vendor/lwrcl status
```

変更をビルドして確認し、サブモジュール側でコミットと push を済ませてから、親リポジトリで参照先を更新します。親で add するのはサブモジュールのディレクトリです。サブモジュール内の未コミットの編集は親には保存されません。

```bash
git add dev-env/vendor/lwrcl
git diff --cached --submodule=log
```

親リポジトリの変更を共有する前に、他の開発者が対象コミットを GitHub から取得できることを確かめます。変更したコンポーネントに応じて、次のどちらかでイメージを作り直します。LWRCL を変えた場合、Android と Yocto のビルド済みイメージの作り直しと公開は [16　LWRCL のイメージを作って公開する](16-lwrcl-images.md) の作業です。

```bash
# Android 向け LWRCL と S1 の開発環境
dev-env/scripts/setup-android
# Lichtblick と MCAP Navigator が共有するイメージ
dev-env/scripts/workspace build lichtblick
```

## sources.lock の取得グループ

`fetch-sources GROUP` はグループ単位で `dev-env/vendor/` に浅いクローンを作ります。`prepare-assets GROUP` は、`core` と `mcap` 以外のグループを `setup-tools` コンテナの中で取得し、モデルなどの準備も行います。

| グループ | 内容 | 使う場面 |
|---|---|---|
| `core` | LWRCL のサブモジュール | 常に（setup） |
| `submodules`、`lichtblick`、`mcap` | 3 つのサブモジュール、またはその一部 | setup、Lichtblick イメージの構築 |
| `microduck` | [microduck_rl](https://github.com/pollen-robotics/microduck_rl)、[microduck](https://github.com/pollen-robotics/microduck)（公式モデル、純正 robotd、歩行ポリシー） | setup |
| `isaac` | [Isaac Lab](https://github.com/isaac-sim/IsaacLab) | setup（`--without-isaac` を除く） |
| `onnx2c` | [onnx2c](https://github.com/kraiskil/onnx2c) と protobuf v21.12 | 学習結果を C に変換する `build-onnx2c` |
| `tools` | 下の任意取得の参考ソース | 任意 |
| `imitation` | [LeRobot](https://github.com/huggingface/lerobot/tree/0b067df57d21d3a02d6c511f1609172fa39ac29b) | 任意 |

### 任意取得の参考ソース

次のソースは SDK の標準のビルド・学習・配布では使いません（Python ノードは ROS 2 Jazzy の rclpy、C++ アプリは LWRCL を使います）。必要なときだけ、`./dev-env/scripts/prepare-assets tools` または `./dev-env/scripts/prepare-assets imitation` で取得します。

| グループ | 固定版 | ライセンスの記載 |
|---|---|---|
| tools | [lwrclpy](https://github.com/tatsuyai713/lwrclpy/tree/b0325179711c36e118b1fcab3832d1e422f3bd6d) | 本体と rclpy 互換層は Apache-2.0。tf2_py と tf2_ros は BSD-3-Clause |
| tools | [mcap_builder](https://github.com/tatsuyai713/mcap_builder/tree/d6f3662b7204341797eaeca5ff97b8f659d02bda) | MIT |
| tools | [lwrclpy-web-node-editor](https://github.com/tatsuyai713/lwrclpy-web-node-editor/tree/5850eb8645c7d740a04570c6bcf6541cc596df2e) | リポジトリ全体の許諾は明示なし |
| tools | [ros2-bag-record-play-webapp](https://github.com/tatsuyai713/ros2-bag-record-play-webapp/tree/0c2c39d0a77b28cdafc267b92e76d27f63ed3204) | リポジトリ全体の許諾は明示なし |
| imitation | LeRobot | Apache-2.0 |

## 主な外部コンポーネントと版

| コンポーネント | 版 | 使う場所 |
|---|---|---|
| ROS 2 Jazzy、[rmw_zenoh](https://github.com/ros2/rmw_zenoh)、[rosbag2 MCAP](https://github.com/ros2/rosbag2/tree/jazzy/rosbag2_storage_mcap)、[Foxglove Bridge](https://github.com/foxglove/foxglove-sdk/tree/main/ros) | apt の Jazzy 版 | router、dev、foxglove、desktop |
| [MuJoCo](https://mujoco.readthedocs.io/)、[Gymnasium](https://gymnasium.farama.org/) | mujoco 3.10.0、gymnasium 1.2.3（s1-sim コンテナの `/opt/sim` は mujoco 3.3.7） | dev、desktop、s1-sim |
| PyTorch、RSL-RL、TensorDict（s1-sim） | torch 2.9.1（既定は CPU 版）、rsl-rl-lib 3.0.1、tensordict 0.10.0 | `s1 train` |
| Isaac Sim、[Isaac Lab](https://github.com/isaac-sim/IsaacLab)、RSL-RL、TensorDict（isaac） | Isaac Sim 5.1.0、Isaac Lab 2.3.1、rsl-rl-lib 3.0.1、tensordict 0.8.3 | isaac |
| CUDA（microduck-train） | `nvidia/cuda:12.9.1-runtime-ubuntu24.04` | microduck-train |
| [KDE Selkies Webtop](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) | 上流 `webtop-kde-base-amd64-u24.04:1.2.0`、共通層 `robot-kde-base:1.0.2` | desktop、browser。[Webtop の構成](../../../../dev-env/containers/webtop/README.md) |
| LWRCL の Android イメージ | `armv7-api19-r23c-arm64-api31-r28c-c6e3a5c-shm1`（[lwrcl-android.rev](../../../../dev-env/config/lwrcl-android.rev) から生成） | [04　クロスコンパイル](04-cross.md) |
| LWRCL の Yocto イメージ | `wrynose-c6e3a5c` | [lwrcl の Yocto SDK と実行環境](../Microduck/11-lwrcl-yocto.md) |

第三者のソフトウェアと資産のライセンスは [ライセンス一覧](../../LICENSES.md) にまとめています。
