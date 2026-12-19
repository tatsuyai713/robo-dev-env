# 04　robotd SIM・実機観測・duck_bridge 常駐の構成

この文書では、PC で純正 robotd を動かす robotd SIM と `duck sim` のプロセス構成、SIM と機体の違い、SSH 転送による実機の読み取り、機体に常駐させる duck_bridge とアプリのユニットとつながり、記録の中身と検査ツールを説明します。通信仕様と安全規則は [03](03-robotd-internals.md) にあります。初めて動かす手順は [User 01](../../User/Microduck/01-drive.md)、機体への配布は [User 06](../../User/Microduck/06-deploy.md) を見てください。

## 構成

robotd SIM、実機の読み取り、機体上の常駐は、同じ duck_bridge のソースを使います。違うのは、duck_bridge がどの robotd のソケットにつながるかと、指令を扱うかどうかです。

```mermaid
flowchart TD
  subgraph SIL["robotd コンテナ（SIM のみ）"]
    Body["MuJoCo body_server"] <-->|"TCP 127.0.0.1:7801"| D["robotd --sim"]
  end
  subgraph Session["robotd コンテナの robotd_session.py（SIM と実機の読み取り）"]
    S["セッションのノード"]
    Record["ros2 bag record · MCAP"]
  end
  Body -->|"位置の真値（TCP 7801 の read）"| S
  S -->|"microduck/ground_truth、clock（SIM のみ）"| Z
  D -->|"robot.state"| B["duck_bridge → Zenoh"]
  R["実機の robotd"] -->|"Unix ソケットを SSH 転送"| B
  B --> Z["Zenoh ルーター（router サービス）"]
  Z --> F["foxglove_bridge"]
  F -->|"gateway 経由の WSS"| L["Lichtblick"]
  Z --> Record
  Record -->|"results/recordings/"| N["MCAP Navigator"]
```

位置の真値は、記録に直接書かれるのではありません。[robotd_session.py](../../../../sdk/tools/robotd_session.py) が body_server に TCP で問い合わせ、`microduck/ground_truth` トピックとして配信したものを、同じセッションが起動した `ros2 bag record` が他のトピックと一緒に MCAP に記録します。

| 構成 | 起動する入口 | duck_bridge の動作 | 名前空間 |
|---|---|---|---|
| robotd SIM | `duck demo`、`duck sim`、`duck stock sim`、`./dev-env/scripts/run-dev robotd` | robotd コンテナ内。指令を扱う | `/sim` |
| 実機の読み取り | `./dev-env/scripts/run-dev robotd-live SOCKET` | PC 上で `--observe`。指令を扱わない | なし |
| 機体上の常駐 | `duck bridge deploy`、`duck project deploy` | 機体の systemd ユーザーサービス | `/duck_機体ID` |

`dev-env/artifacts/.microduck.lock` の排他ロック（`flock` の非ブロッキング取得）を取るのは、[robotd_session.py](../../../../sdk/tools/robotd_session.py)（`duck demo`、`duck sim`、SIM の常駐用コンテナ、`run-dev robotd`、`run-dev robotd-live`）、SDK SIL（[sil.py](../../../../sdk/sim/microduck/sil.py) と `run-microduck`）、`isaac run-microduck` の 3 種類です。このどれかが動いている間は、ほかの 2 つは「ほかの Microduck の SIM か記録…が動いています」と表示してすぐに終わります。`duck record` と `duck live` はこのロックを取らず、SIM が動いているかどうかの判定に読むだけです。ロックはこのワークスペースの `dev-env/artifacts` にあるファイルなので、別のチェックアウトや、このファイルを共有しないコンテナで動く SIM とは排他になりません。

## robotd SIM の実行仕様

[robotd コンテナ](../../../../dev-env/containers/Robotd.Dockerfile) は、[固定した公式ソース](../../../../dev-env/config/sources.lock) から `robotd` と `robotctl` をビルドし、[SHA-256 を固定したポリシー](../../../../dev-env/config/robotd-policies.lock) を使います。[robotd.py](../../../../sdk/sim/microduck/robotd.py) が公式の `body_server` と `robotd --sim 127.0.0.1:7801` を起動し、[robotd_session.py](../../../../sdk/tools/robotd_session.py) が duck_bridge、表示用メッシュ、SIM 時刻、真値、MCAP の記録をまとめて管理します。walk スロットの既定は同梱の `velstand.onnx` です（[config/robotd.toml](../../../../dev-env/config/robotd.toml)）。

