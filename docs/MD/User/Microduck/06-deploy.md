# 06　実機への配布と観測（Microduck）

## 機体で一度だけ試す

[01 の SSH 接続確認](01-drive.md) を済ませ、PC と機体を信頼できる Wi-Fi につなぎます。USB は使いません。ここでは、[05 の 4 章](05-sil.md) で作ったモデルを使わないアプリ `myduck`（`duck project new myduck`）を例にします。学習済みモデルのアプリ（[04](04-application.md)）も同じ手順で、詳しくは後半の「学習済みモデルのアプリを機体で動かす」と [09](09-robot.md) にあります。機体の glibc は 2.38 以上が必要です。純正 Debian 13 と Yocto で同じ手順です。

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

`select` で接続先を保存し、`id` で確認します。`deploy` はアプリを機体用（aarch64）にビルドし、機体に duck_bridge がなければインストールし（古ければ更新し）、アプリを転送して SHA-256 と自己試験（`--self-test`）を確かめてから、duck_bridge と一緒に常駐登録して起動します。止めていたアプリは `start` で起動します。`record` は機体の `/duck_` で始まる配信を MCAP に保存し、`--live` で PC の Lichtblick も開きます。試し終わったら `remove` でアプリを止め、登録と実行ファイルを機体から削除します（duck_bridge は残ります）。

SSH で機体に接続できないときは、ビルドの前に約 5 秒で「user@robot-host に SSH で接続できません（ssh のエラー）。… duck setup user@robot-host で接続を確かめてください」と表示して、終了コード 255 で止まります。`duck setup user@robot-host` で接続と robotd のソケットを確かめてください。`USER@HOST` を付けるほかの `duck` コマンドも同じです。

**duck bench を使わない理由**　io.yaml から作ったアプリは duck_bridge のトピックだけを使うので、機体では duck_bridge が隣で動いている必要があります。duck_bridge は常駐のサービス（`microduck-bridge.service`）で、アプリはその後に起動するように登録します。そのため、一時的に転送して実行するだけの `duck bench` は、以前の形式の CMake アプリ（robotd のソケットを直接使うもの）専用です。io.yaml のアプリに `duck bench` を使うと、理由と上の手順を表示して止まります。SIM での単発試験は `duck sim myduck` です。

S1 の `s1 bench 名前 --raised` は io.yaml のアプリも一時実行できます。S1 では、機体の信号（`sdk/raw` など）と指令の受け口を、S1 本体の Launcher が起動する SDK のドライバーがいつも用意しているので、アプリだけを USB で一時配置して起動し、終わったら撤去できるためです。Microduck では、そのドライバーの役目をする duck_bridge を、アプリと一緒に配布して常駐させます。

## 常駐アプリの起動管理

同じ機体で `systemctl --user` が使えることを確認します。ログインせず機体起動時から自動起動させるには、対象のユーザーで linger が有効であることも必要です。

```bash
duck project deploy myduck
duck project installed
duck project status myduck
duck project logs myduck --lines 30
```

`deploy` は常駐用にビルドして機体に転送します。**初回登録の直後と、次回のユーザーサービス起動時にアプリが実行されます。** 更新時は動作状態と自動起動設定を引き継ぎます。別名のプロジェクトも同じ方法で登録できます。`project list` は PC 側のソース一覧、`project installed` は実行先の登録一覧です。転送を検査するには `duck project check myduck` を使います。

| 目的 | 端末で実行 |
|---|---|
| 停止・起動 | `duck project stop myduck`、`duck project start myduck` |
| プロセスを再起動 | `duck project restart myduck` |
| 次回の自動起動を無効化・有効化 | `duck project disable myduck`、`duck project enable myduck` |
| 自動起動を無効にして今すぐ停止 | `duck project disable myduck --now` |
| 自動起動を有効にして今すぐ起動 | `duck project enable myduck --now` |
| 停止して登録とアプリを撤去 | `duck project remove myduck` |

### duck_bridge で純正 robotd を ROS 2 につなぐ

自作アプリがなくても、duck_bridge を機体に常駐させれば、純正 robotd の状態を表示・記録でき、ROS 2 ノードから歩かせることもできます。純正 Debian 13 と Yocto の両方で同じプログラムが動きます。

