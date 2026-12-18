# 技術資料

Microduck と RoboMaster S1 の構成、通信、SDK の仕様を掲載しています。セットアップとデモの手順は [ユーザーガイド](../User/README.md) にあります。

- [機体プロファイルと共通 CLI](Robot-SDK.md) ・ [PDF](../../PDF/Technical/Robot-SDK.pdf)
- [Isaac Lab と強化学習の SIM 検証](Isaac-PPO.md) ・ [PDF](../../PDF/Technical/Isaac-PPO.pdf)
- [商用ロボットの量産開発に向けた設計案](Production.md) ・ [PDF](../../PDF/Technical/Production.pdf)

## 仕様を調べる入口

| 調べたいこと | 実装と照合する資料 |
|---|---|
| コマンドの分岐と対象機種 | [robot.yaml と CLI](Robot-SDK.md) |
| 学習モデルが受け取る値 | [ポリシー API](Environment/17-policy-api.md)・[S1 の実装例](RoboMaster-S1/13-training.md) |
| 機体内に届くファイルと起動順 | [S1 Launcher](RoboMaster-S1/12-s1-deployment.md)・[Microduck アプリ](Microduck/06-microduck-app.md) |
| センサー値と指令 | [S1 のトピック](RoboMaster-S1/06-s1-topics.md)・[Microduck の robotd](Microduck/03-robotd-internals.md) |
| 結果の保存先と再現条件 | [作業データ](Environment/20-workspace-data.md)・[CI の試験範囲](../../../ci/README.md) |

## Microduck

| 章 | PDF |
|---|---|
| [01　Microduck のシステム構成と通信](Microduck/01-microduck-architecture.md) | [PDF](../../PDF/Technical/Microduck/01-microduck-architecture.pdf) |
| [02　Microduck 純正 OS と歩行制御](Microduck/02-microduck-internals.md) | [PDF](../../PDF/Technical/Microduck/02-microduck-internals.pdf) |
| [03　robotd の通信と内部処理](Microduck/03-robotd-internals.md) | [PDF](../../PDF/Technical/Microduck/03-robotd-internals.pdf) |
| [04　robotd の起動と観測](Microduck/04-robotd.md) | [PDF](../../PDF/Technical/Microduck/04-robotd.pdf) |
| [05　Microduck の制御方式と開発手順](Microduck/05-microduck-control-workflows.md) | [PDF](../../PDF/Technical/Microduck/05-microduck-control-workflows.pdf) |
| [06　Microduck の CMake アプリ開発](Microduck/06-microduck-app.md) | [PDF](../../PDF/Technical/Microduck/06-microduck-app.pdf) |
| [07　機体状態と歩行モデルの出力](Microduck/07-microduck-development.md) | [PDF](../../PDF/Technical/Microduck/07-microduck-development.pdf) |
| [08　robotd を使った歩行モデルの評価](Microduck/08-microduck-robotd-workflow.md) | [PDF](../../PDF/Technical/Microduck/08-microduck-robotd-workflow.pdf) |
| [09　LWRCL を使った機体制御](Microduck/09-microduck-lwrcl-workflow.md) | [PDF](../../PDF/Technical/Microduck/09-microduck-lwrcl-workflow.pdf) |
| [10　Microduck の開発コンテナ](Microduck/10-microduck.md) | [PDF](../../PDF/Technical/Microduck/10-microduck.pdf) |
| [11　lwrcl の Yocto SDK と実行環境](Microduck/11-lwrcl-yocto.md) | [PDF](../../PDF/Technical/Microduck/11-lwrcl-yocto.pdf) |

## RoboMaster S1

