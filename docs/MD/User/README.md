# ユーザーガイド

## 最初に選ぶコース

S1 を初めて使う方は [RoboMaster S1 開発ガイド](RoboMaster-S1/00-start.md) から始めます。Microduck や個別の操作を試す方は次の表から選んでください。

| 目的 | S1 | Microduck |
|---|---|---|
| PC で動きを見る | [01 の手順 1〜3](RoboMaster-S1/01-drive.md) | [01 の手順 1〜3](Microduck/01-drive.md) |
| C++ を書く | [文字列の配信](quickstart.md) | [口の開きの制御](quickstart.md) |
| 学習して SIM で試す | [PPO 実習](ppo.md) または [目標点サンプル](RoboMaster-S1/03-mujoco.md) | [PPO 実習](ppo.md) または [目標点サンプル](Microduck/02-mujoco.md) |
| 記録を見る | [08　MCAP](RoboMaster-S1/08-review.md) | [07　MCAP](Microduck/07-review.md) |
| 実機で動かす | [07　Wi-Fi 配布](RoboMaster-S1/07-deploy.md) | [06　SSH 配布](Microduck/06-deploy.md) |

## 共通の操作

| 手順 | PDF |
|---|---|
| [初めての C++ アプリ](quickstart.md) | [PDF](../../PDF/User/quickstart.pdf) |
| [PPO の学習と SIM 評価](ppo.md) | [PDF](../../PDF/User/ppo.pdf) |
| [入出力を選んでコードを生成する](signals.md) | [PDF](../../PDF/User/signals.pdf) |
| [SIM と学習条件を設定する](config.md) | [PDF](../../PDF/User/config.pdf) |
| [通信状態と異常を調べる](diagnostics.md) | [PDF](../../PDF/User/diagnostics.pdf) |

用語や通信経路の詳細は [技術資料](../Technical/README.md)、測定条件や数値は [試験記録](../Research/README.md) を参照してください。

## Microduck

| 章 | PDF |
|---|---|
| [00　ガイドの目次](Microduck/00-start.md) | [PDF](../../PDF/User/Microduck/00-start.pdf) |
| [01　セットアップとデモ](Microduck/01-drive.md) | [PDF](../../PDF/User/Microduck/01-drive.pdf) |
| [02　学習プロジェクトの作成と学習](Microduck/02-mujoco.md) | [PDF](../../PDF/User/Microduck/02-mujoco.pdf) |
| [03　Isaac Sim での学習](Microduck/03-isaac.md) | [PDF](../../PDF/User/Microduck/03-isaac.pdf) |
| [04　学習結果から C++ アプリを作り、SIM で動かす](Microduck/04-application.md) | [PDF](../../PDF/User/Microduck/04-application.pdf) |
| [05　SIL での動作確認](Microduck/05-sil.md) | [PDF](../../PDF/User/Microduck/05-sil.pdf) |
| [06　実機への配布と観測](Microduck/06-deploy.md) | [PDF](../../PDF/User/Microduck/06-deploy.pdf) |
| [07　MCAP の再生と比較](Microduck/07-review.md) | [PDF](../../PDF/User/Microduck/07-review.pdf) |
| [08　純正の学習 → ONNX → SIM2SIM → 実機](Microduck/08-stock.md) | [PDF](../../PDF/User/Microduck/08-stock.pdf) |
| [09　学習アプリを機体に配る](Microduck/09-robot.md) | [PDF](../../PDF/User/Microduck/09-robot.pdf) |

## RoboMaster S1

[00　RoboMaster S1 開発ガイド](RoboMaster-S1/00-start.md) ｜ [PDF](../../PDF/User/RoboMaster-S1/00-start.pdf)

この実習だけで PC と機体の準備、PPO 学習、SIM 再生、実機カメラの確認、走行と片付けまで進められます。04 と 05 は学習環境に応じて一方を選びます。

### S1 の補足資料　個別の機能を試すときに使う例

| 例 | PDF |
|---|---|
| [01　セットアップとデモ](RoboMaster-S1/01-drive.md) | [PDF](../../PDF/User/RoboMaster-S1/01-drive.pdf) |
| [02　C++ アプリと学習プロジェクトの作成](RoboMaster-S1/02-project.md) | [PDF](../../PDF/User/RoboMaster-S1/02-project.pdf) |
| [03　MuJoCo での学習](RoboMaster-S1/03-mujoco.md) | [PDF](../../PDF/User/RoboMaster-S1/03-mujoco.pdf) |
| [04　Isaac Sim での学習](RoboMaster-S1/04-isaac.md) | [PDF](../../PDF/User/RoboMaster-S1/04-isaac.pdf) |
| [05　C++ 制御コードの編集とビルド](RoboMaster-S1/05-application.md) | [PDF](../../PDF/User/RoboMaster-S1/05-application.pdf) |
| [06　SIL での動作確認](RoboMaster-S1/06-sil.md) | [PDF](../../PDF/User/RoboMaster-S1/06-sil.pdf) |
| [07　実機への配布と観測](RoboMaster-S1/07-deploy.md) | [PDF](../../PDF/User/RoboMaster-S1/07-deploy.pdf) |
| [08　MCAP の再生と比較](RoboMaster-S1/08-review.md) | [PDF](../../PDF/User/RoboMaster-S1/08-review.pdf) |
| [09　浮上状態での往復試験](RoboMaster-S1/09-shuttle.md) | [PDF](../../PDF/User/RoboMaster-S1/09-shuttle.pdf) |
| [10　認識と行動計画を2本のアプリで動かす](RoboMaster-S1/10-ball-pair.md) | [PDF](../../PDF/User/RoboMaster-S1/10-ball-pair.pdf) |
