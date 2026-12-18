# 06　io.yaml から作る Microduck アプリの構成

この文書では、`duck project new` で作るアプリ（io.yaml に入出力を書き、コードを生成する C++ の LWRCL アプリ）の構成、生成物、推論の呼び出し方、SIM と機体での動き方をまとめます。作り方の手順は [User 04](../../User/Microduck/04-application.md)（学習済みモデルを使うアプリ）と [User 05](../../User/Microduck/05-sil.md)（モデルを使わないアプリ）にあります。

## アプリの種類

| 作り方 | 内容 |
|---|---|
| `duck project new 名前` | モデルを使わないアプリ。自作コードで速度などを決める |
| `duck project new 名前 --from 学習名` | 学習済みモデルを含む推論アプリ（`duck project export` も同じ） |
| `duck project new 名前 --training` | 学習用プロジェクト（io.yaml、model.py、train.py）。アプリではない |

選べる信号の一覧は `duck io` で表示されます。io.yaml の書き方は [信号の選び方](../../User/signals.md) にあります。

## 構成と生成物

| 項目 | 仕様 |
|---|---|
| 置き場所 | `workspace/microduck/app/名前/` |
| 通信 | duck_bridge のトピックだけ（SIM は `/sim/microduck/…`、機体は `/duck_機体ID/microduck/…`）。robotd のソケットは開かない。起動時に `MICRODUCK_SOCKET` と `MICRODUCK_BACKEND` を消す |
| 生成 | `node.hpp`、`policy.hpp`、`main.cpp`、`signals.cmake` を io.yaml から生成（`duck project generate`。USER CODE の区画は残る）。`model.c` は onnx2c が model.onnx から生成 |
| 停止の判断 | `microduck/status` を購読し、duck_bridge が動作を止めている間（`motion_blocked`）は速度 0 を送る。推論アプリは policy.hpp が自動で従う |
| 入力の古さ | io.yaml の `model.timeout_ms`（入力ごと。`default` で既定値）より古いか未受信の入力があると推論せず、速度 0 を 1 回送る |
| 推論結果の異常 | NaN や無限大を含むと全出力を 0 にして送る |

## 推論の呼び出し

- 既定では、`model.inputs` にある最初の `odom` か `pose` の受信で `App::control()` を呼びます（io.yaml の `model.trigger`）。
- 呼び出しの間隔は `timers:` の最初の周期（学習のひな形では 100 ms）以上にします。odom は 50 Hz で届くので、5 回に 1 回程度に間引かれます。
- trigger の入力が周期の 1.5 倍より長く届かない間は、タイマーが呼びます。`model.trigger: timer` と書くとタイマーだけで呼びます。

**実測（robotd SIM）。** robotd SIM の MCAP（10 回ずつ）で、指令を出した時点の odom の古さは、タイマーだけの呼び出しの中央値 9.4 ms に対し、odom の受信で呼ぶ方式で 0.19 ms でした。robotd の周期から `move.requested` に反映されるまでは、どちらも 1 周期（19.8 ms）です。

実装は [app_io.py](../../../../sdk/policy/app_io.py)、[duck_app_io.py](../../../../sdk/policy/duck_app_io.py)、[ひな形](../../../../sdk/policy/duck_app) にあります。

## ビルドと SIM

| コマンド | 動作 |
|---|---|
| `duck project build 名前` | 機体用（aarch64、LWRCL Zenoh、`app_名前`）。`--backend native` は機体内中継つき（[共通 CLI](../Robot-SDK.md)） |
| `duck project build 名前 --sim` | SIM 用（x86_64、`simapp_名前`）。ctest で `--self-test` を実行 |
| `duck sim 名前` | robotd SIM、duck_bridge、アプリを起動して MCAP に記録。io.yaml のアプリは常に robotd SIM（MuJoCo） |
| `duck sim 名前 --x X --y Y` | 立ち上がったあと `microduck/goal` を 10 Hz で配信し、真値で判定した `.goal.json` を残す。`--seconds` の既定は目標ありで 60、なしで 10 |
| `--until-reached [HOLD]` | 目標から 0.25 m 以内に HOLD 秒（既定 3）とどまったら早めに終える |
| `duck project deploy 名前 --sim` | PC の SIM のコンテナに常駐登録する |

## 機体での動き

| 項目 | 仕様 |
|---|---|
| 配布 | `duck project deploy 名前 [USER@HOST]`。機体用にビルドし、duck_bridge がないか PC の版と違えば先に配る。転送後に SHA-256 を照合し、機体の上で `--self-test` に合格してから入れ替える |
| サービス | systemd のユーザーユニット `microduck-node-名前.service`。`After=`、`Wants=`、`PartOf=microduck-bridge.service` |
| 機体の要件 | `systemctl --user` が動くこと。起動時から動かすには linger。glibc は同梱物が要求する版以上 |
| 停止 | 推論アプリ（policy.hpp あり）は終了時に速度 0 を 1 回送る（[main.cpp](../../../../sdk/policy/duck_app/main.cpp)。偽の robotd を使った試験で SIGTERM から 1 ms）。モデルなしのアプリの生成コードは送らない。送れなかったときは duck_bridge が 300 ms の指令切れで速度 0 を送る |
| 自己監視 | 10 秒（起動直後は 15 秒）止まると終了コード 70 で終わり、2 秒後に再起動される |
| 管理 | `duck project start`、`stop`、`restart`、`status`、`logs`、`check`、`enable`、`disable`、`remove`、`installed` |

ユニットの制限（Unix ソケットの禁止など）とその限界は [04](04-robotd.md#機体上で-duck_bridge-を常駐させる) にあります。操作手順は [User 06](../../User/Microduck/06-deploy.md) と [User 09](../../User/Microduck/09-robot.md) を見てください。

実装は [duck_project.py](../../../../sdk/tools/duck_project.py)、[duck-node-unit](../../../../sdk/tools/duck-node-unit) にあります。機体なしで配布を試す arm64 の代わりの環境は [duck_standin.py](../../../../sdk/tools/duck_standin.py) です。qemu の上の systemd では、名前空間のサンドボックスと journald の資格情報が使えず（status 226、243）、補助グループを持つユーザーの sd-bus が `SO_PEERGROUPS` の `ERANGE` で止まらなくなるため、[MicroduckSystemdRobot.Dockerfile](../../../../dev-env/containers/MicroduckSystemdRobot.Dockerfile) でそれらを外しています。
