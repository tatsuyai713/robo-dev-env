# 06　Microduck の CMake アプリ開発

名前付きプロジェクトで LWRCL の標準 Zenoh を使う場合は [Yocto 機体内で複数の C++ アプリを動かす](../../User/Microduck/06-deploy.md) を参照してください。

> **以前の形式**　この章の「名前付きプロジェクトの実行先」と 1〜5 節は、以前の SDK の CMake アプリ（`src/behavior.cpp`。今は `duck project new 名前 --cmake` でだけ作られる）の資料です。新しく作るアプリは、次の「io.yaml から作るアプリ」と [Microduck の 05 の 4 章](../../User/Microduck/05-sil.md) の手順を使います。

開発コンテナ内で新しく作る場合は [クイックスタート](../../User/quickstart.md) の `duck project new myduck` と `duck sim myduck` が使えます（io.yaml から作るアプリ）。以下の CMake アプリの節ではホストから配置先やバックエンドを指定します。SIM の ROS トピックには `/sim` が付きます。

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](05-microduck-control-workflows.md)

robotd の通信、サーボ、IMU、Zenoh 接続の仕組みは、[図解と仕様](03-robotd-internals.md) ｜ [PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf) にまとめてあります。

この章の `duck` コマンドは開発コンテナのターミナルで実行します。プロジェクトを `/robo-dev-env/dev-env/my_duck` に置くとホストの `dev-env/my_duck` に保存されます。こうしておくと、KDE とホストの両方から同じソースを編集できます。

## io.yaml から作るアプリ

`duck project new 名前 --from 学習名`（学習済みモデル）と `duck project new 名前`（モデルなし。以前の `--bridge` も受け付ける）は、S1 と同じ io.yaml の形式のアプリを作ります。この章の CMake アプリ（`src/behavior.cpp`）とは別の種類で、`project.json` の `version: 2` で見分けます。

| 項目 | io.yaml から作るアプリ |
|---|---|
| 通信 | duck_bridge のトピックだけ（`/sim/microduck/…`、機体では `/duck_機体ID/microduck/…`）。robotd のソケットは開かない。起動時に `MICRODUCK_SOCKET` と `MICRODUCK_BACKEND` を消す |
| 生成 | `node.hpp`、`policy.hpp`、`main.cpp`、`signals.cmake` は io.yaml から生成。`model.c` は onnx2c が model.onnx から生成 |
| 推論の呼び出し | 既定は `odom` の受信で呼ぶ（io.yaml の `model.trigger`。`timers:` の周期 100 ms より短い間隔の受信は間引き、50 Hz の odom の 5 回に 1 回）。odom が周期の 1.5 倍より遅れている間はタイマーが呼ぶ。`trigger: timer` で以前のタイマーだけの呼び出し。robotd SIM の MCAP（10 回ずつ）で、指令時の odom の古さは中央値 9.4 ms から 0.19 ms。robotd の周期から `move.requested` までは、どちらも 1 周期（19.8 ms）。以前のひな形のアプリはそのままビルドでき、`duck project migrate` で今のひな形にする |
| ビルド | `duck project build 名前`（既定。aarch64、LWRCL の Zenoh、`app_名前`）、`duck project build 名前 --sim`（x86_64、`simapp_名前`、ctest で `--self-test`）。`--yocto` は既定と同じ（以前の書き方） |
| SIM | `duck sim 名前 --x X --y Y --seconds S`。robotd SIM、duck_bridge、ノードを起動し MCAP に記録。`--x`、`--y` は立ち上がった後に `microduck/goal` を 10 Hz で配信し、真値で判定した `.goal.json` を残す。`--until-reached [HOLD]` は 0.25 m 以内に HOLD 秒（既定 3 秒）続いた時点で終える |
| 機体 | `duck project deploy 名前 USER@HOST`。ユーザーサービス `microduck-node-名前.service`。`After=`、`Wants=`、`PartOf=microduck-bridge.service`。duck_bridge がないか古いときは先に配る。入れ替えの前に機体の上で `--self-test` |
| 停止 | 学習済みモデルのアプリ（`--from`、`policy.hpp` あり）は、終了時に速度 0 を 1 回送る（[main.cpp](../../../../sdk/policy/duck_app/main.cpp)。偽の robotd を使った試験で SIGTERM から 1 ms）。モデルなしのアプリの生成コードは送らない。どちらも、送れなかったときは duck_bridge が 300 ms の指令切れで速度 0 を送る |

