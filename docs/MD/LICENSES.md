# OSS・第三者提供物のライセンス一覧

S1・Microduck の SDK、配布物、開発コンテナ、学習・評価、資料生成で使用する主要な依存を機能別に示します。利用する機能に応じて必要な行を参照してください。取得だけが可能な参考プロジェクトは [外部プロジェクトと依存関係](Technical/Environment/02-components.md) に記載しています。OS 全体や推移的依存は各配布物の LICENSE、NOTICE、パッケージ情報を参照してください。

## LWRCL と機体内通信

**LWRCL** は S1 と Microduck の C++ アプリ、SIL、機体内中継で使用します。[Git サブモジュール](../../.gitmodules) と [Android SDK の固定版](../../dev-env/config/lwrcl-android.rev) は同じコミットです。Yocto SDK の既定タグは [wrynose-50be258](../../dev-env/scripts/setup-lwrcl-yocto) です。

| 対象 | 版・コミット | ライセンスと適用範囲 |
|---|---|---|
| [LWRCL](https://github.com/tatsuyai713/lwrcl/blob/50be258e2758e055a288bf9a91d364da24153610/LICENSE) | `50be258e` | Apache-2.0。Native のプロセス間通信と Zenoh バックエンド |
| [yaml-cpp](https://github.com/jbeder/yaml-cpp/blob/80ea0028c7ba35e6a267e1778eab78a3ee82e8b9/LICENSE) | `80ea0028` | MIT。LWRCL の設定読み込み |
| [ros-data-types-cyclonedds](https://github.com/tatsuyai713/ros-data-types-cyclonedds/blob/cb650180afb5f60fa3c9eccb75ec392f3e906eb3/LICENSE) | `cb650180` | Apache-2.0。ROS メッセージの型定義 |
| [Cyclone DDS](https://github.com/eclipse-cyclonedds/cyclonedds/blob/11.1.0/LICENSE)・[Cyclone DDS C++](https://github.com/eclipse-cyclonedds/cyclonedds-cxx/blob/11.1.0/LICENSE) | 11.1.0 | EPL-2.0 または EDL-1.0。IDL 生成・CDR 処理 |
| [Zenoh C](https://github.com/eclipse-zenoh/zenoh-c/blob/b8df2bb0bca17c14cf2a7b4813199af9f92f101a/LICENSE) | `b8df2bb0` | Apache-2.0 または EPL-2.0 |
| [Zenoh C++](https://github.com/eclipse-zenoh/zenoh-cpp/blob/1e343e61b92a73af3bc247c178214bcc1042c34c/LICENSE) | `1e343e61` | Apache-2.0 または EPL-2.0 |
| [eclipse-zenoh](https://pypi.org/project/eclipse-zenoh/1.10.2/) | 1.10.2 | Apache-2.0 または EPL-2.0。S1 の Python 通信ツール |

Zenoh と Cyclone DDS は LWRCL の [Linux 用スクリプト](https://github.com/tatsuyai713/lwrcl/blob/50be258e2758e055a288bf9a91d364da24153610/scripts/install_zenoh.sh) と [Android 用スクリプト](https://github.com/tatsuyai713/lwrcl/blob/50be258e2758e055a288bf9a91d364da24153610/scripts/install_zenoh_android.sh) の既定値です。ビルド済みイメージの収録物はイメージの版に依存します。

## ROS 2 と S1 の通信・映像

[ROS 2 コンテナ](../../dev-env/containers/Dockerfile) の Jazzy パッケージは apt で取得します。下記の ROS 2 の版は robot-dev:jazzy 内の package.xml で確認した値です。

| 対象 | 版・コミット | ライセンスと適用範囲 |
|---|---|---|
| rclpy | 7.1.13 | Apache-2.0。ROS 2 の Python ノードと MCAP の読み出し |
| launch、launch_ros、ament_index_python、rosidl_runtime_py、rosbag2_py | Jazzy | Apache-2.0。起動、パッケージ検索、型情報、記録 |
| builtin_interfaces、geometry_msgs、sensor_msgs、nav_msgs、std_msgs、diagnostic_msgs、rosgraph_msgs、visualization_msgs、ffmpeg_image_transport_msgs | Jazzy | Apache-2.0。ROS 2 メッセージ |
| tf2_msgs | Jazzy | BSD。座標変換メッセージ |
| rmw_zenoh_cpp | 0.2.13 | Apache-2.0。simplified_xxhash3 は BSD |
| rosbag2_storage_mcap | 0.26.11 | Apache-2.0。MCAP 記録・再生 |
| foxglove_bridge | 3.6.3 | MIT。可視化用通信 |
| ffmpeg_image_transport | 3.0.5 | Apache-2.0。FFmpeg 本体の条件は別途適用 |
| [xacro](https://github.com/ros/xacro/blob/2.1.1/package.xml) | 2.1.1 | BSD。S1 の機体記述の展開 |
| [Mbed TLS](https://github.com/Mbed-TLS/mbedtls/blob/82e69999f91126589a28b70dd75b69fbcabe2711/LICENSE) | 3.6.8 | Apache-2.0 または GPL-2.0-or-later。Launcher、停止経路、センサー認証 |
| python-mbedtls | 2.10.1 | MIT。PC 側の TLS 接続 |
| OpenCV（cv2） | Ubuntu 24.04 の 4.6.0 | Apache-2.0、BSD-3-Clause など。S1 のカメラ校正・レンズ処理 |
| [OpenH264](https://github.com/cisco/openh264/blob/v2.5.0/LICENSE) | 2.5.0 | BSD-2-Clause。ソースコードの条件。映像特許の許諾範囲は別に扱います |
| PyAV（av） | 19.1.0 | BSD-3-Clause。[FFmpeg](https://ffmpeg.org/legal.html) はビルド構成に依存。配布バイナリの適用条件は不明 |

## 同梱するソースと設定

| 対象 | ライセンス・出典 |
|---|---|
| RoboMaster の機体記述 | MIT、Jérôme Guzzi。[変更点と出典](../../sdk/robot/s1/ros2/robomaster_description/NOTICE.md) |
| RoboMaster の ROS 2 メッセージ | MIT、Jérôme Guzzi。[変更点と出典](../../sdk/robot/s1/ros2/robomaster_msgs/NOTICE.md) |
| Webtop コンテナ | [GNU GPL v3](../../dev-env/containers/webtop/LICENSE)。ベースイメージの構成と各ライブラリの出典は [Webtop リポジトリ](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) を参照 |
| Chrome の seccomp 設定 | [Apache-2.0](../../dev-env/config/chrome-seccomp.LICENSE) |
| KDE のアイコンと壁紙 | [同梱画像の一覧](#同梱画像の一覧) |
| PDF 用の Mermaid | [Mermaid 本体](https://github.com/mermaid-js/mermaid) は MIT。バンドル内の依存は各提供元の条件を参照 |

## 同梱画像の一覧

各画像の著作権はそれぞれの著作権者に帰属します。

- [docker.png](../../dev-env/containers/webtop/files/robot-icons/docker.png)
- [isaac.png](../../dev-env/containers/webtop/files/robot-icons/isaac.png)
- [lichtblick.png](../../dev-env/containers/webtop/files/robot-icons/lichtblick.png)
- [mujoco.png](../../dev-env/containers/webtop/files/robot-icons/mujoco.png)
- [microduck-eclipse.png](../../dev-env/config/desktop/microduck-eclipse.png)
- [microduck-s1-eclipse.png](../../dev-env/config/desktop/microduck-s1-eclipse.png)

## 可視化・機体モデル・推論コード生成

[固定リビジョン](../../dev-env/config/sources.lock) と [Lichtblick コンテナ](../../dev-env/containers/Lichtblick.Dockerfile) に基づきます。個別の許諾表示がないファイルには他のファイルのライセンスを推定で適用していません。

| 対象 | 版・コミット | ライセンスと適用範囲 |
|---|---|---|
| PyQt5 | Ubuntu 24.04 の 5.15.10 | 収録パッケージの主要コードは GPL-3.0。KDE の操作画面 |
| Pillow | 環境依存 | MIT-CMU。S1 の写真取得と PDF の画像検査 |
| [lichtblick](https://github.com/tatsuyai713/lichtblick-mcap-navigator/tree/de538ca68decd2dea6c408a046d3cbb9883aa9f3) | `de538ca6` | MPL-2.0（BMW AG、Foxglove） |
| [mcap-navigator](https://github.com/tatsuyai713/mcap-navigator/tree/1dc6ce2631fc4256b93c4f0d8eea6354def3b716) | `1dc6ce26` | 全体は明示なし。[mcap-portal](https://github.com/tatsuyai713/mcap-navigator/blob/1dc6ce2631fc4256b93c4f0d8eea6354def3b716/packages/mcap-portal/package.json) は MPL-2.0。mcap-file-server の [server.ts](https://github.com/tatsuyai713/mcap-navigator/blob/1dc6ce2631fc4256b93c4f0d8eea6354def3b716/packages/mcap-file-server/src/server.ts)、[cloud.ts](https://github.com/tatsuyai713/mcap-navigator/blob/1dc6ce2631fc4256b93c4f0d8eea6354def3b716/packages/mcap-file-server/src/cloud.ts)、[server.test.ts](https://github.com/tatsuyai713/mcap-navigator/blob/1dc6ce2631fc4256b93c4f0d8eea6354def3b716/packages/mcap-file-server/test/server.test.ts) は SPDX で MPL-2.0。[index.ts](https://github.com/tatsuyai713/mcap-navigator/blob/1dc6ce2631fc4256b93c4f0d8eea6354def3b716/packages/mcap-file-server/src/index.ts) と package.json は個別表記なし |
| [Microduck（robotd、robotctl）](https://github.com/pollen-robotics/microduck/tree/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4) | `7ebe9ae2` | Apache-2.0 |
| [microduck_rl（機体モデル・純正学習）](https://github.com/pollen-robotics/microduck_rl/tree/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf) | `5cb94acc` | Apache-2.0（下の行の 3D モデルを除く） |
| [microduck_rl の 3D モデル](https://github.com/pollen-robotics/microduck_rl/blob/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf/LICENSE-MODELS.md)（`robot/microduck/assets/*.stl`、`robot/xl330_test_bench/assets/*.stl`） | `5cb94acc` | CC BY-NC-SA 4.0、Pollen Robotics。営利目的の利用は不可。共有するときは出典、ライセンスへのリンク、変更の有無を示し、改変物も同じライセンスで配布 |
| [microduck-policies](https://huggingface.co/pollen-robotics/microduck-policies/tree/236d1835b03ac7b45d962efbf2fe3a6940206112)（学習済みポリシーの ONNX。[使用する 6 件](../../dev-env/config/robotd-policies.lock)） | `236d1835` | Apache-2.0、Pollen Robotics（モデルカードの `license` 欄で確認） |
| [onnx2c](https://github.com/kraiskil/onnx2c/tree/1154edbefb891129948bd494188109d68da9d5d7)（S1・Microduck の学習済みモデル model.onnx を C のコードに変換。生成された model.c がアプリに入る） | `1154edbe` | 独自の条件（自由に使用・配布可、作者は無保証。リポジトリの LICENSE.txt） |
| [protobuf](https://github.com/protocolbuffers/protobuf/tree/f0dc78d7e6e331b8c6bb2d5283e06aa26883ca7c)（onnx2c のビルドにだけ使用。実行ファイルに静的リンク） | v21.12 | BSD-3-Clause |

## 共通の学習・シミュレーション環境

[デスクトップ](../../dev-env/containers/webtop/files/robot-kde.base.dockerfile)、[S1 用 SIM](../../dev-env/containers/S1Simulation.Dockerfile)、[Isaac 環境](../../dev-env/containers/Isaac.Dockerfile)、[Microduck の学習処理](../../sdk/tools/duck_project.py) では依存の版が異なります。

| 対象 | 版・コミット | ライセンスと適用範囲 |
|---|---|---|
| [IsaacLab](https://github.com/isaac-sim/IsaacLab/tree/5c2ec81cb17532d32f7922dd7fcaae40d123b71a) | 2.3.1（`5c2ec81c`） | BSD-3-Clause。Mimic は Apache-2.0 |
| [Isaac Sim](../../dev-env/compose.isaac-build.yaml) | 5.1.0 | [NVIDIA の利用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) |
| [rsl-rl-lib](https://pypi.org/project/rsl-rl-lib/3.0.1/) | 3.0.1 | BSD-3-Clause。[共通 PPO](../../sdk/sim/learning/rl_core.py) |
| TensorDict | [0.8.3](https://pypi.org/project/tensordict/0.8.3/)（Isaac）、[0.10.0](https://pypi.org/project/tensordict/0.10.0/)（S1 SIM・CI） | 両版の wheel 内 LICENSE は MIT、METADATA は BSD。表記が不一致 |
| PyTorch | 2.9.1 | BSD-3-Clause。デスクトップは CPU 版、S1 SIM は CPU または CUDA 版。Isaac はベースイメージの版を使用 |
| MuJoCo | 3.10.0（デスクトップ・CI）、3.3.7（S1 SIM） | Apache-2.0 |
| Gymnasium | 1.2.3 | MIT。デスクトップのシミュレーション環境 |
| NumPy | 1.26.4、Isaac は 2 未満 | BSD-3-Clause。同梱ライブラリには個別条件あり |
| ONNX | 1.19.1、Isaac は 1.16 以上 2 未満 | Apache-2.0 |
| ONNX Runtime | 1.24.4 | MIT |
| SciPy | 環境依存 | BSD-3-Clause。S1 のオフライン再生用座標変換 |
| PyYAML | Isaac は 6 以上、他は環境依存 | MIT。機体プロファイルと io.yaml の読み込み |
| [better-actuator-models](https://github.com/Rhoban/bam/tree/7aa9bb8c2d6d926fb60972e3de121893a3d7d6ec) | 7aa9bb8c | Apache-2.0 |

## Microduck 純正の学習・再生環境

`duck stock` の Python 環境は [microduck_rl の uv.lock](https://github.com/pollen-robotics/microduck_rl/blob/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf/uv.lock) に従います。

| 対象 | 版・コミット | ライセンスと適用範囲 |
|---|---|---|
| mjlab | 1.3.0 | Apache-2.0 |
| MuJoCo・MuJoCo Warp・NVIDIA Warp | 3.10.0・3.8.1・1.12.0 | Apache-2.0 |
| rsl-rl-lib | 5.0.1 | BSD-3-Clause |
| TensorDict | 0.10.0 | wheel 内 LICENSE は MIT、METADATA は BSD |
| PyTorch | 2.9.1 / 2.9.1+cu129 | BSD-3-Clause。CUDA ライブラリは NVIDIA の条件 |
| NumPy | 2.4.1 | BSD-3-Clause。同梱ライブラリには個別条件あり |
| ONNX・ONNX Runtime | 1.22.0・1.24.4 | ONNX は Apache-2.0、ONNX Runtime は MIT |
| TensorBoard | 2.20.0 | Apache-2.0。純正学習の記録。Isaac の指標出力にも環境付属版を使用 |
| wandb | 0.24.0 | MIT。ログ出力を選択した場合の Python クライアント |
| Viser | 1.0.30 | [同梱 LICENSE](https://github.com/nerfstudio-project/viser/blob/v1.0.30/LICENSE) は Apache-2.0、[配布メタデータ](https://pypi.org/project/viser/1.0.30/) は MIT。表記が不一致 |

環境ごとの指定は [Microduck](../../dev-env/config/microduck.requirements.txt)、[シミュレーション](../../dev-env/config/simulation.requirements.txt)、[S1 Wi-Fi](../../sdk/robot/s1/wifi/requirements.txt)、[S1 ROS 2](../../sdk/robot/s1/ros2/requirements.txt) を見てください。

## コードと利用条件が異なる配布物

- コンテナのビルドでは、このほかに Android NDK、Rust ツールチェーン、uv、s6-overlay、Selkies、NVIDIA CUDA のベースイメージ、`duck stock fake-robot` の Debian 13（trixie）ベースイメージ、lwrcl の Yocto イメージなどを取得します。それぞれの条件は各提供元を確かめてください。
- PDF の生成には markdown-it-py、Playwright、PyMuPDF を使います。PyMuPDF は AGPL-3.0 または商用ライセンスです。これらはリポジトリには含めていません。
