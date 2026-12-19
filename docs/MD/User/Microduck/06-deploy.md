# 06　実機への配布と観測（Microduck）

## 機体で一度だけ試す

[01 の SSH 接続確認](01-drive.md) を済ませ、PC と機体を信頼できる Wi-Fi につなぎます。USB は使いません。ここでは、[05 の 4 章](05-sil.md) で作ったモデルを使わないアプリ `myduck`（`duck project new myduck`）を例にします。学習済みモデルのアプリ（[04](04-application.md)）も同じ手順で、詳しくは後半の「学習済みモデルのアプリを機体で動かす」と [09](09-robot.md) にあります。機体の glibc は 2.38 以上が必要です。

**実機での確認について**　機体への配布と起動の手順を試したのは、PC の上に作った機体の代わりの環境（qemu で動かす arm64 の Debian 13 と、PC の robotd SIM）だけです。実機の Microduck ではまだ動かしていません。機体の工場出荷時の OS は Yocto で作ったイメージで（[Technical 02](../../Technical/Microduck/02-microduck-internals.md#os-とボード)）、そのイメージでこの手順が通るかも確かめていません。この章の手順と表示は、その代わりの環境で確かめたものです。実機では、機体を持ち上げられる状態で、低い速度から試してください。

**自作の処理によっては機体が歩きます。** 転倒しないよう周囲を空け、持ち上げられる状態にして、他の操作を止めます。

開発コンテナの端末で `user@robot-host` を実際の接続先に置き換えます。

```bash
duck select user@robot-host
duck id
duck project deploy myduck
duck project start myduck
duck record --seconds 30 --live
duck project remove myduck
```

`select` で接続先を保存し、`id` で確認します。`deploy` はアプリを機体用（aarch64）にビルドし、機体に duck_bridge がなければインストールし（古ければ更新し）、アプリを転送して SHA-256 と自己試験（`--self-test`）を確かめてから、duck_bridge と一緒に停止状態で登録します。duck_bridge をインストールまたは更新したときは、duck_bridge が一度止まるので、その機体で動いていたほかの常駐アプリも止まります（次の項目）。アプリは `start` で起動します。`record` は機体の `/duck_` で始まる配信を MCAP に保存し、`--live` で PC の Lichtblick も開きます。試し終わったら `remove` でアプリを止め、登録と実行ファイルを機体から削除します（duck_bridge は残ります）。

SSH で機体に接続できないときは、ビルドの前に約 5 秒で「user@robot-host に SSH で接続できません（ssh のエラー）。… duck setup user@robot-host で接続を確かめてください」と表示して、終了コード 255 で止まります。`duck setup user@robot-host` で接続と robotd のソケットを確かめてください。`USER@HOST` を付けるほかの `duck` コマンドも同じです。

アプリは、機体上で robotd と通信する duck_bridge の起動後に動きます。SIM での単発試験には `duck sim myduck` を使います。

## 常駐アプリの起動管理

同じ機体で `systemctl --user` が使えることを確認します。ログインせず機体起動時から自動起動させるには、対象のユーザーで linger が有効であることも必要です。linger は、そのユーザーがログインしていなくても、ユーザーの systemd のサービスを動かし続ける設定です（`sudo loginctl enable-linger ユーザー名` で有効にします）。

```bash
duck project deploy myduck
duck project start myduck
duck project installed
duck project status myduck
duck project logs myduck --lines 30
```

`deploy` は常駐用にビルドして機体に転送します。新規・更新ともに停止状態で、自動起動は無効です。

**duck_bridge を更新すると、その機体の常駐アプリがすべて止まります。** `duck project deploy` が機体の duck_bridge を入れ替えるとき（PC の duck_bridge と違うとき、`--remote-commands` の有無を変えたとき）と `duck bridge deploy` では、duck_bridge を止めて自動起動を無効にしてから入れ替えます。アプリは duck_bridge と一緒に止まり（`PartOf=`）、入れ替えた後も自動では起動しません。deploy の途中に「duck_bridge を更新します」と出たら、使うアプリを `duck project start 名前` で起動し直してください。`duck bridge start` を使うと、自動起動が有効なアプリも一緒に起動します。別名のプロジェクトも同じ方法で登録できます。`project list` は PC 側のソース一覧、`project installed` は実行先の登録一覧です。転送を検査するには `duck project check myduck` を使います。配置したファイルの SHA-256 を照合し、続けて機体の上でアプリの自己試験（`--self-test`）を実行します。

| 目的 | 端末で実行 |
|---|---|
| 停止・起動 | `duck project stop myduck`、`duck project start myduck` |
| プロセスを再起動 | `duck project restart myduck` |
| 次回の自動起動を無効化・有効化 | `duck project disable myduck`、`duck project enable myduck` |
| 自動起動を無効にして今すぐ停止 | `duck project disable myduck --now` |
| 自動起動を有効にして今すぐ起動 | `duck project enable myduck --now` |
| 停止して登録とアプリを撤去 | `duck project remove myduck` |

### duck_bridge で純正 robotd を ROS 2 につなぐ

自作アプリがなくても、duck_bridge を機体に常駐させれば、純正 robotd の状態を表示・記録でき、ROS 2 ノードから歩かせることもできます。duck_bridge は実行に要るライブラリと一緒に配るので、OS のイメージが違っても同じプログラムを使う作りです。ただし、動かしたのは章の冒頭に書いた代わりの環境だけです。

```bash
duck bridge deploy user@robot-host
duck bridge status user@robot-host
duck bridge logs user@robot-host -n 50
duck bridge stop user@robot-host
duck bridge start user@robot-host
```

`duck bridge remove user@robot-host` は、観測や常駐アプリを使い終えたあとに実行します。duck_bridge を使うアプリも停止し、自動起動が無効になります。アプリのファイルは残ります。

`deploy` はビルド、転送、SHA-256 の照合、機体上での自己診断を行い、systemd のユーザーサービス `microduck-bridge.service` として登録します。起動には bridge start を使います。機体の glibc は 2.38 以上が必要です。SSH ユーザーが `/run/robotd.sock` を開けない場合は、表示される `usermod -aG` を機体で実行して、ログインし直してください。起動時から動かすには、機体で `sudo loginctl enable-linger ユーザー名` を実行します。

配信と指令の名前は `/duck_機体ID/microduck/…` です。サンプルアプリ（Yocto の lwrcl 版）も `imu`、`joint_states`、`base_pose`、`tf` を配信するので、同時に動かすとこの 4 つは配信元が 2 つになります。表示が揺れる場合は、どちらか一方を止めてください。トピックの一覧は [Technical 03](../../Technical/Microduck/03-robotd-internals.md#05zenoh-に接続する二つの経路) にあります。

### duck_bridge の安全動作

- robotd を自分から有効化しません。歩かせる前に、純正の操作か `microduck/cmd_enable` で有効にします。転倒、持ち上げ、脱力の間は `cmd_enable true` を送りません。
- robotd から新しい状態（200 ms 以内）が届いていない間は、速度を転送しません。起動直後も同じです。
- `microduck/cmd_vel` が 300 ms 届かないと、速度 0 を 1 回送ります。robotd 自身も 500 ms で止めます。
- 停止、再起動、削除のときは、直前の 1 秒以内に 0 でない速度を転送していれば、終了前に速度 0 を送ります。duck_bridge が強制終了された（SIGKILL）ときは送れないので、robotd の 500 ms の停止だけが働きます。
- 持ち上げ、転倒、脱力の間は速度、スキル、頭、口の指令を転送せず、`microduck/status` の `motion_blocked` に理由を出します。
- 止まったあとは、原因が消えてから 2 秒待ちます（`hold_off`）。そのあと、速度 0 を 1 回送るか、速度の送信を 300 ms 以上止めてから送り直すと再開します（`rearm`）。送り直した最初の速度は、そのまま機体に届きます。状態を見ずに速度を送り続けるノードは再開できません。`duck project new 名前 --from 学習名` で作る推論アプリは、この手順に自動で従います（policy.hpp）。モデルを使わないアプリでは、`bridge_blocked()` が空でない間は速度 0 を送るように書きます（[05 の 4 章](05-sil.md) の例）。
- 速度、頭、口の指令値は robotd が管理します。duck_bridge は非有限値と不正な要素数を拒否します。
- 速度の送り元は一度に一つです。`cmd_vel` と `sdk/cmd_vel` が同時に来ると、後から来た方を拒否します。

### 指令を受け付ける相手

既定では、duck_bridge は速度、有効化、スキル、頭、口の指令を**機体の上のプロセスからだけ**受け付けます。PC から状態を表示・記録できます。

**目標点の配信でも機体が動きます。** 上の制限は duck_bridge が直接受け取る指令に適用されます。[09 の推論アプリ](09-robot.md) は、PC から届く `microduck/goal` を基に機体内で速度指令を作ります。既定の設定でも、アプリの入力を配信できる人は機体の動きに影響を与えられます。信頼できるネットワークで使い、配信前に機体の名前空間を確認してください。

PC のノードから直接歩かせたいときは、次のように配布し直します。

```bash
duck bridge deploy user@robot-host --remote-commands
duck project deploy mygoalapp user@robot-host --remote-commands   # アプリと一緒に配布する場合
```

配布時に警告が出ます。この設定では、同じネットワークの誰でも指令を送れます。通信の暗号化と認証はなく、duck_bridge は送り主を区別しません（指令切れの見張り、持ち上げや転倒での停止は働きます）。閉じた、信頼できるネットワークだけで使ってください。`--remote-commands` を付けずに配布し直すと、既定に戻ります。今の設定は `duck bridge status` の最後の行に出ます。

既定の設定でも、機体にログインできる人とプログラムはすべて信頼されます。状態は同じネットワークの誰でも読めます。仕組みと限界、暗号化（Zenoh の TLS）の考え方は [Technical 03](../../Technical/Microduck/03-robotd-internals.md#指令を受け付ける相手信頼モデル) にあります。

初めて歩かせるときは、機体を持ち上げられる状態で、低い速度から試してください。

### 動作中の機体を表示・記録する

常駐アプリか duck_bridge を起動したまま、開発コンテナの端末で実行します。

```bash
duck live
duck record --seconds 30
duck record --live
```

`live` は Lichtblick を開きます。`record` は機体の `/duck_` で始まる配信を MCAP に保存し、`--live` を付けると画面も開きます。`--seconds` を省略すると Ctrl+C まで続きます。終了しても機体のアプリは止まりません。別の機体は `duck live user@robot-host` のように指定します。

この PC から `duck project deploy` と `duck bridge deploy` で登録した接続先を使います。別の PC から登録した機体では、この PC からも一度 `deploy` を実行してください。表示やデータの受信ができない場合は失敗として終了します。

### 複数台を使う

S1 のシリアル番号にあたる指定は、Microduck では SSH の接続先です。各機体に別のホスト名を付け、[01](01-drive.md) の手順でそれぞれ SSH 接続を確認します。以下の `user@duck-a` と `user@duck-b` は、自分の接続先に置き換えてください。

```bash
duck setup user@duck-a
duck setup user@duck-b
duck list
duck select user@duck-a
duck id
duck project deploy myduck
duck project start myduck
duck project deploy myduck user@duck-b
duck bridge status user@duck-b
duck id
```

最後の `duck id` も `user@duck-a` です。コマンドの末尾に接続先を書くと、その操作だけが指定した機体に向かいます。機体ごとに duck_bridge とアプリが動き、同名のアプリでも個別に停止・再開できます。配信先は機体ごとに `/duck_機体ID`（機体 ID は `/etc/machine-id` の先頭 12 桁）に分かれます。SIM は 1 台で、名前空間は `/sim` です。

**2 台を同時に記録する場合**は、次のコマンドを別々の端末で実行します。Lichtblick のライブ表示は 1 台ずつです。

端末 A で 1 台目を表示しながら記録します。

```bash
DUCK_ID=user@duck-a duck record --seconds 30 --live
```

端末 B で 2 台目を記録します。

```bash
DUCK_ID=user@duck-b duck record --seconds 30
```

MCAP は機体ごとに別のフォルダに保存されます。接続先は、コマンドに書いた接続先、環境変数 `DUCK_ID`、ワークスペース共通の `duck select` の順に優先されます。端末ごとに固定するには `export DUCK_ID=user@duck-a` を実行します。`duck select` で切り替える前に `unset DUCK_ID` で解除してください。

### SIM と実機のコマンド対応

| 目的 | SIM | 実機 |
|---|---|---|
| ビルド | `duck project build 名前 --sim` | `duck project build 名前` |
| 1 回だけ実行して記録 | `duck sim 名前 --live` | `duck project deploy 名前` → `duck project start 名前` → `duck record` → `duck project remove 名前` |
| 常駐登録 | `duck project deploy 名前 --sim` | `duck project deploy 名前` |
| 状態 | `duck project status 名前 --sim` | `duck project status 名前` |
| 照合 | `duck project check 名前 --sim`（SHA-256 だけ） | `duck project check 名前`（SHA-256 と、機体の上での自己試験 `--self-test`） |
| ログ | `duck project logs 名前 --sim` | `duck project logs 名前` |
| 表示 | `duck live --sim` | `duck live` |
| 記録 | `duck record --sim`（S1 の SIM は先に終える） | `duck record` |
| トピックを見る | `duck topic list --sim`、`duck topic echo トピック --sim` | `duck topic list`、`duck topic echo トピック` |
| プロジェクトを消す | `duck project remove 名前 --sim` の後に `duck project delete 名前` | `duck project remove 名前` の後に `duck project delete 名前` |
| ROS 2 ブリッジ | `duck bridge status --sim` | `duck bridge deploy`、`duck bridge status` |

### 機体とアプリを分けて診断する

`duck project status myduck` は指定したアプリの状態、`duck project logs myduck` はそのアプリのログです。

次は機体側の確認です。[公式の構成図](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/design/architecture.md) と [robotctl の仕様](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotctl/src/main.rs) に沿って、サーボや IMU を扱う robotd に公式ツール経由で問い合わせます。OS の版により使える機能が異なります。

| 端末で実行 | 確認する内容 |
|---|---|
| `duck info`、`duck version` | 機体情報と各ソフトウェアの版 |
| `duck status --json` | 健康状態を JSON で取得 |
| `duck services` | systemd に読み込まれた関連サービス |
| `duck logs robotd --lines 30` | robotd の直近 30 行。指定範囲は 1〜500 行 |
| `duck wifi-status`、`duck wifi-scan` | 現在の接続と周囲のネットワーク |
| `duck pad-status`、`duck policies` | コントローラーの状態とポリシーの一覧 |
| `duck monitor --hz 5 --json` | 毎秒 5 回の状態表示。Ctrl+C で終了 |

アプリが停止中ならまずアプリのログを読み、センサーが更新されなければ robotd の状態とログを確認します。`duck services` は systemd、その他の表のコマンドは対応する robotctl が必要です。

### PC でトピックを観測する

```bash
duck node list
duck topic list -t
```

一覧で `/duck_` から始まる機体の名前空間を確認し、以下の例の `0123456789ab` を実際の値に置き換えます。

```bash
duck topic echo /duck_0123456789ab/microduck/status --once
duck topic echo /duck_0123456789ab/diagnostics --once
```

`microduck/status` は duck_bridge が配信します。io.yaml から作ったアプリは、選んだ信号に加えて、停止中かどうかを判断するためにこの状態を購読します。速度を送るアプリは、1 台の機体に 1 つにしてください。ROS 2 は既定ドメインを使います。`duck select` は SSH の接続先を選択します。ネットワーク探索は別の機体も対象です。

標準の ROS 2 CLI を使う場合は、開発コンテナの新しい Bash で次を実行します。

```bash
source /sdk/tools/peer-ros2.bash duck
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
```

開発 PC は登録・実行時に保存した接続先へ TCP で直接接続します。機体側は `wl` で始まる無線インターフェースに IPv4 アドレスが必要です。[診断の見方](../diagnostics.md) を参照してください。試験が終わったら、常駐が不要なアプリを `duck project remove myduck` で撤去します。

## 学習済みモデルのアプリを機体で動かす

[04](04-application.md) で作った推論アプリ（`duck project new mygoalapp --from mygoal`）は、SIM と同じソースを機体用（aarch64）にビルドし、duck_bridge と一緒に常駐させます。アプリが使うのは duck_bridge のトピックだけです。この配布も、章の冒頭に書いた代わりの環境でだけ試しています。

```bash
duck project deploy mygoalapp user@robot-host
duck project start mygoalapp user@robot-host
duck project status mygoalapp user@robot-host
```

機体に duck_bridge がなければ先にインストールし、古ければ更新してから、アプリを `microduck-node-mygoalapp.service` として登録します。目標の送り方、止めたときの動き、代わりの環境で確かめた結果は [09](09-robot.md) にあります。上の「常駐アプリの起動管理」の表のコマンドも、そのまま使えます。

登録した版の起動結果は status と logs で確認します。アプリは robotd のソケットを使えないように登録します（ソケットの環境変数を消し、systemd で Unix ソケットを禁止します）。ただし、アプリは SSH ユーザーと同じユーザーで動くので、これは誤った使い方を防ぐ約束で、悪意のあるプログラムを防ぐ境界ではありません。詳しくは [Technical 04](../../Technical/Microduck/04-robotd.md#機体上で-duck_bridge-を常駐させる) にあります。

[次へ　07　MCAP の再生と比較](07-review.md)