実装は [duck_project.py](../../../../sdk/tools/duck_project.py)、[duck-node-unit](../../../../sdk/tools/duck-node-unit)、[duck_app_io.py](../../../../sdk/policy/duck_app_io.py)、[ひな形](../../../../sdk/policy/duck_app) にあります。機体なしで配布を試す arm64 の代わりの環境は [duck_standin.py](../../../../sdk/tools/duck_standin.py) です。qemu の上の systemd では、名前空間のサンドボックスと journald の資格情報が使えず（status 226、243）、補助グループを持つユーザーの sd-bus が `SO_PEERGROUPS` の `ERANGE` で止まらなくなるため、[Dockerfile](../../../../dev-env/containers/MicroduckSystemdRobot.Dockerfile) でそれらを外しています。

## 名前付きプロジェクトの実行先（以前の形式の CMake アプリ）

| 操作 | 実行場所 | 転送と後処理 |
|---|---|---|
| `duck sim myoldapp --live` | PC の仮想機体 | x86_64 をビルドして一度実行。登録は残さず記録を保存 |
| `duck bench myoldapp` | ARM64 Yocto 実機 | SSH の一時ディレクトリに転送。SHA-256 を検査して起動し、終了時に撤去。以前の形式の CMake アプリだけ（io.yaml のアプリは断る） |
| `duck project deploy myoldapp` | ARM64 Yocto 実機 | ユーザーの systemd サービスとして登録。初回は有効化と起動 |
| `duck project deploy myoldapp --sim` | PC の仮想機体 | 起動設定と実行ファイルを保存し、SIM の登録プロセスを起動 |

**実機ではアプリの内容によって機体が動く場合があります。** 先に機体を固定し、周囲を空けます。標準テンプレートは速度を robotd へ送信しません。

実機の `duck bench` と常駐アプリは [duck-peer](../../../../sdk/tools/duck-peer) で `/etc/machine-id` の先頭 12 桁から `/duck_機体ID` を組み立てます。無線インターフェースとループバックで Zenoh を使います。機体の純正 robotd への接続先は `/run/robotd.sock`、開発 PC の一覧表示は `duck topic list -t` です。Wi-Fi の TCP ポートは開発 PC がアプリごとに割り当てます。[duck_peers.py](../../../../sdk/tools/duck_peers.py) が `artifacts/duck-peers` に接続先を保存します。

`project start` と `stop` はプロセス、`enable` と `disable` は自動起動設定を操作します。[実機](../../User/Microduck/06-deploy.md) と [SIM](../../User/Microduck/05-sil.md) の手順には削除と再開の例もあります。

## 1. プロジェクトを作成する

```bash
duck new my_duck
./sdk/build my_duck --target sil
duck sil duck_node --backend robotd
```

`new` は[テンプレート](../../../../samples/microduck-app)を新しいディレクトリに複製します。同じ名前のディレクトリが既にある場合は上書きしません。できたアプリは、既定では 50 Hz で 150 フレームを読み、25 フレームごとに関節数、角速度、指令値を表示します。アプリのほうから速度指令を送ることはありません。

