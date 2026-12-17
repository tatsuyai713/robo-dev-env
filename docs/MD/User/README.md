# ユーザーガイド

[パッケージの診断、Watchdog、接続ノード数](diagnostics.md)（[PDF](../../PDF/User/diagnostics.pdf)）

[duck config と s1 config で SIM・学習を設定する](config.md)（[PDF](../../PDF/User/config.pdf)）

初めてコードを書く場合は [C++ アプリを作って SIM で試す](quickstart.md)（[PDF](../../PDF/User/quickstart.pdf)）から始めます。学習を省いて、両機種のプロジェクト作成、編集、記録まで試せます。

両機種とも 01 で開発環境をセットアップし、シミュレーターでデモを実行します。S1 のアプリ作成は 02 から、Microduck のモデルを使わないアプリ作成は [05 の 4 章](Microduck/05-sil.md) から始めます（どちらも `project new 名前` のあと io.yaml で信号を選び、app.hpp に書く同じ進め方です）。学習する場合は、使うシミュレーターに対応する章を選んでください。

[機種別の YAML から信号を選び、LWRCL の購読・配信コードを生成する手順](signals.md)（[PDF](../../PDF/User/signals.pdf)）

## Microduck

| 章 | PDF |
|---|---|
| [00　ガイドの目次](Microduck/00-start.md) | [PDF](../../PDF/User/Microduck/00-start.pdf) |
| [01　セットアップとデモ](Microduck/01-drive.md) | [PDF](../../PDF/User/Microduck/01-drive.pdf) |
| [02　学習プロジェクトの作成と学習](Microduck/02-mujoco.md) | [PDF](../../PDF/User/Microduck/02-mujoco.pdf) |
| [03　Isaac Sim での学習（以前の形式）](Microduck/03-isaac.md) | [PDF](../../PDF/User/Microduck/03-isaac.pdf) |
| [04　学習結果から C++ アプリを作り、SIM で動かす](Microduck/04-application.md) | [PDF](../../PDF/User/Microduck/04-application.pdf) |
| [05　SIL での動作確認](Microduck/05-sil.md) | [PDF](../../PDF/User/Microduck/05-sil.pdf) |
| [06　実機への配布と観測](Microduck/06-deploy.md) | [PDF](../../PDF/User/Microduck/06-deploy.pdf) |
| [07　MCAP の再生と比較](Microduck/07-review.md) | [PDF](../../PDF/User/Microduck/07-review.pdf) |
| [08　純正の学習 → ONNX → SIM2SIM → 実機](Microduck/08-stock.md) | [PDF](../../PDF/User/Microduck/08-stock.pdf) |
| [09　学習アプリを機体に配る](Microduck/09-robot.md) | [PDF](../../PDF/User/Microduck/09-robot.pdf) |

## RoboMaster S1

| 章 | PDF |
|---|---|
| [00　ガイドの目次](RoboMaster-S1/00-start.md) | [PDF](../../PDF/User/RoboMaster-S1/00-start.pdf) |
| [01　セットアップとデモ](RoboMaster-S1/01-drive.md) | [PDF](../../PDF/User/RoboMaster-S1/01-drive.pdf) |
| [02　C++ アプリと学習プロジェクトの作成](RoboMaster-S1/02-project.md) | [PDF](../../PDF/User/RoboMaster-S1/02-project.pdf) |
| [03　MuJoCo での学習](RoboMaster-S1/03-mujoco.md) | [PDF](../../PDF/User/RoboMaster-S1/03-mujoco.pdf) |
| [04　Isaac Sim での学習](RoboMaster-S1/04-isaac.md) | [PDF](../../PDF/User/RoboMaster-S1/04-isaac.pdf) |
| [05　C++ 制御コードの編集とビルド](RoboMaster-S1/05-application.md) | [PDF](../../PDF/User/RoboMaster-S1/05-application.pdf) |
| [06　SIL での動作確認](RoboMaster-S1/06-sil.md) | [PDF](../../PDF/User/RoboMaster-S1/06-sil.pdf) |
| [07　実機への配布と観測](RoboMaster-S1/07-deploy.md) | [PDF](../../PDF/User/RoboMaster-S1/07-deploy.pdf) |
| [08　MCAP の再生と比較](RoboMaster-S1/08-review.md) | [PDF](../../PDF/User/RoboMaster-S1/08-review.pdf) |
| [09　浮上状態での往復試験](RoboMaster-S1/09-shuttle.md) | [PDF](../../PDF/User/RoboMaster-S1/09-shuttle.pdf) |
