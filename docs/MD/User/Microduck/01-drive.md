# 01　セットアップとデモ（Microduck）

最初は PC 上のシミュレーター（SIM）で動かしてみます。1～3 は、実機がなくても最後まで進められます。実機を初めてつなぐのは 4 です。

## 1　PC をセットアップしてログインする

PC は Ubuntu 24.04（x86_64）で、Docker Engine と Compose v2 を入れておきます。初回だけはネット接続が必要です。準備ができたら、ファイル管理画面でダウンロード済みのプロジェクトを開き、`sdk` と `dev-env` が並ぶ場所の余白を右クリックして **端末で開く** を選びます。以後、この場所を「リポジトリ直下」と呼びます。

初回だけ、次の行を端末に貼り付けて Enter を押します。途中で名前が出てくる KDE は、ブラウザで開く開発用デスクトップのことです。

```bash
./dev-env/scripts/run-dev setup
```

「KDE 用パスワード」と表示されたら、自分で決めたパスワードを入力して Enter を押し、確認のためにもう一度入力します。入力した文字は画面に出ませんが、そのまま打って構いません。このセットアップでは KDE、開発用コンテナ、robotd SIM と、Isaac Sim のイメージを作ります（Isaac が要らない場合は `--without-isaac` を付けると省けます）。エラーが出ずに入力待ちへ戻るまで待ってください。MuJoCo で学習するためのイメージ（`robot-dev-microduck:cuda12.9`）は、ここでは作りません。学習を始める前に [02](02-mujoco.md) で `duck stock setup` を一度実行して作ります。

| コマンド | 作るもの |
|---|---|
| `./dev-env/scripts/run-dev setup` | KDE、開発用コンテナ、robotd SIM（`duck demo`、`duck sim` で使う）、C++ アプリのビルド環境、Isaac Sim のイメージ |
| `duck stock setup`（02 で実行） | MuJoCo・surrogate の学習に使うイメージと、学習用の Python 環境（`duck train` で使う） |
| `ACCEPT_EULA=Y ./dev-env/scripts/isaac import-microduck`（03 で実行。任意） | Isaac で学習するための Microduck の USD |

セットアップが済んだら、起動するときは毎回、同じ端末で次を実行します。

```bash
./dev-env/scripts/run-dev gui
```