| 対象 | 実行環境 | 出力先（dev-env/artifacts/bin/ 以下） |
|---|---|---|
| `sil`（既定） | x86_64、CTest、Zenoh＋lwrcl、MuJoCo | `yocto/x86_64/duck_node` |
| `stock` | 純正の ARM64 Linux と robotd。C++ ランタイムを静的リンク | `yocto/arm64/duck_node` |
| `yocto` | GHCR の ARM64 rootfs または互換ライブラリを導入した実機 | `lwrcl/zenoh/duck_node` |

ビルドでは、プロジェクト、イメージ、対象、通信方式ごとに CMake と Ninja のキャッシュを分けています。ただし出力名が同じだと、最後にインストールしたものが使われます。複数のアプリを並べて残しておきたいときは、各対象で `-- -DDUCK_NAME=my_duck` のように名前を指定してください。なお、CMake オプションは一度指定すると、再設定するまでキャッシュに残ります。

## 2. 制御と通信を変更して SIL で確認する

以下の `microduck/sdk/…` は相対名です。SIM の完全名には `/sim/`、名前付き Yocto アプリでは `/duck_機体ID/` が付きます。対象の完全名は `duck topic list -t` で確認してください。

```mermaid
flowchart LR
  sensors["純正 robotd / 自前ドライバー / MuJoCo"] --> body["body.cpp"]
  body --> state["State・15 関節と IMU"]
  state --> behavior["behavior.cpp"]
  state --> tx["transport.cpp"]
  tx -->|"microduck/sdk/state"| zenoh["Zenoh + lwrcl"]
  zenoh -->|"microduck/sdk/cmd_vel"| tx
  tx --> behavior
  behavior -->|DUCK_COMMANDS| body
  zenoh --> log["ROS 2 ・ MCAP ・ Lichtblick"]
```

- `src/behavior.cpp` の `control()` に、状態に応じた処理を書きます。あわせて `tests/behavior.cpp` に判定条件を追加してください。`sil` ビルドは、CTest が成功した場合にだけインストールまで進みます。
- `src/transport.cpp` は、`std_msgs/msg/String` で状態 JSON を配信し、`geometry_msgs/msg/Twist` で速度を受信します。指令が 250 ms 更新されなければ、ゼロとして扱います。アプリの MCAP は `dev-env/artifacts/*-sil-日時/` に記録されます。
- `src/local.cpp` は、純正環境で使う通信層です。純正に近い条件を PC で試すときは、`./sdk/build my_duck --target sil -- -DDUCK_MESSAGING=OFF` でビルドします。Zenoh に戻すときは ON を指定します。
- `src/body.cpp` は、純正の `/run/robotd.sock` か自前の Unix ソケットに接続します。受信処理、制御、通信はそれぞれ別のファイルに分けてあります。`DUCK_FRAMES=0` を指定すると、止めるまで連続で実行します。

アプリ名とシミュレーション方式は、Robot Control Center の **Microduck App SIL** からも選べます。KDE を起動している場合は、Lichtblick が開きます。純正デーモンを通さずに MuJoCo と ONNX へ直接つなぐ場合は、次を実行します。

```bash
duck sil duck_node --backend mujoco
```

速度指令を機体に反映させる動作を試すときは、SIL だけを `-- -DDUCK_COMMANDS=ON -DDUCK_FRAMES=0` でビルドします。実機用アプリは、純正サービスの有効化もモーターの初期化も行いません。初回は出力を無効にしたままで動作を確かめてください。

## 3. 純正ファームウェアのまま実機で動かす

```bash
target=user@192.0.2.10
./sdk/build my_duck --target stock
duck deploy duck_node "$target" --target stock
duck check duck_node "$target" --target stock
duck run duck_node "$target" --target stock
```

