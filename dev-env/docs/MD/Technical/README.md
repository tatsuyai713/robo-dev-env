# 詳細技術資料

手順に沿って試す場合は [機種別の入門ガイド](../User/README.md) を開いてください。各機種の 01 で純正部分、機体内 SDK、機体外 PC の境界を確認します。続いて純正サービスの役割とデータ経路を追い、実装・検証・API の各章へ進みます。

## Microduck

01〜04 で純正 OS と robotd の通信仕様を確認し、05〜07 で SDK のビルドと検証に進みます。08 は純正制御の利用、09 は独自制御の実装です。

| 読む内容 | 印刷用 |
|---|---|
| [01　Microduck｜全体構成と通信境界](Microduck/01-microduck-architecture.md) | [PDF](../../PDF/Technical/Microduck/01-microduck-architecture.pdf) |
| [02　Microduck 純正実機の OS と歩行制御](Microduck/02-microduck-internals.md) | [PDF](../../PDF/Technical/Microduck/02-microduck-internals.pdf) |
| [03　Microduck の robotd 技術解説](Microduck/03-robotd-internals.md) | [PDF](../../PDF/Technical/Microduck/03-robotd-internals.pdf) |
| [04　Microduck の robotd の仕組みと使い方](Microduck/04-robotd.md) | [PDF](../../PDF/Technical/Microduck/04-robotd.pdf) |
| [05　Microduck｜開発環境と制御方式の選択](Microduck/05-microduck-control-workflows.md) | [PDF](../../PDF/Technical/Microduck/05-microduck-control-workflows.pdf) |
| [06　Microduck の CMake アプリ開発](Microduck/06-microduck-app.md) | [PDF](../../PDF/Technical/Microduck/06-microduck-app.pdf) |
| [07　Microduck 開発実習｜状態からモデル出力を追う](Microduck/07-microduck-development.md) | [PDF](../../PDF/Technical/Microduck/07-microduck-development.pdf) |
| [08　Microduck｜robotd で自作の歩行モデルを評価する](Microduck/08-microduck-robotd-workflow.md) | [PDF](../../PDF/Technical/Microduck/08-microduck-robotd-workflow.pdf) |
| [09　Microduck｜LWRCL で機体の制御系を作る](Microduck/09-microduck-lwrcl-workflow.md) | [PDF](../../PDF/Technical/Microduck/09-microduck-lwrcl-workflow.pdf) |
| [10　Microduck 開発](Microduck/10-microduck.md) | [PDF](../../PDF/Technical/Microduck/10-microduck.pdf) |
| [11　GHCR 版 lwrcl Yocto 開発環境](Microduck/11-lwrcl-yocto.md) | [PDF](../../PDF/Technical/Microduck/11-lwrcl-yocto.pdf) |

## RoboMaster-S1

01〜02 で機体内外の境界と起動順を確認し、03〜05 で配布・実行・観測を追います。06 以降はトピック、API、実装例の参照用です。

