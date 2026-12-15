# OSS・第三者提供物のライセンス一覧

対象は、同梱ファイルと、セットアップやビルド時に取得する主な直接依存です。OS パッケージや推移的依存の利用条件は、それぞれの LICENSE、NOTICE、ファイル内の表記を参照してください。

## 同梱するソースと設定

| 対象 | ライセンス・出典 |
|---|---|
| RoboMaster の機体記述 | MIT、Jérôme Guzzi。[変更点と出典](../../../sdk/robot/s1/ros2/robomaster_description/NOTICE.md) |
| RoboMaster の ROS 2 メッセージ | MIT、Jérôme Guzzi。[変更点と出典](../../../sdk/robot/s1/ros2/robomaster_msgs/NOTICE.md) |
| Webtop コンテナ | [GNU GPL v3](../../containers/webtop/LICENSE)。VA-API の直列化用 C ファイルは MIT、drm-hdmi-builtin.patch は GPL-2.0 |
| Chrome の seccomp 設定 | [Apache-2.0](../../config/chrome-seccomp.LICENSE) |
| PixelFlux の wheel 4 本とパッチ 3 本 | 上流の [pixelflux](https://github.com/linuxserver/pixelflux) をビルドしたバイナリと、その変更差分。[版とハッシュ](../../containers/webtop/files/pixelflux/README.md)。ライセンスは要確認 |
| Mesa 向けパッチ 8 本と Xvfb 向けパッチ | [patches/](../../containers/webtop/files/patches) にある上流ソースへの変更差分。Mesa と X.Org Server はどちらも MIT 系で、パッチもパッチ先の条件に従う |
| WSL カーネル向けパッチ | ax88179_178a-nomaxmtu.patch と drm-hdmi-builtin.patch は Linux カーネルへの変更差分で、GPL-2.0 |
| Lichtblick 向けパッチ | [mcap-selection.patch](../../containers/mcap-selection.patch) と [s1-led.patch](../../containers/s1-led.patch) は lichtblick への変更差分で、MPL-2.0 |
| zenoh-pico 向けパッチ | [android.patch](../../../sdk/robot/s1/zenoh-pico/android.patch) は zenoh-pico への変更差分で、Apache-2.0 OR EPL-2.0 |
| lwrcl 向けパッチ | [android-uds.patch](../../../sdk/cmake/android-uds.patch) は取得したソースへの変更差分で、パッチ先の条件に従う |
| KDE のアイコンと壁紙 | [robot-icons/](../../containers/webtop/files/robot-icons) の Docker、Isaac、Lichtblick、MuJoCo のロゴと、[壁紙](../../config/desktop/microduck-eclipse.png)。各ロゴは提供元の商標で、出典と利用条件は要確認 |
| DJI 純正の起動スクリプト | [dji_scratch.py.bak](../../../sdk/robot/s1/dji_scratch.py.bak) は機体から取得した純正ファイル、[dji_scratch.py](../../../sdk/robot/s1/dji_scratch.py) はそれに SDK の呼び出しを加えたもの。DJI の著作物で、再配布条件は未確認 |
| PDF 用の Mermaid | [Mermaid 本体](https://github.com/mermaid-js/mermaid) は MIT。バンドル内の依存は各提供元の条件を参照 |

## セットアップ時に取得するリポジトリ

[取得元と固定リビジョン](../../config/sources.lock) に合わせて、各リポジトリの名前から対象のコミットへリンクしています。「要確認」と書いたものは、その版のリポジトリ全体に適用される条件を確認できなかったものです。

| リポジトリ | コミット | ライセンス・確認事項 |
|---|---|---|
| [lwrcl](https://github.com/tatsuyai713/lwrcl/tree/10c7496f6b988479033bf5d4367971b2712ff72d) | `10c7496f` | Apache-2.0 |
| [lwrclpy](https://github.com/tatsuyai713/lwrclpy/tree/b0325179711c36e118b1fcab3832d1e422f3bd6d) | `b0325179` | パッケージ別。各 LICENSE を参照 |
| [mcap-navigator](https://github.com/tatsuyai713/mcap-navigator/tree/7cbe4b87a360f9583eabf38c25c36399e73e439b) | `7cbe4b87` | 要確認 |
| [mcap_builder](https://github.com/tatsuyai713/mcap_builder/tree/d6f3662b7204341797eaeca5ff97b8f659d02bda) | `d6f3662b` | MIT |
| [lwrclpy-web-node-editor](https://github.com/tatsuyai713/lwrclpy-web-node-editor/tree/5850eb8645c7d740a04570c6bcf6541cc596df2e) | `5850eb86` | 要確認 |
| [ros2-bag-record-play-webapp](https://github.com/tatsuyai713/ros2-bag-record-play-webapp/tree/0c2c39d0a77b28cdafc267b92e76d27f63ed3204) | `0c2c39d0` | 要確認 |
| [IsaacLab](https://github.com/isaac-sim/IsaacLab/tree/5c2ec81cb17532d32f7922dd7fcaae40d123b71a) | `5c2ec81c` | BSD-3-Clause。Mimic は Apache-2.0 |
| [lerobot](https://github.com/huggingface/lerobot/tree/0b067df57d21d3a02d6c511f1609172fa39ac29b) | `0b067df5` | Apache-2.0 |
| [microduck_rl](https://github.com/pollen-robotics/microduck_rl/tree/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf) | `5cb94acc` | Apache-2.0。モデルは下記参照 |
| [microduck](https://github.com/pollen-robotics/microduck/tree/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa) | `0a42f5e6` | Apache-2.0 |
| [lichtblick](https://github.com/tatsuyai713/lichtblick-mcap-navigator/tree/a866dc8be240c9453dabe1b7afb599ad4e105651) | `a866dc8b` | MPL-2.0（BMW AG、Foxglove） |

## SDK のビルドと Python 環境

| 依存先 | バージョン | ライセンス |
|---|---|---|
| [zenoh-pico](../../../sdk/robot/s1/zenoh-pico/build) / eclipse-zenoh | 1.10.2 | Apache-2.0 OR EPL-2.0 |
| [Mbed TLS](../../../sdk/robot/s1/wifi/build) | 3.6.8 | Apache-2.0 OR GPL-2.0-or-later |
| python-mbedtls | 2.10.1 | MIT |
| PyAV（av） | 19.1.0 | BSD-3-Clause。FFmpeg は別途確認 |
| NumPy | 1.26.4 | BSD-3-Clause。同梱ライブラリは個別条件あり |
| MuJoCo | 3.10.0 / 3.3.7 | Apache-2.0 |
| Gymnasium | 1.2.3 | MIT |
| Stable-Baselines3 | 2.7.1 | MIT |
| ONNX Runtime | 1.24.4 | MIT |
| [better-actuator-models](https://github.com/Rhoban/bam/tree/7aa9bb8c2d6d926fb60972e3de121893a3d7d6ec) | 7aa9bb8c | Apache-2.0 |

環境ごとの指定は [Microduck](../../config/microduck.requirements.txt)、[シミュレーション](../../config/simulation.requirements.txt)、[強化学習](../../config/rl.requirements.txt)、[S1 Wi-Fi](../../../sdk/robot/s1/wifi/requirements.txt)、[S1 ROS 2](../../../sdk/robot/s1/ros2/requirements.txt) を見てください。

## コードと利用条件が異なる配布物

- microduck_rl の [対象 3D モデル](https://github.com/pollen-robotics/microduck_rl/blob/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf/LICENSE-MODELS.md) は Pollen Robotics の CC BY-NC-SA 4.0 です。
- [学習済みポリシー](../../config/robotd-policies.lock) の ONNX ファイルは利用・再配布条件が未確認です。
- 公開 MCAP 4 件の出典と利用条件は、[公開 MCAP サンプル](Technical/Environment/07-public-mcap.md) にまとめています。
- コンテナのビルドでは、このほかに PyTorch、xacro、OpenH264、Android NDK、Rust ツールチェーン、uv、s6-overlay、Selkies、NVIDIA CUDA のベースイメージ、lwrcl の Yocto イメージなどを取得します。それぞれの条件は各提供元を確かめてください。
- PDF の生成には markdown-it-py、Playwright、PyMuPDF を使います。PyMuPDF は AGPL-3.0 または商用ライセンスです。これらはリポジトリには含めていません。
- Isaac Sim には NVIDIA の利用条件が適用されます。Isaac Lab のライセンスとは別に確認してください。