ユーザー名と IP は実機に合わせて書き換えます。実機側には、SSH 公開鍵認証、確認済みのホスト鍵、書き込みと実行ができるホーム、POSIX シェル、mktemp、sha256sum、robotd ソケットの利用権限が必要です。転送用のコンテナには、ホストの `~/.ssh/id_ed25519` と `~/.ssh/known_hosts` を読み取り専用で渡します。別の鍵やポートを使うときは、`MICRODUCK_KEY` と `MICRODUCK_KNOWN_HOSTS` にホスト上の絶対パスを、`MICRODUCK_PORT` に SSH ポートを指定してください。認証は非対話で行うため、鍵のパスフレーズは入力できません。

stock の deploy は、成果物が ARM64 で静的リンクされているかを検査し、転送した一時ファイルの SHA-256 が一致した場合にだけ `~/.microduck/bin/duck_node` を更新します。check は、機体上のファイルがローカルの成果物と一致するか、実行権限があるか、ソケットがあるかを検査します。run は、もう一度照合してからフォアグラウンドで起動し、標準出力と終了コードを返します。いずれも、OS や純正サービスを置き換えることはありません。

## 4. 独自の Zenoh＋lwrcl 構成を使う

```bash
./sdk/build my_duck --target yocto
./dev-env/scripts/run-dev lwrcl-yocto zenoh duck_node --self-test
duck deploy duck_node "$target" --target yocto
duck check duck_node "$target" --target yocto --backend jsonl
duck run duck_node "$target" --target yocto --backend jsonl --router tcp/192.0.2.20:7447
```

`--self-test` は、ARM64 コンテナの中で通信を初期化し、実機に接続する前に終了します。deploy の転送先は `~/.microduck/zenoh/bin/` で、対象機には [互換の Yocto ランタイム](11-lwrcl-yocto.md)が必要です。ルーターには、機体から到達できるアドレスを指定してください。開発用 Compose のルーターは、既定では外部に公開していません。

機体側の構成に合わせて、次のどれかを選びます。

- 純正サービスと連携する場合は、check と run で `--backend robotd` を指定します。
- 自前サービスと連携する場合は、`--backend jsonl --socket /run/microduck.sock` を指定します。通信の形式は[直接 MuJoCo の実装](../../../../sdk/sim/microduck/direct.py)と同じで、Unix ストリームに 1 行 1 JSON を流します。サービスは `{"method":"subscribe","params":{"hz":50}}` を受け取ったら、[関節順序](../../../../sdk/robot/microduck/robotd.py)に沿った `joints` と `imu.gyro` を送ります。指令は `{"method":"move","params":{"vx":0,"vy":0,"vyaw":0}}` の形で届き、単位は順に m/s、m/s、rad/s です。
- デバイスを直接扱う場合は、[Body](../../../../sdk/robot/microduck/body.hpp) の `read()`、`move()`、`open_body()` を実装します。`./sdk/build my_duck --target yocto -- -DDUCK_BODY_SOURCE=src/my_body.cpp` で組み込み、check と run には `--backend direct` を指定します。これはソケットの確認を省くための指定です。機種別のバスドライバーは利用者が用意します。モーターのバスを所有するプロセスは一つだけにし、指令の上限と、途絶や異常のときの停止をドライバー側でも実装してください。

## 5. 同一機体内で Native を使う

```bash
./sdk/build my_duck --target sil --backend native -- -DDUCK_NAME=duck_native
duck sil duck_native --backend mujoco --steps 50
./sdk/build my_duck --target yocto --backend native -- -DDUCK_NAME=duck_native
./dev-env/scripts/run-dev lwrcl-yocto native duck_native --self-test
duck deploy duck_native "$target" --target yocto --transport native
duck check duck_native "$target" --target yocto --transport native --backend robotd
duck run duck_native "$target" --target yocto --transport native --backend robotd
```

転送先は `~/.microduck/native/bin/` で、機体側には [Yocto Native ランタイム（/opt/native-libs）](11-lwrcl-yocto.md) が必要です。Native では `--router` を指定できません。Native でも SIL の機体状態は記録できますが、Native のアプリ内トピックは、ROS 2 の MCAP 記録や Lichtblick には直接流れません。