| `run-dev robotd` の引数 | 意味 |
|---|---|
| `--steps N` | 受信する状態通知の件数。既定 0 は停止するまで。50 Hz で 800 件は約 16 秒 |
| `--vx V` | 前後速度の指令（−0.2〜0.2 m/s、既定 0）。最初の 7 秒はゼロ、そのあとは状態 5 件ごと（100 ms ごと）に `microduck/cmd_vel` を送る |
| `--program NAME` | `sdk/build yocto` でビルドした x86_64 のプログラムを一緒に動かす |
| 環境変数 `ROBOTD_PARAMS` | robotd.toml を置き換える（`duck stock sim` が使う） |
| 環境変数 `ROBOTD_NO_VIEW=1` | Lichtblick を開かない |

`duck demo` は `./dev-env/scripts/run-dev robotd --vx 0.2 --steps 800` と同じです。デスクトップが起動していれば、ビューアーを開いて IMU の購読を最大 25 秒待ちます。`./dev-env/scripts/run-dev stop` は収録を終えて関連サービスを止めます。転倒検出などは純正制御が担います。

[純正実機の構成](02-microduck-internals.md) のうち、OS のブート、実 UART、BLE、音声、持ち上げ検出モデル、カメラ、ToF は robotd SIM の検証対象外です。

## duck sim のプロセス構成

io.yaml のアプリの `duck sim 名前` は、[duck_project.py](../../../../sdk/tools/duck_project.py) の `sim()` がアプリを SIM 用（`simapp_名前`、x86_64、`sdk/build --target sil`）にビルドし、ctest で `--self-test` を実行してから、`./dev-env/scripts/run-dev robotd --program simapp_名前 --steps 秒数×50`（目標があれば `--goal X Y`、`--until-reached HOLD`）を起動します。run-dev は x86_64 の duck_bridge が古ければビルドし直し、Zenoh の router サービスを起動してから、`robotd` サービスのコンテナ `robot-dev-robotd-session` で [robotd_session.py](../../../../sdk/tools/robotd_session.py) を動かします。

```mermaid
flowchart TD
  CLI["duck sim 名前"] -->|"run-dev robotd --program"| S
  subgraph C["コンテナ robot-dev-robotd-session"]
    S["robotd_session.py ・ /sim/microduck_robotd"]
    Body["body_server ・ MuJoCo"]
    D["robotd --sim"]
    B["duck_bridge ・ x86_64"]
    A["simapp_名前 ・ 一時フォルダの写し"]
    Rec["ros2 bag record"]
  end
  D <-->|"TCP 127.0.0.1:7801"| Body
  B <-->|"JSON-RPC ・ 一時フォルダの robotd.sock"| D
  Body -->|"真値 read"| S
  A <-->|"/sim/microduck/…"| Z["Zenoh router ・ router:7447"]
  B <-->|"/sim/microduck/…"| Z
  S -->|"/sim/clock、ground_truth、goal"| Z
  Z --> Rec
  Rec -->|"recordings/robotd-sil-日時"| M["MCAP と .goal.json"]
```

図のプロセスはすべて robotd_session.py の子プロセスで、起動順は次のとおりです。

1. `.microduck.lock` を取る（取れなければすぐ終わる）。
2. duck_bridge を起動する（`MICRODUCK_SOCKET` は一時フォルダの `robotd.sock`、`DUCK_NAMESPACE=/sim`）。robotd より先に配信者を作り、最初のフレームから記録できるようにする。
3. `ros2 bag record` を起動し、全トピックを購読するまで最大 25 秒待つ。`--live` なら Lichtblick の購読も最大 25 秒待つ。
4. body_server（着座の姿勢から）と `robotd --sim 127.0.0.1:7801` を起動し、duck_bridge が最初の `robot.state` を配信するまで最大 15 秒待ってから、robotd_session が `robot.enable` を送る。
5. アプリの実行ファイルを一時フォルダに写して起動する（`DUCK_NAMESPACE=/sim`、`DUCK_PROJECT_NODE=app_名前`、Zenoh の優先度の警告を抑える `RUST_LOG`）。ビルドや常駐登録が実行ファイルを入れ替えても、動いている試験には影響しない。
6. 50 Hz で `/sim/clock`（MuJoCo の経過時間）、`/sim/microduck/ground_truth`（body_server の真値）、表示用メッシュを配信する。`--x`、`--y` があれば、胴体の高さが 0.095 m 以上になってから `/sim/microduck/goal` を 10 Hz で配信し、真値で判定する。