| 章 | PDF |
|---|---|
| [01　RoboMaster S1 のシステム構成と通信](RoboMaster-S1/01-s1-architecture.md) | [PDF](../../PDF/Technical/RoboMaster-S1/01-s1-architecture.pdf) |
| [02　S1 のサービス構成と映像処理](RoboMaster-S1/02-s1-services.md) | [PDF](../../PDF/Technical/RoboMaster-S1/02-s1-services.pdf) |
| [03　S1 の開発環境と実機への配布](RoboMaster-S1/03-s1-development.md) | [PDF](../../PDF/Technical/RoboMaster-S1/03-s1-development.pdf) |
| [04　S1 での C++ アプリの実行](RoboMaster-S1/04-robomaster-s1.md) | [PDF](../../PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf) |
| [05　Lichtblick による観測と記録](RoboMaster-S1/05-s1-lichtblick.md) | [PDF](../../PDF/Technical/RoboMaster-S1/05-s1-lichtblick.pdf) |
| [06　S1 の ROS 2 トピック](RoboMaster-S1/06-s1-topics.md) | [PDF](../../PDF/Technical/RoboMaster-S1/06-s1-topics.pdf) |
| [07　S1 ネイティブ SDK の API](RoboMaster-S1/07-s1-api.md) | [PDF](../../PDF/Technical/RoboMaster-S1/07-s1-api.pdf) |
| [08　ROS 2 と SIM・H.264 の受信](../../../sdk/robot/s1/ros2/README.md) | [PDF](../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) |
| [09　S1 の強化学習と機体上の推論](../../../sdk/sim/learning/s1/README.md) | [PDF](../../PDF/Technical/RoboMaster-S1/09-s1-learning.pdf) |
| [10　S1 URDF とメッシュの出典](../../../sdk/robot/s1/ros2/robomaster_description/NOTICE.md) | [PDF](../../PDF/Technical/RoboMaster-S1/10-s1-description-notice.pdf) |
| [11　S1 ROS 2 メッセージの出典](../../../sdk/robot/s1/ros2/robomaster_msgs/NOTICE.md) | [PDF](../../PDF/Technical/RoboMaster-S1/11-s1-msgs-notice.pdf) |
| [12　S1 の Wi-Fi 配布と機体内実行](RoboMaster-S1/12-s1-deployment.md) | [PDF](../../PDF/Technical/RoboMaster-S1/12-s1-deployment.pdf) |
| [13　学習 API と停止課題の実装例](RoboMaster-S1/13-training.md) | [PDF](../../PDF/Technical/RoboMaster-S1/13-training.pdf) |
| [14　往復試験の速度制御と評価関数](RoboMaster-S1/14-shuttle.md) | [PDF](../../PDF/Technical/RoboMaster-S1/14-shuttle.pdf) |
| [15　画像認識と行動計画のプロセス間通信](RoboMaster-S1/15-ball-pair.md) | [PDF](../../PDF/Technical/RoboMaster-S1/15-ball-pair.pdf) |

## 開発環境とツール

[シミュレーション CI](../../../ci/README.md) ・ [PDF](../../PDF/Technical/Environment/15-ci.pdf)

| 章 | PDF |
|---|---|
| [01　開発環境のシステム構成](Environment/01-system.md) | [PDF](../../PDF/Technical/Environment/01-system.pdf) |
| [02　外部プロジェクトと依存関係](Environment/02-components.md) | [PDF](../../PDF/Technical/Environment/02-components.pdf) |
| [03　開発手順と試験記録](Environment/03-development-guide.md) | [PDF](../../PDF/Technical/Environment/03-development-guide.pdf) |
| [04　クロスコンパイル](Environment/04-cross.md) | [PDF](../../PDF/Technical/Environment/04-cross.pdf) |
| [05　SIL、デスクトップ、MCAP](Environment/05-simulation.md) | [PDF](../../PDF/Technical/Environment/05-simulation.pdf) |
| [06　強化学習](Environment/06-learning.md) | [PDF](../../PDF/Technical/Environment/06-learning.pdf) |
| [07　MCAP Navigator で記録を見る](Environment/07-mcap-navigator.md) | [PDF](../../PDF/Technical/Environment/07-mcap-navigator.pdf) |
| [08　robo-dev-env の概要](../../../README.md) | [PDF](../../PDF/Technical/Environment/08-workspace.pdf) |
| [09　開発環境のセットアップ](../../../dev-env/README.md) | [PDF](../../PDF/Technical/Environment/09-dev-env.pdf) |
| [10　SDK の使い方](../../../sdk/README.md) | [PDF](../../PDF/Technical/Environment/10-sdk.pdf) |
| [11　実機向け SDK](../../../sdk/robot/README.md) | [PDF](../../PDF/Technical/Environment/11-sdk-robot.pdf) |
| [12　シミュレーション SDK](../../../sdk/sim/README.md) | [PDF](../../PDF/Technical/Environment/12-sdk-sim.pdf) |
| [13　サンプル一覧](../../../samples/README.md) | [PDF](../../PDF/Technical/Environment/13-samples.pdf) |
| [14　Webtop の構成](../../../dev-env/containers/webtop/README.md) | [PDF](../../PDF/Technical/Environment/14-dev-env-containers-webtop.pdf) |
| [16　LWRCL のイメージを作って公開する](Environment/16-lwrcl-images.md) | [PDF](../../PDF/Technical/Environment/16-lwrcl-images.pdf) |
| [17　共通の推論 API と LWRCL](Environment/17-policy-api.md) | [PDF](../../PDF/Technical/Environment/17-policy-api.pdf) |
| [18　ワークスペースの設定と操作](Environment/18-workspace-details.md) | [PDF](../../PDF/Technical/Environment/18-workspace-details.pdf) |
| [19　Windows の VS Code と WSL の接続](../../../dev-env/VSCode-WSL.md) | [PDF](../../PDF/Technical/Environment/19-vscode-wsl.pdf) |
| [20　利用者別の作業データ](Environment/20-workspace-data.md) | [PDF](../../PDF/Technical/Environment/20-workspace-data.pdf) |