```bash
duck bridge deploy user@robot-host
duck bridge status user@robot-host
duck bridge logs user@robot-host -n 50
duck bridge stop user@robot-host
duck bridge start user@robot-host
```

`duck bridge remove user@robot-host` は、観測や常駐アプリを使い終えたあとに実行します。duck_bridge を使うアプリも停止し、自動起動が無効になります。アプリのファイルは残ります。

`deploy` はビルド、転送、SHA-256 の照合、機体上での自己診断を行い、systemd のユーザーサービス `microduck-bridge.service` として起動します。機体の glibc は 2.38 以上が必要です。SSH ユーザーが `/run/robotd.sock` を開けない場合は、表示される `usermod -aG` を機体で実行して、ログインし直してください。起動時から動かすには、機体で `sudo loginctl enable-linger ユーザー名` を実行します。

配信と指令の名前は `/duck_機体ID/microduck/…` です。サンプルアプリ（Yocto の lwrcl 版）も `imu`、`joint_states`、`base_pose`、`tf` を配信するので、同時に動かすとこの 4 つは配信元が 2 つになります。表示が揺れる場合は、どちらか一方を止めてください。トピックの一覧は [Technical 03](../../Technical/Microduck/03-robotd-internals.md#05zenoh-に接続する二つの経路) にあります。

### duck_bridge の安全動作

- robotd を自分から有効化しません。歩かせる前に、純正の操作か `microduck/cmd_enable` で有効にします。転倒、持ち上げ、脱力の間は `cmd_enable true` を送りません。
- robotd から新しい状態（200 ms 以内）が届いていない間は、速度を転送しません。起動直後も同じです。
- `microduck/cmd_vel` が 300 ms 届かないと、速度 0 を 1 回送ります。robotd 自身も 500 ms で止めます。
- 停止、再起動、削除のときは、直前の 1 秒以内に 0 でない速度を転送していれば、終了前に速度 0 を送ります。duck_bridge が強制終了された（SIGKILL）ときは送れないので、robotd の 500 ms の停止だけが働きます。
- 持ち上げ、転倒、脱力の間は速度、スキル、頭、口の指令を転送せず、`microduck/status` の `motion_blocked` に理由を出します。
- 止まったあとは、原因が消えてから 2 秒待ちます（`hold_off`）。そのあと、速度 0 を 1 回送るか、速度の送信を 300 ms 以上止めてから送り直すと再開します（`rearm`）。送り直した最初の速度は、そのまま機体に届きます。状態を見ずに速度を送り続けるノードは再開できません。`duck project new 名前 --from 学習名` で作る推論アプリは、この手順に自動で従います（policy.hpp）。モデルを使わないアプリでは、`bridge_blocked()` が空でない間は速度 0 を送るように書きます（[05 の 4 章](05-sil.md) の例）。
- 速度は vx ±0.4 m/s、vy ±0.3 m/s、旋回 ±1.0 rad/s に、頭は関節の可動範囲に、口は 0〜1 に制限し、NaN を含む指令は捨てます。
- 速度の送り元は一度に一つです。`cmd_vel` と `sdk/cmd_vel` が同時に来ると、後から来た方を拒否します。

### 指令を受け付ける相手

既定では、duck_bridge は速度、有効化、スキル、頭、口の指令を**機体の上のプロセスからだけ**受け付けます。PC から状態を表示・記録できます。

**目標点の配信でも機体が動きます。** 上の制限は duck_bridge が直接受け取る指令に適用されます。[09 の推論アプリ](09-robot.md) は、PC から届く `microduck/goal` を基に機体内で速度指令を作ります。既定の設定でも、アプリの入力を配信できる人は機体の動きに影響を与えられます。信頼できるネットワークで使い、配信前に機体の名前空間を確認してください。

PC のノードから直接歩かせたいときは、次のように配布し直します。

```bash
duck bridge deploy user@robot-host --remote-commands
duck project deploy mygoalapp user@robot-host --remote-commands   # アプリと一緒に配布する場合
```

配布時に警告が出ます。この設定では、同じネットワークの誰でも指令を送れます。通信の暗号化と認証はなく、duck_bridge は送り主を区別しません（速度の制限、見張り、持ち上げや転倒での停止は働きます）。閉じた、信頼できるネットワークだけで使ってください。`--remote-commands` を付けずに配布し直すと、既定に戻ります。今の設定は `duck bridge status` の最後の行に出ます。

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
| 1 回だけ実行して記録 | `duck sim 名前 --live` | `duck project deploy 名前` → `duck project start 名前` → `duck record` → `duck project remove 名前`（以前の形式の CMake アプリは `duck bench 名前 --live`） |
| 常駐登録 | `duck project deploy 名前 --sim` | `duck project deploy 名前` |
| 状態 | `duck project status 名前 --sim` | `duck project status 名前` |
| 照合 | `duck project check 名前 --sim` | `duck project check 名前` |
| ログ | `duck project logs 名前 --sim` | `duck project logs 名前` |
| 表示 | `duck live --sim` | `duck live` |
| 記録 | `duck record --sim` | `duck record` |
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

`microduck/status` は duck_bridge が配信します。io.yaml から作ったアプリは、選んだ信号に加えて、停止中かどうかを判断するためにこの状態を購読します。速度を送るアプリは、1 台の機体に 1 つにしてください。以前の形式の CMake アプリの標準テンプレートは、機体ごとに `microduck/sdk/state` を配信し、`microduck/sdk/cmd_vel` を購読します。以前の形式のアプリを同じ機体で複数起動する場合は `src/transport.cpp` で配信者と購読者の役割を分けてください。ROS 2 は既定ドメインを使います。`duck select` は SSH の接続先を選択します。ネットワーク探索は別の機体も対象です。

標準の ROS 2 CLI を使う場合は、開発コンテナの新しい Bash で次を実行します。

```bash
source /sdk/tools/peer-ros2.bash duck
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
```

開発 PC は登録・実行時に保存した接続先へ TCP で直接接続します。機体側は `wl` で始まる無線インターフェースに IPv4 アドレスが必要です。[診断の見方](../diagnostics.md) を参照してください。試験が終わったら、常駐が不要なアプリを `duck project remove myduck` で撤去します。

## 学習済みモデルのアプリを機体で動かす

[04](04-application.md) で作った推論アプリ（`duck project new mygoalapp --from mygoal`）は、SIM と同じソースを機体用（aarch64）にビルドし、duck_bridge と一緒に常駐させます。アプリが使うのは duck_bridge のトピックだけなので、純正 Debian 13 と Yocto で同じ手順です。

```bash
duck project deploy mygoalapp user@robot-host
duck project status mygoalapp user@robot-host
```

機体に duck_bridge がなければ先にインストールし、古ければ更新してから、アプリを `microduck-node-mygoalapp.service` として登録します。目標の送り方、止めたときの動き、代わりの環境で確かめた結果は [09](09-robot.md) にあります。上の「常駐アプリの起動管理」の表のコマンドも、そのまま使えます。

新しい版が起動しなかったときは、前の版に戻して止まります。アプリは robotd のソケットを使えないように登録します（ソケットの環境変数を消し、systemd で Unix ソケットを禁止します）。ただし、アプリは SSH ユーザーと同じユーザーで動くので、これは誤った使い方を防ぐ約束で、悪意のあるプログラムを防ぐ境界ではありません。詳しくは [Technical 04](../../Technical/Microduck/04-robotd.md#機体上で-duck_bridge-を常駐させる) にあります。

## 以前の形式の CMake アプリを機体で 1 回だけ実行する

> **以前の形式**　この節は、以前の SDK で作った CMake アプリ（`src/behavior.cpp` に処理を書くもの。`duck project list` で `app 以前の形式` と表示されるもの）だけが対象です。io.yaml から作ったアプリは、この章の最初の「機体で一度だけ試す」の手順を使います。

[01 の SSH 接続確認](01-drive.md) を済ませ、PC と機体を信頼できる Wi-Fi につなぎます。USB は使いません。`duck bench` の対象は ARM64 Yocto に、ビルドと互換の `/opt/zenoh`、`/opt/zenoh-libs`、robotd とそのソケット `/run/robotd.sock` がある機体です。

**自作の処理によっては機体が動きます。** 転倒しないよう固定し、周囲を空け、他の操作を止めます。以前の形式の標準テンプレートは速度転送を無効にしています。

開発コンテナの端末で `user@robot-host` を実際の接続先に置き換えます。

```bash
duck select user@robot-host
duck id
duck bench myoldapp --live
```

`select` で接続先を保存し、`id` で確認します。`bench` は以前の形式の CMake アプリを ARM64 用にビルドし、SSH で一時転送します。SHA-256 を検証してから機体上で実行し、終了時に一時ファイルを削除します。コマンドが終わるまで接続を維持します。起動登録は残りません。`--live` で PC の Lichtblick を開き、実機からの配信を観測します。

`--live` の有無にかかわらず、`workspace/microduck/results/sessions/myoldapp/bench-日時/` に次のファイルを保存します。

| 名前 | 内容 |
|---|---|
| `recording/` | この機体の配信を記録した MCAP |
| `report.json` | 成否、実行ファイルの SHA-256、機体の名前空間、トピックごとの件数 |
| `app.log` | 機体上のアプリの出力 |

機体からのデータを 1 件も記録できなかった場合は、アプリが正常に終わっても失敗になります。記録は起動後に接続してから始まるため、最初の約 0.1 秒分は含まれないことがあります。

## 以前の形式の学習パッケージを純正 OS で動かす

> **以前の形式**　この節は、以前の SDK の形式の学習パッケージ（[03](03-isaac.md) の Isaac Lab での学習や、`duck train 名前 --legacy-package` で作ったもの）だけが対象です。[02](02-mujoco.md) と [04](04-application.md) の io.yaml の形式で作ったアプリは、上の `duck project deploy` を使います。以前の形式のパッケージは robotd のソケットを直接使い、duck_bridge を通りません。配布には、この節の `duck learn deploy` と `duck learn real` しか使えません。

以下のコマンドも開発コンテナで実行します。配布と観測は Wi-Fi だけで行えるので、USB は使いません。接続先は、[01 の手順 4](01-drive.md) で確かめたものです。最初は、純正 OS と robotd の組み合わせで試します。SSH 公開鍵でログインできること、接続先のホスト鍵を確認して登録を済ませてあることが前提です。PC 側は、既定では `~/.ssh/id_ed25519` の鍵を使います。別の鍵を使う場合は `MICRODUCK_KEY` で指定してください。

### 1　配布する

`user@robot-host` を実際の SSH 接続先に、`run` を [05](05-sil.md) の「以前の形式の学習パッケージを試す」で SIL を通した名前に書き換えてから実行します。

```bash
target=user@robot-host
run=microduck-mujoco-01  # 03 の Isaac Lab で学習した場合は microduck-isaac-01
duck learn deploy "$run" --host "$target"
```

コマンドは、転送のあとに SHA-256 と robotd ソケットを検査します。`Ready` と表示されたら次に進みます。05 の `duck sim "$run"` を今のソースで通していないと、`今のソースでの SIL の結果がありません` と表示して止まります。接続できない場合は、まず SSH で接続できるか、機体の `/run/robotd.sock` にアクセスする権限があるかを調べてください。

### 2　先に観測を開始する

次のコマンドは端末 A で実行します。機体から状態を受け取り、PC で Lichtblick と記録を開始するコマンドです。

```bash
/sdk/observe robotd "$target"
```

`Connected to` と表示され、関節と IMU の値が更新されていれば、観測できています。次の節に進む前に、機体の周囲と足元を空け、純正の停止操作ができる状態にしておきます。ほかの操作者が同時に指令を送らないようにもしてください。

### 3　実行する

**注意｜次のコマンドを実行すると機体が動きます。** 端末 B でも target と run を設定します。機体が歩行できる姿勢になっていることと、robotd が有効になっていることを確かめてから実行してください。

```bash
duck learn real "$run" --host "$target" --drive
```

アプリは最初の 7 秒間は速度ゼロを送り、その後、最大で約 5 秒間、前方 20 cm を目標にします。足が滑った場合は、位置の推定に誤差が出ます。機体が実際に止まったのを見届けてから、端末 A で Ctrl+C を押します。記録は `workspace/microduck/results/recordings/robotd-hardware-日時/` に残ります。

### Yocto と Zenoh を使う場合

robotd と LWRCL が入った Yocto 機では、配布と実行のコマンドに `--target yocto` を付けます。さらに、観測には `--zenoh` を、実行には `--router tcp/127.0.0.1:7447` を追加します。この場合は、純正 OS で観測できる状態に加えて、モデルの出力も購読できます。

[次へ　07　MCAP の再生と比較](07-review.md)
