# 06　Microduck の C++ アプリ開発

[クイックスタート](../../User/quickstart.md) の設定後、開発コンテナで作業します。ソースは `workspace/microduck/app/名前/` にあり、ホストからも編集できます。

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](05-microduck-control-workflows.md)

robotd の通信、サーボ、IMU、Zenoh 接続の仕組みは、[図解と仕様](03-robotd-internals.md) ｜ [PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf) にまとめてあります。

## io.yaml から作るアプリ

`duck project new 名前 --from 学習名` は学習済みモデルを含むアプリ、`duck project new 名前` はモデルを使わないアプリを作ります。どちらも `io.yaml` に入出力と周期を定義します。

| 項目 | io.yaml から作るアプリ |
|---|---|
| 通信 | duck_bridge のトピックだけ（`/sim/microduck/…`、機体では `/duck_機体ID/microduck/…`）。robotd のソケットは開かない。起動時に `MICRODUCK_SOCKET` と `MICRODUCK_BACKEND` を消す |
| 生成 | `node.hpp`、`policy.hpp`、`main.cpp`、`signals.cmake` は io.yaml から生成。`model.c` は onnx2c が model.onnx から生成 |
| 推論の呼び出し | 既定は `odom` の受信で呼ぶ（io.yaml の `model.trigger`。`timers:` の周期 100 ms より短い間隔の受信は間引き、50 Hz の odom の 5 回に 1 回）。odom が周期の 1.5 倍より遅れている間はタイマーが呼ぶ。`trigger: timer` でタイマーだけの呼び出し。robotd SIM の MCAP（10 回ずつ）で、指令時の odom の古さは中央値 9.4 ms から 0.19 ms。robotd の周期から `move.requested` までは、どちらも 1 周期（19.8 ms） |
| ビルド | `duck project build 名前`（既定。aarch64、LWRCL の Zenoh、`app_名前`）、`duck project build 名前 --sim`（x86_64、`simapp_名前`、ctest で `--self-test`） |
| SIM | `duck sim 名前 --x X --y Y --seconds S`。robotd SIM、duck_bridge、ノードを起動し MCAP に記録。`--x`、`--y` は立ち上がった後に `microduck/goal` を 10 Hz で配信し、真値で判定した `.goal.json` を残す。`--until-reached [HOLD]` は 0.25 m 以内に HOLD 秒（既定 3 秒）続いた時点で終える |
| 機体 | `duck project deploy 名前 USER@HOST`。ユーザーサービス `microduck-node-名前.service`。`After=`、`Wants=`、`PartOf=microduck-bridge.service`。duck_bridge がないか古いときは先に配る。入れ替えの前に機体の上で `--self-test` |
| 停止 | 学習済みモデルのアプリ（`--from`、`policy.hpp` あり）は、終了時に速度 0 を 1 回送る（[main.cpp](../../../../sdk/policy/duck_app/main.cpp)。偽の robotd を使った試験で SIGTERM から 1 ms）。モデルなしのアプリの生成コードは送らない。どちらも、送れなかったときは duck_bridge が 300 ms の指令切れで速度 0 を送る |

実装は [duck_project.py](../../../../sdk/tools/duck_project.py)、[duck-node-unit](../../../../sdk/tools/duck-node-unit)、[duck_app_io.py](../../../../sdk/policy/duck_app_io.py)、[ひな形](../../../../sdk/policy/duck_app) にあります。機体なしで配布を試す arm64 の代わりの環境は [duck_standin.py](../../../../sdk/tools/duck_standin.py) です。qemu の上の systemd では、名前空間のサンドボックスと journald の資格情報が使えず（status 226、243）、補助グループを持つユーザーの sd-bus が `SO_PEERGROUPS` の `ERANGE` で止まらなくなるため、[Dockerfile](../../../../dev-env/containers/MicroduckSystemdRobot.Dockerfile) でそれらを外しています。

## 学習済みアプリを検証する

[MuJoCo](../../User/Microduck/02-mujoco.md) または [Isaac Lab](../../User/Microduck/03-isaac.md) で学習を終えたら、[推論アプリの生成](../../User/Microduck/04-application.md) で ONNX と C の出力を照合します。次に [robotd SIM](../../User/Microduck/05-sil.md) で目標点に対する歩行を記録します。物理エンジン間の比較には [Isaac と強化学習](../Isaac-PPO.md) を参照してください。

## 一時実行と起動登録

機体への配布と、一時実行・サービスの使い分けは [実機への配布と観測](../../User/Microduck/06-deploy.md) にあります。初回のサービス登録でアプリが起動するため、機体が動ける状態を確認してから実行します。`duck project check 名前` で配置を検査し、`duck project status 名前` と `duck project logs 名前` で状態とログを確認します。
