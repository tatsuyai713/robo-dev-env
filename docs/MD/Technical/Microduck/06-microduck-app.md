# 06　io.yaml から作る Microduck アプリの構成

この文書では、`duck project new` で作るアプリ（io.yaml に入出力を書き、コードを生成する C++ の LWRCL アプリ）の構成、生成物、推論の呼び出し方、SIM と機体での動き方をまとめます。作り方の手順は [User 04](../../User/Microduck/04-application.md)（学習済みモデルを使うアプリ）と [User 05](../../User/Microduck/05-sil.md)（モデルを使わないアプリ）にあります。

## アプリの種類

| 作り方 | 内容 |
|---|---|
| `duck project new 名前` | モデルを使わないアプリ。自作コードで速度などを決める |
| `duck project new 名前 --from 学習名` | 学習済みモデルを含む推論アプリ（`duck project export` も同じ） |
| `duck project new 名前 --training` | 学習用プロジェクト（io.yaml、model.py、train.py）。アプリではない |
| `duck project new 名前 --training --example goal` | 完成した目標追従のサンプル（[duck_app/examples/goal](../../../../sdk/policy/duck_app/examples/goal) の io.yaml、model.py、train.py、training.json）から始める学習用プロジェクト |
| `duck project new 名前 --training --algorithm ppo\|sac\|bc` | 目標追従を Isaac Lab または MuJoCo で学習するサンプル（課題は task.py、報酬は reward.py）。`--example goal` とは併用できない。`bc` は教師データ `demonstrations.npz` をプロジェクトに置いてから学習する |
| `--model compact\|wide` | `--algorithm` と一緒に使い、目標追従モデルのひな形を選ぶ。既定は `compact` |
| `duck project new 名前 --cmake` | 以前の SDK の CMake アプリ（`src/behavior.cpp`）。io.yaml、`generate`、duck_bridge は使わず、ほかのオプションとは併用できない |

選べる信号の一覧は `duck io` で表示されます。io.yaml の書き方は [信号の選び方](../../User/signals.md) にあります。

## 構成と生成物

| 項目 | 仕様 |
|---|---|
| 置き場所 | `workspace/microduck/app/名前/` |
| 通信 | duck_bridge のトピックだけ（SIM は `/sim/microduck/…`、機体は `/duck_機体ID/microduck/…`）。robotd のソケットは開かない（生成コードはソケットのクライアントをリンクしない）。機体では起動スクリプト（[duck-node-unit](../../../../sdk/tools/duck-node-unit) が書く `bin/run`）が `MICRODUCK_SOCKET`、`MICRODUCK_BACKEND`、`ROBOTD_SOCKET` を消す。SIM の常駐アプリ（[duck_sim_units.py](../../../../sdk/tools/duck_sim_units.py)）ではこれらの変数は設定されたままで、消すのは機体だけ |
| 生成 | `node.hpp`、`policy.hpp`、`main.cpp`、`signals.cmake` を io.yaml から生成（`duck project generate`。USER CODE の区画は残る）。`model.c` は onnx2c が model.onnx から生成 |
| 停止の判断 | `microduck/status` を購読し、duck_bridge が動作を止めている間（`motion_blocked`）は速度 0 を送る。推論アプリは policy.hpp が自動で従う。理由は生成された `node.hpp` の `bridge_blocked()` で読め、止めていなければ空の文字列を返す。最後の `microduck/status` から 1 秒（1000 ms）を過ぎると、最後の値に関係なく空を返す（[app_io.py](../../../../sdk/policy/app_io.py)）。つまり status が途絶えるとアプリ側では「止められていない」と見なして推論を再開するので、その間の安全は duck_bridge と robotd の側の規則（300 ms の指令切れで速度 0 など）に任される |
| 入力の古さ | io.yaml の `model.timeout_ms`（入力ごと。`default` で既定値）より古いか未受信の入力があると推論せず、速度 0 を 1 回送る |
| 推論結果の異常 | NaN や無限大を含むと全出力を 0 にして送る |

## 推論の呼び出し

- 既定では、`model.inputs` にある最初の `odom` か `pose` の受信で `App::control()` を呼びます（io.yaml の `model.trigger`）。
- 呼び出しの間隔は `timers:` の最初の周期（学習のひな形では 100 ms）以上にします。odom は 50 Hz で届くので、5 回に 1 回程度に間引かれます。
- trigger の入力が周期の 1.5 倍より長く届かない間は、タイマーが呼びます。`model.trigger: timer` と書くとタイマーだけで呼びます。