1. 端末に表示された KDE の URL を、同じ PC のブラウザで開きます。標準の URL は [KDE を開く](https://127.0.0.1:6443/) です。
2. 表示されたユーザー名と、先ほど決めたパスワードでログインします。デスクトップが見えたら、ブラウザは開いたままにしておきます。
3. 画面が出ないときは、PC で `./dev-env/scripts/run-dev urls` を実行して接続先を確かめます。起動そのものに失敗した場合は、`./dev-env/scripts/run-dev doctor` でどの項目が失敗したかを調べます。

## 2　Microduck を動かす

PC の端末を、リポジトリ直下でもう一つ開きます。最初の行で、この端末から `duck` を実行できるようにします。同じ機種の SIM を先に起動していた場合は、Ctrl+C で終了させてから次を実行します。**S1 の SIM（`s1 sim`、`s1 demo` など）を動かしている場合も、先に終了させてください。** S1 と Microduck の SIM はどちらも `/sim` の名前空間を使うので、同時に動かすと記録や Lichtblick に相手のトピックが混ざります（`duck sim` は S1 の SIM を見つけると警告を表示します）。

```bash
export PATH="$PWD/sdk:$PATH"
duck demo
```

実行すると、KDE に Lichtblick が開きます。機体が着座した状態から立ち上がり、前進を始めるまで待ってください。最初の 7 秒は前進指令がゼロなので、すぐには歩き出しません。歩き始めたら、左右の膝が交互に動き、IMU の角速度が歩行に合わせて変化しているかを見ます。デモは 800 回計測したところで記録を確定します。

記録の保存先は、最後に `SIM OK  duck demo: 終わりました。記録（MCAP）: /robo-dev-env/workspace/microduck/results/recordings/robotd-sil-…/…_0.mcap` の形で表示されます。PC 上では、リポジトリ直下の `workspace/microduck/results/recordings/` です。SIM の細かい英語の出力は端末に出さず、`workspace/microduck/results/sessions/demo/demo-日時.log` に保存します（最初の行にその場所が出ます。端末に全部出すには `duck demo --verbose`）。警告とエラーは端末にも出ます。

## 3　もう一度見る

保存した記録は、[MCAP Navigator](https://127.0.0.1:8081/) で再生します。**Refresh → bags → workspace → microduck → results → recordings** を展開し、先ほどのフォルダの `_0.mcap` を開いて、下部の ▶ を押してください。最初に動いた時刻で一時停止し、グラフを見比べます。

開けないときは、`./dev-env/scripts/run-dev urls` を実行して実際の URL を確かめてください。それでも接続できなければ、`./dev-env/scripts/run-dev doctor` で失敗した項目を調べます。

## 4　実機を使う場合だけ、Microduck の接続を確認する

Microduck では、PC と機体を USB ケーブルでつなぐ作業はありません。PC 上のデモ、学習、記録の再生には、機体への接続そのものが要りません。実機の接続確認から配布、観測までも、PC と機体が同じ LAN に参加していれば Wi-Fi だけで進められます。

PC だけで進める場合は、この節を飛ばしてください。初めての実機試験では、純正 OS の robotd を使います。robotd は、機体の状態をアプリに受け渡すサービスです。

1. PC と機体を同じネットワークに接続します。あわせて、機体に設定したユーザー名、ホスト名または IP アドレス、登録済みの SSH 公開鍵に対応する秘密鍵を用意します。
2. 下の `user` と `robot-host` を実際の値に置き換えて、PC の端末で実行します。初回の接続でホスト鍵が表示されたら、機体の管理者から受け取った指紋と照合してから承認します。

```bash
target=user@robot-host
ssh "$target" 'test -S /run/robotd.sock && echo ROBOTD_OK'
```

3. `ROBOTD_OK` と表示されたら、この接続先を 06 で使うので控えておきます。ここで調べたのはソケットがあるかどうかだけで、アプリから接続する権限は 06 の配布時に確かめます。認証に失敗した場合は、ユーザー名と登録済みの鍵を見直してください。接続できても何も表示されない場合は、robotd が動いているかを調べます。

ホスト鍵を確認した後、コンテナの端末で次のように接続できます。接続先は実際のユーザー名とホスト名に置き換えます。

```bash
duck setup user@robot-host
duck list
duck id
duck status
duck shell
```

`duck setup` は SSH で CPU の種類と robotd ソケットの存在を確認し、成功したときだけ接続先を PC に保存します。機体へのインストールは行いません。`duck list` は保存済みの候補を表示し、選択中の機体に `*` を付けます。`duck list --ids` は接続先だけを表示します。登録が 1 台だけなら自動で選ばれます。`duck id` で現在の接続先を確認できます。[複数台を使う手順](06-deploy.md#複数台を使う)も参照してください。`duck select user@robot-host` は接続テストを省いて既定の配布先とシェル接続先を切り替えます。

`duck status` は機体の健康状態を表示します。`robotctl: not found` と出た場合は、`duck shell` で機体に入り、`command -v robotctl` と `robotctl --help` で導入状況と対応コマンドを確認してください。

`duck shell user@other-host` は今回だけ別の機体に接続します。終了は `exit` です。既定では PC のホームの `~/.ssh/id_ed25519` と `~/.ssh/known_hosts`、ポート 22 を使います。変更する場合は `MICRODUCK_KEY`、`MICRODUCK_KNOWN_HOSTS`、`MICRODUCK_PORT` を設定してください。

## 5　機体で自分のアプリを動かして確認する（任意）

4 で接続を確かめた機体で、PC で作った C++ アプリを duck_bridge と一緒に動かします。機体には、glibc 2.38 以上、`systemctl --user`（ログインユーザーの systemd）が使えること、ログインユーザーが `/run/robotd.sock` を開けることが必要です（[06 の要件](06-deploy.md)）。

**実機での確認について**　機体への配布と起動の手順を試したのは、PC の上に作った機体の代わりの環境（qemu で動かす arm64 の Debian 13 と、PC の robotd SIM）だけです。実機の Microduck ではまだ動かしていません。機体の工場出荷時の OS は Yocto で作ったイメージで（[Technical 02](../../Technical/Microduck/02-microduck-internals.md#os-とボード)）、そのイメージでこの手順が通るかも確かめていません。うまくいかないときは、[06 の「機体とアプリを分けて診断する」](06-deploy.md#機体とアプリを分けて診断する) の手順で原因を調べてください。

KDE のターミナルで、次を 1 行ずつ実行します。1 行目と 2 行目は初回だけです。既に `myduck` を作った場合は内容を確認してください。**編集したアプリでは機体が歩く可能性があります。** 周囲を空け、持ち上げられる状態で実行します。

```bash
duck project new myduck
duck project generate myduck
duck sim myduck --live
duck project deploy myduck
duck project start myduck
duck live
duck project remove myduck
```

1〜2 行目は、io.yaml の信号を何も選ばない、何もしないアプリを作ります（信号の選び方と処理の書き方は [05 の 4 章](05-sil.md)）。`sim` は PC の SIM で同じ C++ ソースを試します。`deploy` は機体用にビルドし、Wi-Fi 経由で機体に duck_bridge とアプリを登録します。start でアプリと依存するサービスを起動します。USB は不要です。`live` の Lichtblick の **Topics** で `/duck_` から始まる名前空間を探し、duck_bridge が配信する `microduck/odom` や `microduck/status` の受信を確認します。Ctrl+C で表示を終えても、機体のアプリは止まりません。最後の行でアプリを止め、機体から登録を削除します。常駐の管理は [06](06-deploy.md) にあります。

## 6　キーボードで手動操縦する

`duck teleop` を使うと、PC のキーボードで Microduck を歩かせられます。画面は端末だけで、KDE のターミナルでも、ssh でログインした端末でも使えます。最初に SIM で操作に慣れてから、実機に移ります。S1 の SIM を動かしている場合は、先に終了させてください（どちらも `/sim` を使うので、`duck teleop` は S1 の SIM を見つけると始めません）。

### 6.1　SIM で動かす

KDE のターミナルで次を実行します。

```bash
duck teleop --sim --live
```

robotd SIM（常駐用のコンテナと duck_bridge）と Lichtblick を起動してから、操縦を始めます。機体が立ち上がるまで数秒待ってから W を押し続けてください。端末の最後の行に、今の指令、速さの段、歩けるかどうか（`許可:歩行可` か、止められている理由）、位置と移動距離、電池が表示されます。終わるときは Q を押します。SIM と表示もいっしょに止まります（常駐アプリが動いていれば SIM は残ります）。

| キー | 動作 |
|---|---|
| W、↑ | 前進 |
| S、↓ | 後退 |
| A、← | 左に旋回 |
| D、→ | 右に旋回 |
| Z、Shift+A、Shift+← | 左へ横移動 |
| C、Shift+D、Shift+→ | 右へ横移動 |
| I、K | 頭を上、下に向ける |
| J、L | 頭を左、右に向ける |
| O | 頭を正面に戻す |
| M | 口を開ける、閉じる |
| Space | すぐに止める |
| +、- | 速さを 1 段上げる、下げる（4 段） |
| ? | キーの説明を表示する |
| Q、Ctrl+C | 終了する |

| 段 | 前後 | 旋回 | 横 |
|---|---|---|---|
| 1 | 0.20 m/s | 0.3 rad/s | 0.3 m/s |
| 2（最初） | 0.25 m/s | 0.5 rad/s | 0.3 m/s |
| 4（最大） | 0.40 m/s | 1.0 rad/s | 0.3 m/s |

最大の段は、指令の範囲（前後 ±0.4 m/s、横 ±0.3 m/s、旋回 ±1.0 rad/s）に合わせてあります。純正の歩行ポリシーは、前進がおよそ 0.17 m/s 未満では歩き出さず、その場での旋回と後ろ歩きはできず、横へは 0.3 m/s 付近でだけ動きます。そのため、曲がるときは W を押しながら A か D を交互に押します。頭は角度の目標で、左右 ±0.5 rad、上下 ±0.3 rad の範囲で動かします。

**押している間だけ歩きます。** 端末は、キーを離したことを知らせません。そのため、押し始めてから約 0.6 秒（キーリピートが始まるまで）は指令を出し続け、キーリピートが続く間は出し、キーリピートが止まってから 0.2 秒で指令を 0 にします。歩行中の機体は一歩の途中で止まるので、指令が 0 になってから止まるまでに少しかかります。SIM で W を 5 秒押したときは約 0.7 m 進み、最後のキー入力から約 0.7 秒で止まりました。2 つのキーを同時に押しても、続くのは後から押したほうだけです。

ほかの使い方です。

| コマンド | 内容 |
|---|---|
| `duck teleop --sim` | すでに動いている SIM（`duck project start 名前 --sim`、`duck bridge start --sim`、`duck sim`）を操縦する。SIM が動いていなければ、起動のしかたを表示して終わる |
| `duck teleop --sim --start` | Lichtblick を開かずに SIM を起動して操縦する（ssh の端末向け） |
| `duck teleop --sim --live --record` | 操縦の間を MCAP に記録する。終了時に保存先を表示する |
| `--level 1`、`--seconds 60` | 最初の速さの段、自動で終了するまでの秒数 |
| `--joy` | ゲームパッド（`/dev/input/js0`）も使う。LB を押している間だけ、左スティックで前後と旋回（RB を押すと横移動）、右スティックで頭。KDE のコンテナにゲームパッドを渡していないと使えない（未確認） |

安全のための動作です。Microduck には S1 のような走行許可がないので、duck_bridge の安全規則（[Technical 03 の 07 節](../../Technical/Microduck/03-robotd-internals.md#07duck_bridge-の安全規則)）に従います。

- 指令は 1 秒に 20 回、`microduck/sdk/cmd_vel` に送ります（頭と口は `microduck/cmd_head`、`microduck/cmd_mouth`）。キーを押していない間も速度 0 を送り続けます。これが duck_bridge の再開の合図（速度 0）になり、その間は `microduck/cmd_vel` から届く速度を duck_bridge が拒否します。
- Q、Ctrl+C、端末を閉じる、`kill` のどれで終えても、速度 0 を送ってから終わり、端末の設定を元に戻します。
- 強制終了（`kill -9`）されても、duck_bridge が 300 ms 後に速度 0 を送ります（SIM で確かめました）。
- 持ち上げ、転倒、脱力の間と、その後の 2 秒は歩きません。ステータス行に理由が出ます。
- 次のときは、何も動かさずに理由を表示して終わります。端末から実行していない、SIM が動いていない、duck_bridge の状態が届かない、別の `duck teleop` が動いている、ほかのノードが速度を送っている、S1 の SIM が動いている。

### 6.2　実機で動かす（実機では未確認）

**注意｜実機の Microduck が歩きます。** この機能は、まだ実機で確かめていません。床が平らで、周囲 1 m に人や物、段差、机の端がないことを確かめ、すぐに持ち上げられる状態で試してください。

機体の duck_bridge は、既定では機体の上のプロセスからの指令だけを受け付けます（[06](06-deploy.md)）。PC から操縦するには、閉じた信頼できるネットワークで、指令を受け付ける設定で duck_bridge を配布し直します。この設定では、同じネットワークの誰でも指令を送れるようになります（認証なし）。

```bash
duck bridge deploy --remote-commands
duck teleop --level 1
```

注意が表示されたら、半角で `Yes` と入力して Enter を押します。確認を省くときは `--yes` を付けます。duck_bridge が既定の設定のままなら、`duck teleop` は理由を表示して終わります。使い終わったら、`--remote-commands` を付けずに `duck bridge deploy` を実行して、既定の設定に戻します。

---

初めての方は [02　学習プロジェクトの作成と学習](02-mujoco.md) に進み、終わったら 04 を開きます。NVIDIA GPU の Isaac Sim で学習する場合は、[03　Isaac Sim での学習](03-isaac.md) を選びます。学習を使わずに C++ を書く場合は [05 の 4 章](05-sil.md) に進みます。
