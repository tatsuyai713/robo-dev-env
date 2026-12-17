# OSS・第三者提供物のライセンス一覧

対象は、同梱ファイルと、セットアップやビルド時に取得する主な直接依存です。OS パッケージや推移的依存の利用条件は、それぞれの LICENSE、NOTICE、ファイル内の表記を参照してください。

## 同梱するソースと設定

| 対象 | ライセンス・出典 |
|---|---|
| RoboMaster の機体記述 | MIT、Jérôme Guzzi。[変更点と出典](../../sdk/robot/s1/ros2/robomaster_description/NOTICE.md) |
| RoboMaster の ROS 2 メッセージ | MIT、Jérôme Guzzi。[変更点と出典](../../sdk/robot/s1/ros2/robomaster_msgs/NOTICE.md) |
| Webtop コンテナ | [GNU GPL v3](../../dev-env/containers/webtop/LICENSE)。ベースイメージの構成と各ライブラリの出典は [Webtop リポジトリ](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) を参照 |
| Chrome の seccomp 設定 | [Apache-2.0](../../dev-env/config/chrome-seccomp.LICENSE) |
| KDE のアイコンと壁紙 | [robot-icons/](../../dev-env/containers/webtop/files/robot-icons) の Docker、Isaac、Lichtblick、MuJoCo のロゴと、[旧壁紙](../../dev-env/config/desktop/microduck-eclipse.png) と [Microduck・S1 の壁紙](../../dev-env/config/desktop/microduck-s1-eclipse.png)（旧壁紙と S1 の RViz 表示を参考に AI で作成）。各ロゴは提供元の商標で、出典と利用条件は要確認 |
| PDF 用の Mermaid | [Mermaid 本体](https://github.com/mermaid-js/mermaid) は MIT。バンドル内の依存は各提供元の条件を参照 |

## セットアップ時に取得するリポジトリ

[サブモジュール](Technical/Environment/02-components.md) と [その他の固定リビジョン](../../dev-env/config/sources.lock) に合わせて、各リポジトリの名前から対象のコミットへリンクしています。「要確認」と書いたものは、その版のリポジトリ全体に適用される条件を確認できなかったものです。

| リポジトリ | コミット | ライセンス・確認事項 |
|---|---|---|
| [lwrcl](https://github.com/tatsuyai713/lwrcl/tree/50be258e2758e055a288bf9a91d364da24153610) | `50be258e` | Apache-2.0 |
| [lwrclpy](https://github.com/tatsuyai713/lwrclpy/tree/b0325179711c36e118b1fcab3832d1e422f3bd6d) | `b0325179` | パッケージ別。各 LICENSE を参照 |
| [mcap-navigator](https://github.com/tatsuyai713/mcap-navigator/tree/1dc6ce2631fc4256b93c4f0d8eea6354def3b716) | `1dc6ce26` | 要確認 |
| [mcap_builder](https://github.com/tatsuyai713/mcap_builder/tree/d6f3662b7204341797eaeca5ff97b8f659d02bda) | `d6f3662b` | MIT |
| [lwrclpy-web-node-editor](https://github.com/tatsuyai713/lwrclpy-web-node-editor/tree/5850eb8645c7d740a04570c6bcf6541cc596df2e) | `5850eb86` | 要確認 |
| [ros2-bag-record-play-webapp](https://github.com/tatsuyai713/ros2-bag-record-play-webapp/tree/0c2c39d0a77b28cdafc267b92e76d27f63ed3204) | `0c2c39d0` | 要確認 |
| [IsaacLab](https://github.com/isaac-sim/IsaacLab/tree/5c2ec81cb17532d32f7922dd7fcaae40d123b71a) | `5c2ec81c` | BSD-3-Clause。Mimic は Apache-2.0 |
| [lerobot](https://github.com/huggingface/lerobot/tree/0b067df57d21d3a02d6c511f1609172fa39ac29b) | `0b067df5` | Apache-2.0 |
| [microduck_rl](https://github.com/pollen-robotics/microduck_rl/tree/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf) | `5cb94acc` | Apache-2.0（下の行の 3D モデルを除く） |
| [microduck_rl の 3D モデル](https://github.com/pollen-robotics/microduck_rl/blob/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf/LICENSE-MODELS.md)（`robot/microduck/assets/*.stl`、`robot/xl330_test_bench/assets/*.stl`） | `5cb94acc` | CC BY-NC-SA 4.0、Pollen Robotics。営利目的の利用は不可。共有するときは出典、ライセンスへのリンク、変更の有無を示し、改変物も同じライセンスで配布 |
| [microduck-policies](https://huggingface.co/pollen-robotics/microduck-policies/tree/236d1835b03ac7b45d962efbf2fe3a6940206112)（学習済みポリシーの ONNX。[使用する 6 件](../../dev-env/config/robotd-policies.lock)） | `236d1835` | Apache-2.0、Pollen Robotics（モデルカードの `license` 欄で確認） |
| [microduck](https://github.com/pollen-robotics/microduck/tree/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4) | `7ebe9ae2` | Apache-2.0 |
| [lichtblick](https://github.com/tatsuyai713/lichtblick-mcap-navigator/tree/de538ca68decd2dea6c408a046d3cbb9883aa9f3) | `de538ca6` | MPL-2.0（BMW AG、Foxglove） |
| [onnx2c](https://github.com/kraiskil/onnx2c/tree/1154edbefb891129948bd494188109d68da9d5d7)（S1 の学習済みモデル model.onnx を C のコードに変換。生成された model.c がアプリに入る） | `1154edbe` | 独自の条件（自由に使用・配布可、作者は無保証。リポジトリの LICENSE.txt） |
| [protobuf](https://github.com/protocolbuffers/protobuf/tree/f0dc78d7e6e331b8c6bb2d5283e06aa26883ca7c)（onnx2c のビルドにだけ使用。実行ファイルに静的リンク） | v21.12 | BSD-3-Clause |

## SDK のビルドと Python 環境

| 依存先 | バージョン | ライセンス |
|---|---|---|
| [Mbed TLS](../../sdk/robot/s1/wifi/build) | 3.6.8 | Apache-2.0 OR GPL-2.0-or-later |
| python-mbedtls | 2.10.1 | MIT |
| PyAV（av） | 19.1.0 | BSD-3-Clause。FFmpeg は別途確認 |
| NumPy | 1.26.4 | BSD-3-Clause。同梱ライブラリは個別条件あり |
| MuJoCo | 3.10.0 / 3.3.7 | Apache-2.0 |
| Gymnasium | 1.2.3 | MIT |
| Stable-Baselines3 | 2.7.1 | MIT |
| ONNX Runtime | 1.24.4 | MIT |
| ONNX（onnx） | 1.19.1 | Apache-2.0 |
| PyTorch（S1 の学習と ONNX の書き出し。CPU 版） | 2.9.1 | BSD-3-Clause。同梱ライブラリは個別条件あり |
| [better-actuator-models](https://github.com/Rhoban/bam/tree/7aa9bb8c2d6d926fb60972e3de121893a3d7d6ec) | 7aa9bb8c | Apache-2.0 |
| mjlab（`duck stock` の学習。microduck_rl の uv.lock で固定） | 1.3.0 | Apache-2.0 |
| MuJoCo Warp ／ NVIDIA Warp（warp-lang） | 3.8.1 ／ 1.12.0 | Apache-2.0 |
| rsl-rl-lib | 5.0.1 | BSD-3-Clause |
| PyTorch（`duck stock` の学習。CUDA 12 版） | 2.9.1 | BSD-3-Clause。同梱の NVIDIA CUDA ライブラリは NVIDIA の条件 |
| Viser（`duck stock play` のビューア） | 1.0.30 | Apache-2.0 |

環境ごとの指定は [Microduck](../../dev-env/config/microduck.requirements.txt)、[シミュレーション](../../dev-env/config/simulation.requirements.txt)、[S1 Wi-Fi](../../sdk/robot/s1/wifi/requirements.txt)、[S1 ROS 2](../../sdk/robot/s1/ros2/requirements.txt) を見てください。

## コードと利用条件が異なる配布物

- コンテナのビルドでは、このほかに PyTorch、xacro、OpenH264、Android NDK、Rust ツールチェーン、uv、s6-overlay、Selkies、NVIDIA CUDA のベースイメージ、`duck stock fake-robot` の Debian 13（trixie）ベースイメージ、lwrcl の Yocto イメージなどを取得します。それぞれの条件は各提供元を確かめてください。
- PDF の生成には markdown-it-py、Playwright、PyMuPDF を使います。PyMuPDF は AGPL-3.0 または商用ライセンスです。これらはリポジトリには含めていません。
- Isaac Sim には NVIDIA の利用条件が適用されます。Isaac Lab のライセンスとは別に確認してください。