**実測（robotd SIM、目安）。** 1 台の PC（RTX A2000 8 GB のノート PC）で 2026-12-19 に測った値で、ほかの PC での値は保証しません。同じアプリを呼び出し方ごとに 10 回ずつ robotd SIM で動かし、MCAP から、指令を出した時点の odom の古さを求めました。

| 呼び出し方 | 指令を出した時点の odom の古さ（中央値） |
|---|---|
| タイマーだけ（`model.trigger: timer`） | 9.4 ms（1 回ごとの中央値は 7.4〜11.3 ms） |
| odom の受信（既定） | 0.19 ms（1 回ごとの中央値は 0.09〜0.47 ms） |

robotd は届いた指令を次の 20 ms の周期で読むので、odom の元になった robotd の周期から `move.requested` に反映されるまでは、どちらの呼び出し方でも 1 周期（中央値 19.8 ms）です。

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
| `duck project migrate 名前 [--dry-run] [--replace]` | io.yaml から作ったアプリの CMakeLists.txt と生成ノードを今のひな形に合わせる（USER CODE は残る）。`--dry-run` は差分の表示だけ。CMakeLists.txt が編集されていて自動で直せないときは、`--replace` で今のファイルを `.bak` に残して置き換える。ビルド時に以前のひな形だと分かると、このコマンドを案内するメモが出る |

`duck sim`（`--target sil`）と既定の機体用ビルド（`--target yocto --backend zenoh`）は、どちらもサブモジュールの LWRCL をコンパイルします。`--backend native` の機体用ビルドはビルド済みの Yocto Native SDK（`wrynose-642286e`、サブモジュールと同じコミット）を使います。どれも同じ rclcpp 互換の API を使えます（[LWRCL の rclcpp 互換の範囲](../Environment/21-lwrcl-rclcpp.md#どのビルドで使えるか)）。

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

## 機体の代わりの環境で確かめたこと（User 09 の配布手順）

実機の代わりに、PC の上に次の環境を作って、配布から停止までを確かめました（`python3 sdk/tools/duck_standin.py up`、目標の配信と記録は `python3 sdk/tools/duck_standin.py goal X Y 秒`）。

| 部分 | 中身 |
|---|---|
| 機体のボード | arm64 の Debian 13 と systemd を qemu で動かすコンテナ。ユーザー `microduck` に linger、SSH は鍵だけ |
| robotd | x86_64 の robotd と、その機体シミュレーター（MuJoCo）。ソケット `/run/robotd.sock` をボードと共有 |
| ネットワーク | 3 つのコンテナが 1 つのネットワークを共有し、PC から SSH と Zenoh でつなぐ |

| 確かめたこと | 結果 |
|---|---|
| `duck project deploy goalapp microduck@ボード` | duck_bridge のない機体に duck_bridge を自動でインストールし、アプリを登録した。両方のサービスが active、enabled で、アプリは duck_bridge の後に並んだ |
| 機体の上の自己試験 | 16 組の入力で最大差 1.2e-07、0.13 秒で合格 |
| 目標 (1.6, −0.4) m を PC から配信、60 秒 | 真値で (0.79, 0.40) から (1.69, −0.45) まで歩き、目標まで 0.108 m で止まった。0.25 m 以内に入ったのは配信開始の約 10 秒後。胴体の高さは最低 0.113 m で転倒なし。`/duck_機体ID/` 以下を MCAP に記録 |
| 別の回に、目標 (1.0, 0.5) m を 45 秒 | (0.00, 0.00) から (0.79, 0.39) まで歩き、目標まで 0.238 m で止まった。0.25 m 以内に入ったのは配信開始の約 8 秒後で、転倒なし。robotd SIM で同じアプリを動かしたとき（0.226 m）とほぼ同じ位置 |
| 目標 (1.0, 0.5) m を 40 秒 | odom で目標から 1.24 m の位置から歩き、最初の指令の 6.6 秒後に 0.25 m 以内に入り、0.14 m で止まった。転倒なし |
| ボードと同じネットワークの別のコンテナ（PC の代わり）から `cmd_vel` と `cmd_enable` を配信 | 既定では robotd に 1 件も届かず、状態（status、odom）は受け取れた。`--remote-commands` で配り直すと届いた。どちらの設定でも、ボードの上のアプリは歩かせることができた |
| duck_bridge の自己診断を 100 回 | 止まった回数 0 |

この環境で確かめていないことは次のとおりです。実機のボード、実機の robotd とその udev とグループの設定、実機の IMU とモータ、Wi-Fi での遅れ。代わりの環境は qemu で arm64 を動かすので、systemd の一部のサンドボックスと、補助グループを持つユーザーの D-Bus 接続を外してあります。持ち上げと転倒は、この環境の機体シミュレーターでは起こせないので、偽の robotd で確かめました。