試験は、`--steps` に達したとき、`--until-reached` の条件を満たしたとき、アプリが終わったとき（終了コードが 0 でなければ失敗）、Ctrl+C か `docker stop` のときに終わり、どの場合も MCAP を閉じてから場所を出力します。duck_bridge か記録が途中で終わると失敗です。端末の表示は [duck_sim_output.py](../../../../sdk/tools/duck_sim_output.py) が絞り、全部の出力は `workspace/microduck/results/sessions/名前/sim-日時.log` に残ります。

### SIM の常駐アプリ

`duck project deploy 名前 --sim` で登録したアプリは、常駐用コンテナ `robot-dev-duck-managed`（`run-dev robotd --managed`）で動きます。

| 項目 | `duck sim`（単発） | SIM の常駐アプリ |
|---|---|---|
| コンテナ | `robot-dev-robotd-session`（終われば消える） | `robot-dev-duck-managed` |
| duck_bridge | robotd_session.py の子プロセス | duck_bridge.py の SIM 用サービス。`duck bridge stop --sim` などで操作できる |
| アプリ | robotd_session.py の子プロセス（1 つ） | [duck_sim_units.py](../../../../sdk/tools/duck_sim_units.py) が S1 と同じ単位管理（s1_project_device）で起動する子プロセス。登録は `dev-env/artifacts/duck-sim-services/` |
| 記録 | MCAP を必ず作る | `duck record --sim` を使ったときだけ |
| 終わり方 | 秒数、目標、アプリの終了、Ctrl+C | 最後の常駐アプリが止まり、`duck bridge start --sim` で自分で起動した duck_bridge もなければ、コンテナを止める |

どちらの robotd_session.py も `.microduck.lock` を持ち続けるので、単発の `duck sim` と常駐用コンテナは同時に動きません。

### SIM と機体の違い

