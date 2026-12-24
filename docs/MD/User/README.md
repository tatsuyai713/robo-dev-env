# ユーザーガイド

## 実機なしで学習から APP 実行まで進める

- [S1 の VISION と PLAN を別々に学習し、結合して動かす](RoboMaster-S1/11-ball-training.md)
- [S1 のカメラ画像から動きまでを 1 モデルで強化学習する](RoboMaster-S1/12-vision-plan.md)
- [S1 の 3D 世界を作って撮影し、背景を増やして学習し直す](RoboMaster-S1/13-worlds.md)
- [Microduck の学習テンプレートから歩行 APP を作る](Microduck/00-beginner.md)
- [Microduck 純正 SIM の監視・記録から実機への適用と復帰まで](Microduck/16-stock-operation.md)
- [Microduck の関節 PPO を純正 robotd で動かす](Microduck/15-stock-compatibility.md)
- [Microduck の 3 種類の関節 PPO　起立、歩行、起立から歩行まで](Microduck/14-motion.md)
- [Microduck の座位から起立・歩行を関節指令で学ぶ](Microduck/10-direct-joints.md)
- [Microduck の立位から全身 PPO を学習し、実機用推論コードと照合する](Microduck/13-locomotion.md)
- [Microduck の世界を作り、頭部カメラで撮影する](Microduck/11-worlds.md)

## 最初に選ぶコース

RoboMaster S1 は、次の 2 つのコースのどちらかで始めます。強化学習を初めて使う方は、コース A から始めてください。

| コース | 内容 | 読む順番 |
|---|---|---|
| コース A「テンプレートで作る基本の流れ」（強化学習が初めての方に推奨） | ひな形から C++ アプリと学習用プロジェクトを作り、学習、SIM、SIL、実機への配布、記録の確認までを 1 段ずつ進めます | [01](RoboMaster-S1/01-drive.md) → [02](RoboMaster-S1/02-project.md) → [03](RoboMaster-S1/03-mujoco.md) または [04](RoboMaster-S1/04-isaac.md) → [05](RoboMaster-S1/05-application.md) → [06](RoboMaster-S1/06-sil.md) → [07](RoboMaster-S1/07-deploy.md) → [08](RoboMaster-S1/08-review.md) |
| コース B「画像でボールを追う応用」 | カメラ画像でボールを追うモデルを学習し、実機で追従と LED の点灯を試します。続けて、認識と行動計画を 2 つのノードに分けたプロジェクトを作ります | [00](RoboMaster-S1/00-start.md) → [10](RoboMaster-S1/10-ball-pair.md) |

03 と 04 は、学習に使う物理 SIM の違いです。CPU だけで始める場合は 03 の MuJoCo を選びます。[09](RoboMaster-S1/09-shuttle.md) は、コース A の後に試せる往復走行の例です。

### Microduck のコース

Microduck は、次のどちらかで始めます。どのコースも、実機がなくても SIM まで進められます。強化学習を初めて使う方は、コース M1 から始めてください。

| コース | 内容 | 読む順番 |
|---|---|---|
| コース M1「目標点サンプルで学習の流れを通す」（強化学習が初めての方に推奨） | 完成したサンプル（交差エントロピー法）を学習し、C++ アプリにして robotd SIM で動かし、記録を見ます。続けて、自分で io.yaml・model.py・train.py を書いて学習します。最後に PPO（強化学習）を試します | [01 の 1〜3](Microduck/01-drive.md) → [02](Microduck/02-mujoco.md)（「実機なしで一度通して試す」の後に 1〜7） → [04](Microduck/04-application.md) → [05 の 1〜2](Microduck/05-sil.md) → [07](Microduck/07-review.md) → [PPO 実習の Microduck](ppo.md) |
| コース M2「学習なしで C++ アプリを書く」 | io.yaml で信号を選び、app.hpp に処理を書いて、robotd SIM で口を動かし、歩かせます | [01 の 1〜3](Microduck/01-drive.md) → [初めての C++ アプリ](quickstart.md) → [05 の 4](Microduck/05-sil.md) → [07](Microduck/07-review.md) |