| 読む内容 | 印刷用 |
|---|---|
| [01　RoboMaster S1｜全体構成と通信境界](RoboMaster-S1/01-s1-architecture.md) | [PDF](../../PDF/Technical/RoboMaster-S1/01-s1-architecture.pdf) |
| [02　S1 のサービス構成と映像処理](RoboMaster-S1/02-s1-services.md) | [PDF](../../PDF/Technical/RoboMaster-S1/02-s1-services.pdf) |
| [03　RoboMaster S1｜開発環境と実機への配布](RoboMaster-S1/03-s1-development.md) | [PDF](../../PDF/Technical/RoboMaster-S1/03-s1-development.pdf) |
| [04　RoboMaster S1 で自作 C++ プログラムを動かす](RoboMaster-S1/04-robomaster-s1.md) | [PDF](../../PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf) |
| [05　RoboMaster S1 ｜ Lichtblick で見る・記録する](RoboMaster-S1/05-s1-lichtblick.md) | [PDF](../../PDF/Technical/RoboMaster-S1/05-s1-lichtblick.pdf) |
| [06　S1 ROS 2 トピックと API リファレンス](RoboMaster-S1/06-s1-topics.md) | [PDF](../../PDF/Technical/RoboMaster-S1/06-s1-topics.pdf) |
| [07　S1 ネイティブ SDK ｜ API 一覧](RoboMaster-S1/07-s1-api.md) | [PDF](../../PDF/Technical/RoboMaster-S1/07-s1-api.pdf) |
| [08　ROS 2 と SIM・H.264 の受信](../../../../sdk/robot/s1/ros2/README.md) | [PDF](../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) |
| [09　S1 の強化学習と機体上の推論](../../../../sdk/sim/learning/s1/README.md) | [PDF](../../PDF/Technical/RoboMaster-S1/09-s1-learning.pdf) |
| [10　S1 URDF とメッシュの出典](../../../../sdk/robot/s1/ros2/robomaster_description/NOTICE.md) | [PDF](../../PDF/Technical/RoboMaster-S1/10-s1-description-notice.pdf) |
| [11　S1 ROS 2 メッセージの出典](../../../../sdk/robot/s1/ros2/robomaster_msgs/NOTICE.md) | [PDF](../../PDF/Technical/RoboMaster-S1/11-s1-msgs-notice.pdf) |

## 開発環境とツール

| 読む内容 | 印刷用 |
|---|---|
| [01　開発システム構成](Environment/01-system.md) | [PDF](../../PDF/Technical/Environment/01-system.pdf) |
| [02　既存プロジェクトと OSS の活用](Environment/02-components.md) | [PDF](../../PDF/Technical/Environment/02-components.pdf) |
| [03　開発の始め方と試験の進め方](Environment/03-development-guide.md) | [PDF](../../PDF/Technical/Environment/03-development-guide.pdf) |
| [04　クロスコンパイル](Environment/04-cross.md) | [PDF](../../PDF/Technical/Environment/04-cross.pdf) |
| [05　SIL・GUI・MCAP](Environment/05-simulation.md) | [PDF](../../PDF/Technical/Environment/05-simulation.pdf) |
| [06　強化学習](Environment/06-learning.md) | [PDF](../../PDF/Technical/Environment/06-learning.pdf) |
| [07　ロボット学習の公開 MCAP サンプル](Environment/07-public-mcap.md) | [PDF](../../PDF/Technical/Environment/07-public-mcap.pdf) |
| [08　ワークスペース全体](../../../../README.md) | [PDF](../../PDF/Technical/Environment/08-workspace.pdf) |
| [09　開発環境のセットアップ](../../../README.md) | [PDF](../../PDF/Technical/Environment/09-dev-env.pdf) |
| [10　SDK の使い方](../../../../sdk/README.md) | [PDF](../../PDF/Technical/Environment/10-sdk.pdf) |
| [11　実機向け SDK](../../../../sdk/robot/README.md) | [PDF](../../PDF/Technical/Environment/11-sdk-robot.pdf) |
| [12　シミュレーション SDK](../../../../sdk/sim/README.md) | [PDF](../../PDF/Technical/Environment/12-sdk-sim.pdf) |
| [13　サンプル一覧](../../../../samples/README.md) | [PDF](../../PDF/Technical/Environment/13-samples.pdf) |
| [14　Webtop の構成](../../../containers/webtop/README.md) | [PDF](../../PDF/Technical/Environment/14-dev-env-containers-webtop.pdf) |
| [15　PixelFlux](../../../containers/webtop/files/pixelflux/README.md) | [PDF](../../PDF/Technical/Environment/15-pixelflux.pdf) |
| [16　Mesa D3D12 の検証](../../../containers/webtop/files/patches/mesa-d3d12-bgrx-validation.md) | [PDF](../../PDF/Technical/Environment/16-patches-mesa-d3d12-bgrx-validation.pdf) |
| [17　共通の推論 API と LWRCL](Environment/17-policy-api.md) | [PDF](../../PDF/Technical/Environment/17-policy-api.pdf) |
| [18　ワークスペースの構成と開発コマンド](Environment/18-workspace-details.md) | [PDF](../../PDF/Technical/Environment/18-workspace-details.pdf) |