同じソースから作ったアプリと duck_bridge を使いますが、次の点が違います。機体の列は配布の仕組み（コード）から分かることで、実機では動かしていません。機体の代わりの環境で確かめた範囲は [06](06-microduck-app.md#機体の代わりの環境で確かめたことuser-09-の配布手順) にあります。

| 項目 | SIM（robotd SIM） | 機体 |
|---|---|---|
| robotd | [固定した公式ソース](../../../../dev-env/config/sources.lock) からビルドした `robotd --sim`。サーボとセンサーは MuJoCo の body_server | 出荷機の純正 robotd。版は機体ごとに未確認 |
| 有効化（`robot.enable`） | robotd_session.py が起動時に送る | duck_bridge は送らない。純正の操作か `microduck/cmd_enable` で有効にする |
| アプリの実行ファイル | `simapp_名前`（x86_64、`sil` ターゲット） | `app_名前`（aarch64、`yocto --backend zenoh`）と同梱ライブラリ |
| LWRCL | サブモジュール `dev-env/vendor/lwrcl` のソースからビルド | 同じくサブモジュールのソース（`yocto/zenoh`）。`--backend native` だけは作成済みの Yocto Native SDK を使う（[build-project](../../../../sdk/tools/build-project)） |
| 起動と監視 | robotd_session.py または duck_sim_units.py の子プロセス | systemd のユーザーユニット（`Restart=on-failure`、`PartOf=`） |
| サンドボックス | なし。robotd のソケットの変数も残る | Unix ソケットの禁止、`NoNewPrivileges` など（上の表）。ソケットの変数を消す |
| Zenoh のつながり | 全プロセスが peer として router サービス（`router:7447`）に接続（[zenoh-session.json5](../../../../dev-env/config/zenoh-session.json5)。同じコンテナの中では `lo` の探索で直接つながることもある） | 機体の中は `127.0.0.1:7449`、PC とは `wl` の IPv4:DUCK_PORT の直接 TCP |
| 名前空間 | `/sim` | `/duck_` と machine-id の先頭 12 桁 |
| PC からの指令 | 受け付ける | 既定は捨てる（ACL）。`--remote-commands` で受け付ける |
| 真値と時刻 | `/sim/microduck/ground_truth`、`/sim/clock` | なし |
| 持ち上げと転倒 | 持ち上げ検出モデル（`pickup_detector.onnx`）がなく、持ち上げは起こせない。MuJoCo の中で倒れることはあり、`duck sim` の目標試験は真値の胴体の高さ（0.07 m 未満）で転倒を判定する | 純正の検出に従い、duck_bridge が `picked_up`、`fallen`、`limp` で転送を止める |
| オドメトリ | 歩くと真値より約 1.1 倍長く読む | 未測定 |
| カメラ、ToF、音声、BLE | なし | 純正 OS のサービス。この SDK は使わない |

## 実機の読み取り（SSH 転送）

機体に何も入れずに状態を見る方法です。User の章にはない上級者向けの操作なので、ここに操作の参照として載せます。前提として、機体で `robotd` が稼働し、SSH ユーザーが `/run/robotd.sock` に接続できる必要があります。機体側の sshd が StreamLocal 転送を許可していない場合は使えません。`user@robot-host` は実際の接続先に変えます。

```bash
mkdir -p -m 700 "$XDG_RUNTIME_DIR/microduck"
ssh -N -o ExitOnForwardFailure=yes -o StreamLocalBindUnlink=yes \
  -L "$XDG_RUNTIME_DIR/microduck/robotd.sock:/run/robotd.sock" user@robot-host
```

転送を維持したまま、ホストの別の端末でリポジトリ直下から実行します。

```bash
./dev-env/scripts/run-dev robotd-live "$XDG_RUNTIME_DIR/microduck/robotd.sock"
```

- PC 上の duck_bridge は `--observe` で動き、`hello`、`robot.subscribe`、1 Hz の `robot.health` と `robot.mode` だけを送ります。指令トピックを作らず、終了時の速度 0 も送りません。
- ソケットを読み取り専用でマウントしても、それだけでは RPC は制限されません。信頼できる接続先とコンテナだけを使ってください。
- 通信が切れると duck_bridge は再接続を続け、転送を復旧すれば配信が再開します。
- 記録は `workspace/microduck/results/recordings/robotd-hardware-日時/` に保存されます。

## 機体上で duck_bridge を常駐させる

`duck bridge deploy` は duck_bridge を aarch64 用にビルドし、実行に必要なライブラリ（LWRCL のメッセージ型、zenoh-c、libstdc++）を同梱して機体に送ります。起動スクリプト `bin/run` が同梱のライブラリを `LD_LIBRARY_PATH` の先頭に置くので、OS のイメージが違っても同じバイナリとライブラリを使う設計です。glibc とローダーは機体のものを使うので、機体の glibc は同梱物が要求する版（現在のビルドでは 2.38）以上が必要です。この配布を動かしたのは機体の代わりの環境だけです（下の「工場用 Yocto イメージへの配布は確かめていない」）。

### 機体の上のプロセスとつながり

```mermaid
flowchart TD
  subgraph Robot["機体（SSH ユーザーの systemd --user）"]
    Robotd["robotd（純正）"]
    Bridge["duck_bridge ・ microduck-bridge.service"]
    App["app_名前 ・ microduck-node-名前.service"]
  end
  PC["開発 PC（duck live、duck record、ros2）"]
  Bridge <-->|"JSON-RPC ・ /run/robotd.sock"| Robotd
  App <-->|"Zenoh ・ tcp/127.0.0.1:7449 ・ lo"| Bridge
  PC <-->|"Zenoh ・ wl の IPv4:DUCK_PORT"| Bridge
  PC <-->|"Zenoh ・ wl の IPv4:DUCK_PORT"| App
```

| 項目 | duck_bridge（`DUCK_PEER_ROLE=bridge`） | アプリ（`DUCK_PEER_ROLE=node`） |
|---|---|---|
| 待ち受け | `tcp/127.0.0.1:7449` と、`wl` で始まるインターフェースの IPv4 ごとに `tcp/アドレス:DUCK_PORT` | `tcp/127.0.0.1:0`（空きポート）と、`wl` の IPv4 ごとに `tcp/アドレス:DUCK_PORT` |
| 相手の見つけ方 | マルチキャスト探索あり（`lo` と `wl` の IPv4 だけ） | マルチキャスト探索なし。`tcp/127.0.0.1:7449` に接続し、切れてもつなぎ直す |
| robotd のソケット | `MICRODUCK_SOCKET=/run/robotd.sock` | 変数を消し、ユニットで Unix ソケットを禁止 |
| 名前空間 | `/duck_` と `/etc/machine-id` の先頭 12 桁 | 同じ |

- `DUCK_PORT` は PC の [duck_peers.py](../../../../sdk/tools/duck_peers.py) が配布ごとに 20000〜29999 から選び、ユニットの `Environment=` に書きます。PC は保存したこの住所（`tcp/機体の IP:DUCK_PORT`）に TCP で直接つなぐので、Docker の NAT を越えないマルチキャストに頼りません。
- アプリが 7449 に直接つなぐのは、アクセス制御（ACL）のためです。[duck-peer](../../../../sdk/tools/duck-peer) は機体の全プロセスに同じ Zenoh の ACL を与え、指令のキー（`cmd_vel`、`sdk/cmd_vel`、`cmd_enable`、`cmd_skill`、`cmd_head`、`cmd_mouth`）への put と delete を、`lo` 以外のリンクから届いたときに捨てます。探索でつなぐと、アプリがブリッジの Wi-Fi 側の住所を選び、機体の中のリンクでも捨てられることがあります。PC から届く状態の購読や、アプリの入力（`microduck/goal` など）は ACL の対象外です。仕組みと限界は [03 の 08 節](03-robotd-internals.md#08指令の受け付け先と通信の保護) にあります。
- `ip` コマンドのない OS では、待ち受けは `lo` だけになり、PC から機体の配信を受け取れません（機体の中のアプリと duck_bridge は動きます）。
- Zenoh の共有メモリは、ロックできるメモリが 16 MiB 以上で `/dev/shm` に書けるときだけ使います。共有メモリは同じ UID の中だけで使えるので、duck_bridge とアプリは同じユーザーで動かします。
- ユニットの依存は、アプリが `After=`、`Wants=`、`PartOf=microduck-bridge.service` です。duck_bridge を止めるとアプリも止まり、アプリを start すると duck_bridge も起動します。`duck bridge start` と `restart` は、自動起動が有効なアプリも起動します。

### duck_bridge の入れ替えとアプリの停止

[duck-bridge-unit](../../../../sdk/tools/duck-bridge-unit) の deploy は、検査に合格したあと `systemctl --user disable --now microduck-bridge.service` で duck_bridge を止め、自動起動を無効にしてから版を入れ替えます。アプリは `PartOf=` で一緒に止まり、入れ替えた後も起動しません。`duck project deploy` は、機体の duck_bridge の `SHA256SUMS`（と `--remote-commands` の有無）が PC の配布物と違うと、アプリより先にこの deploy を実行します。そのため、1 つのアプリを配っただけでも、同じ機体で動いていたほかのアプリが止まることがあります。起動し直すには `duck project start 名前` か `duck bridge start` を使います。アプリ自身の deploy（[duck-node-unit](../../../../sdk/tools/duck-node-unit)）も、そのアプリだけを `disable --now` で止めてから入れ替え、停止状態で残します。

### 工場用 Yocto イメージへの配布は確かめていない

配布と起動を試したのは、qemu で動かす arm64 の Debian 13 の機体の代わりの環境だけです（[06](06-microduck-app.md#機体の代わりの環境で確かめたことuser-09-の配布手順)、[duck_standin.py](../../../../sdk/tools/duck_standin.py)）。実機の Microduck では動かしていません。[02](02-microduck-internals.md#os-とボード) のとおり工場用イメージは Yocto で作られていますが、出荷機の OS に次の前提がそろっているかは確かめていません。「純正 Debian 13」のイメージがあるかどうかも確かめていません。

| 前提 | 確かめる場所 | そろわないとき |
|---|---|---|
| `uname -m` が aarch64 | duck-bridge-unit、duck-node-unit | 「Expected aarch64」で止まる |
| SSH ユーザーの systemd ユーザーマネージャーが動いている | 両方の最初の `systemctl --user show-environment` | 「A running systemd user manager is required.」で止まる |
| SSH ユーザーが `/run/robotd.sock` を読み書きできる | duck-bridge-unit の `require_socket` | `usermod -aG` の例を出して止まる |
| glibc が同梱物の要求（2.38）以上 | 両方の `getconf GNU_LIBC_VERSION` | 「needs glibc …」で止まる |
| `/etc/machine-id` に 16 進の ID | duck-peer | 起動時に「Missing valid /etc/machine-id」で終わる |
| `sh`、`tar`、`sha256sum`、`mktemp`、`readlink -f`、`awk`、`journalctl` | 両方のスクリプト | 検査なし。コマンドのエラーで止まる |
| `ip` コマンド | duck-peer | 待ち受けが `lo` だけになり、PC から見えない |
| 機体の起動時から動かす linger | 検査なし | ログインしている間だけ動く |

| 項目 | 仕様 |
|---|---|
| サービス | systemd のユーザーユニット `microduck-bridge.service` |
| 配置の検査 | 転送後に SHA-256 を照合し、機体の上で `--self-test` に合格してから入れ替える |
| 権限 | SSH ユーザーが `/run/robotd.sock` を開けない場合、`usermod -aG` の例を出して止まる |
| 起動時の自動起動 | deploy は linger を確かめない。機体の起動時から動かすには、機体で `sudo loginctl enable-linger ユーザー名` を実行しておく。deploy は新規・更新とも停止状態で、自動起動を無効にして登録する |
| 指令の受け付け先 | 既定は機体の上のプロセスだけ。`--remote-commands` でネットワークにも開く（[03 の 08 節](03-robotd-internals.md#指令を受け付ける相手信頼モデル)） |
| 操作 | `duck bridge 操作 [USER@HOST]`。操作は deploy、start、stop、restart、status、logs（`-n` で 1〜500 行）、remove |

`duck project deploy` で入れる io.yaml のアプリ（`microduck-node-名前.service`）は、duck_bridge のトピックだけを使います。

- 起動スクリプトが robotd のソケットの環境変数を消し、ソケットのクライアントもリンクしません。ユニットは `RestrictAddressFamilies=AF_INET AF_INET6 AF_NETLINK` で Unix ソケットを禁止し、`NoNewPrivileges`、`LockPersonality`、`RestrictRealtime` も付けます。Native の配布物（`lib/onboard_relay` を含む）は Unix データグラムを使うので、`AF_UNIX` を許可したうえで `/run/robotd.sock` を見えなくします。
- 実機のボードではなく PC 上で、Debian 13（systemd 257）のユーザーユニットで Unix ソケットの作成が拒否され（errno 97）IPv4 の接続は通ること、systemd 255 のユーザーユニットでこの設定の生成アプリが Zenoh で duck_bridge とつながり robotd SIM の機体を歩かせることを確かめました。どのホストやコンテナで試したかの記録は、このリポジトリにはありません。qemu で動かす機体の代わりの環境では、この制限を外しています（qemu-user は seccomp を扱えないため）。
- アプリは SSH ユーザーと同じユーザーで動くので、これは誤った使い方を防ぐ約束で、境界ではありません。同じユーザーで別のプログラムを動かせば robotd のソケットに接続できます。境界にするには、`robot` グループに属さない専用ユーザーのユニットとしてアプリを動かす必要があります（この SDK の deploy は対応していません）。
- アプリは 500 ms ごとに生存を記録し、10 秒（起動直後は 15 秒）止まると終了コード 70 で終わります。ユニットの `Restart=on-failure` が 2 秒後に起動し直します。

実装は [duck_bridge.py](../../../../sdk/tools/duck_bridge.py)、[duck-bridge-unit](../../../../sdk/tools/duck-bridge-unit)、[duck-bridge-bundle](../../../../sdk/tools/duck-bridge-bundle)、[duck-node-unit](../../../../sdk/tools/duck-node-unit)、[duck-peer](../../../../sdk/tools/duck-peer) にあります。

## 機体上の C++ から robotd を直接読む

io.yaml のアプリは robotd のソケットを使いませんが、機体上の検証用プログラムなどで直接読む場合は SDK の [client.hpp](../../../../sdk/robot/microduck/client.hpp) を使います。

```cpp
#include <microduck/client.hpp>
#include <iostream>
int main() {
    microduck::Client robot;
    robot.subscribe(50);
    auto s = robot.state();
    std::cout << s.at("joints").at(3) << " rad";
    if (s.contains("imu") && s.at("imu").is_object())
        std::cout << "  gyro=" << s.at("imu").at("gyro");
    std::cout << std::endl;
}
```

`RobotSDK::microduck` にリンクします。既定の接続先は `/run/robotd.sock` で、`MICRODUCK_SOCKET` で変えられます。この例は状態を 1 件受信して終わり、動作指令は送りません。接続できないときは、ソケットの有無と権限、`robot.state` が届くか（IMU は未取得や古い版の robotd では欠けます）、Zenoh の接続先と購読トピックの順に確かめます。

## 記録の内容

robotd SIM の記録は `workspace/microduck/results/recordings/robotd-sil-日時/`、実機の読み取りは `robotd-hardware-日時/` に、MCAP と metadata.yaml として保存されます。duck_bridge のトピックの一覧は [03 の 06 節](03-robotd-internals.md#06duck_bridge-のトピック) にあります。ここでは記録を読むときの注意だけを挙げます。

| トピック | 読むときの注意 |
|---|---|
| `microduck/robot_state` | 関節目標、電流、指令、ポリシー、安全状態、制御周期を含む。SIL の電流は負荷の近似値 |
| `microduck/joint_states` | robotd が速度や電流を送らない版では空配列 |
| `microduck/imu` | IMU がない状態では配信しない |
| `microduck/base_pose` | IMU 欠測時はオドメトリの yaw だけを使う |
| `/tf` と `microduck/model` | /tf は duck_bridge の順運動学、model は Python が配信する MJCF のメッシュ |
| `/sim/clock` | SIM のみ。MuJoCo の経過時間。`microduck/clock` は状態のスタンプと同じ時刻 |
| `/sim/microduck/ground_truth` | SIM のみ。MuJoCo 本体を別に読んだ機体位置と姿勢。状態通知との間に取得時差がある |

## 記録の検査ツール

| ツール | 検査・集計する内容 |
|---|---|
| [check_robotd](../../../../sdk/tools/check_robotd.py) `BAG [--steps N] [--forward]` | 全周期の IMU がそろっているか。`--forward`（SIM 用）は真値が全件あり、x 変位が 5 cm 以上、最後に転倒しておらず、最終適用速度が正であること |
| [measure_robotd](../../../../sdk/tools/measure_robotd.py) `BAG [--joint 関節名]` | 通知間隔、関節の目標と実測の差、電流、オドメトリと真値の差（既定の関節は left_knee） |

```bash
./dev-env/scripts/workspace run --rm --no-deps -T dev python3 -m tools.check_robotd \
  /samples/microduck/robotd-walk-forward.mcap --steps 800 --forward
```

自分の記録はパスを `/robo-dev-env/workspace/microduck/results/recordings/robotd-sil-…` に替えます。check_robotd は全周期の IMU を要求するので、欠測のある実機ログは不完全と報告されます。

## 実測

**同梱の歩行記録。** [robotd-walk-forward.mcap](../../../../samples/microduck/robotd-walk-forward.mcap) では、MuJoCo の x 変位が 0.887 m、純正オドメトリが 1.016 m です。どちらも着座時を基準とした変位です。テスト環境で確認した範囲では、0.10、0.15 m/s の指令ではほぼ前進せず、0.20 m/s で歩行します。指令速度と移動速度は一致しません。[上流のシミュレーション仕様](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/design/simulation.md#L361-L378) でも、MJCF の位置制御と学習時の BAM の差が報告されています。

**duck_bridge の遅延と CPU（robotd SIM）。** robotd SIM のコンテナで [duck_bridge_bench.py](../../../../sdk/tools/duck_bridge_bench.py) の `latency` を 1 台、30 秒ずつ 3 回実行しました。開発 PC は Core i7-14700K、各回の開始時の 1 分負荷は 2.38〜2.80 です。各列は 3 回の最小〜最大です。

| 区間 | 中央値（ms） | p95（ms） | p99（ms） |
|---|---:|---:|---:|
| 状態の採取（`t_ns`）→ 配信 | 0.703〜3.543 | 1.057〜4.708 | 1.281〜5.118 |
| 配信 → ROS 2 で受信 | 0.097〜0.393 | 0.215〜0.677 | 0.301〜0.732 |
| 採取 → ROS 2 で受信 | 0.811〜3.990 | 1.214〜5.134 | 1.491〜5.659 |
| 指令の受信 → ソケット書き込み | 0.008〜0.037 | 0.012〜0.061 | 0.018〜0.085 |
| `cmd_vel` の配信 → robotd の次の周期で反映 | 8.245〜10.116 | 18.406〜18.854 | 19.755〜20.176 |

ブリッジの CPU 使用率は 1 コアを 100 % として 1.23〜6.43 % でした。各回に送った指令は 582〜599 件で、すべて robotd に反映されました。robotd は 50 Hz で動くため、最後の行には次の周期までの待ち時間が含まれます。実機の通信時間は含みません。