実機がある場合は、どちらのコースの後でも [06](Microduck/06-deploy.md)（接続と常駐の管理）→ [09](Microduck/09-robot.md)（学習アプリを機体に配る）に進みます。NVIDIA GPU で Isaac Lab を使う場合は [03](Microduck/03-isaac.md)、純正の学習器をそのまま使う場合は [08](Microduck/08-stock.md) です。S1 と Microduck の SIM は、どちらも `/sim` の名前空間を使うので、同時に動かさないでください。

どのコースでも、01 の 3 の後で、キーボードで手動操縦できます（S1 は `s1 teleop --sim --live`、Microduck は `duck teleop --sim --live`。[S1 の 01 の 6](RoboMaster-S1/01-drive.md#6キーボードで手動操縦する)、[Microduck の 01 の 6](Microduck/01-drive.md#6キーボードで手動操縦する)）。

個別の操作を試す方は、次の表から選んでください。

| 目的 | S1 | Microduck |
|---|---|---|
| PC で動きを見る | [01 の手順 1〜3](RoboMaster-S1/01-drive.md) | [01 の手順 1〜3](Microduck/01-drive.md) |
| キーボードで動かす | [01 の 6　手動操縦](RoboMaster-S1/01-drive.md#6キーボードで手動操縦する) | [01 の 6　手動操縦](Microduck/01-drive.md#6キーボードで手動操縦する) |
| C++ を書く | [文字列の配信](quickstart.md) | [口の開きの制御](quickstart.md) |
| 学習して SIM で試す | [PPO 実習](ppo.md) または [目標点サンプル](RoboMaster-S1/03-mujoco.md) | [PPO 実習](ppo.md) または [目標点サンプル](Microduck/02-mujoco.md) |
| 記録を見る | [08　MCAP](RoboMaster-S1/08-review.md) | [07　MCAP](Microduck/07-review.md) |
| 実機で動かす | [07　Wi-Fi 配布](RoboMaster-S1/07-deploy.md) | [06　SSH 配布](Microduck/06-deploy.md) |

## 用語と索引

- [用語集](glossary.md)：強化学習、SIM、通信の用語と、S1・Microduck に固有の用語
- [困ったときの索引](troubleshooting.md)：症状から、説明のある章と節を引く
- [API とリファレンスの索引](reference.md)：信号、トピック、C++ の API、コマンドの資料
- [動作環境と版の対応表](versions.md)：PC の条件、イメージのタグ、LWRCL の版

## 共通の操作

| 手順 | PDF |
|---|---|
| [初めての C++ アプリ](quickstart.md) | [PDF](../../PDF/User/quickstart.pdf) |
| [PPO の学習と SIM 評価](ppo.md) | [PDF](../../PDF/User/ppo.pdf) |
| [入出力を選んでコードを生成する](signals.md) | [PDF](../../PDF/User/signals.pdf) |
| [SIM と学習条件を設定する](config.md) | [PDF](../../PDF/User/config.pdf) |
| [通信状態と異常を調べる](diagnostics.md) | [PDF](../../PDF/User/diagnostics.pdf) |
| [用語集](glossary.md) | [PDF](../../PDF/User/glossary.pdf) |
| [困ったときの索引](troubleshooting.md) | [PDF](../../PDF/User/troubleshooting.pdf) |
| [API とリファレンスの索引](reference.md) | [PDF](../../PDF/User/reference.pdf) |
| [動作環境と版の対応表](versions.md) | [PDF](../../PDF/User/versions.pdf) |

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

00 はコース B の最初の章です。この章だけで、PC と機体の準備、PPO 学習、SIM 再生、実機カメラの確認、走行と片付けまで進められます。00 の中の 04（MuJoCo）と 05（Isaac Lab）は、学習環境に応じて一方を選びます。続けて 10 に進みます。

### S1 の各章

コース A は 01〜08 を順に読みます。09 は往復走行の例、10 はコース B の続きです。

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
| [10　認識と行動計画を 2 つのノードで動かす](RoboMaster-S1/10-ball-pair.md) | [PDF](../../PDF/User/RoboMaster-S1/10-ball-pair.pdf) |
