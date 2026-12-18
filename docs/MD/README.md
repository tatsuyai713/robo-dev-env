# ロボット開発ガイド

RoboMaster S1 と Microduck 向けに、PC でのシミュレーション、学習、C++ アプリの作成、実機への配布を扱います。初回は機体を接続せずに始められます。

## S1 でボールを追う

[セットアップから実機走行までの通し実習](User/RoboMaster-S1/00-start.md) で、鮮やかな色のボールにジンバルを向け、球の方向と見かけの大きさに応じて斜め移動や前後移動を行い、学習した色で LED を点灯するアプリを作ります。MuJoCo または Isaac Lab で 640 × 360 のカラー画像を入力する CNN を PPO で学習し、SIM で評価してから S1 用の C++ アプリを生成します。

## PC のデモや個別機能を試す

1. [開発環境の準備](../../dev-env/README.md) に従って Docker のデスクトップを起動します。[VS Code からの接続](../../dev-env/VSCode-WSL.md) も選べます。
2. [S1](User/RoboMaster-S1/01-drive.md) または [Microduck](User/Microduck/01-drive.md) の手順 1〜3 でデモを実行し、記録を再生します。
3. [C++ アプリを作る](User/quickstart.md) か、[PPO で学習する](User/ppo.md) かを選びます。初回は CPU で使える MuJoCo の例から始められます。

## 目的別の資料

| 知りたいこと | 読む場所 |
|---|---|
| 何を実行し、どこを確認するか | [ユーザーガイド](User/README.md) ・ [S1](User/RoboMaster-S1/00-start.md) ・ [Microduck](User/Microduck/00-start.md) |
| コマンドの内部処理や通信仕様 | [技術資料](Technical/README.md) ・ [機体共通 SDK](Technical/Robot-SDK.md) |
| 実機で何をどの条件で測ったか | [試験・調査記録](Research/README.md) |
| 同梱物の権利と利用条件 | [ライセンス一覧](LICENSES.md) |

SIM は仮想機体を動かす環境です。SIL は実行用の制御プログラムを SIM につないで試す工程です。MCAP にはセンサー値や指令が時刻付きで保存されます。実機の配布や起動は機種別の手順で対象と停止方法を確認してから行います。

個別 PDF は `docs/PDF/`、機種別の分冊と全体の合冊は `docs/Bundle/` にあります。
