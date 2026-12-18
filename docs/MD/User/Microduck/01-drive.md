# 01　セットアップとデモ（Microduck）

最初は PC 上のシミュレーター（SIM）で動かしてみます。1～3 は、実機がなくても最後まで進められます。実機を初めてつなぐのは 4 です。

## 1　PC をセットアップしてログインする

PC は Ubuntu 24.04（x86_64）で、Docker Engine と Compose v2 を入れておきます。初回だけはネット接続が必要です。準備ができたら、ファイル管理画面でダウンロード済みのプロジェクトを開き、`sdk` と `dev-env` が並ぶ場所の余白を右クリックして **端末で開く** を選びます。以後、この場所を「リポジトリ直下」と呼びます。

初回だけ、次の行を端末に貼り付けて Enter を押します。途中で名前が出てくる KDE は、ブラウザで開く開発用デスクトップのことです。

```bash
./dev-env/scripts/run-dev setup
```

「KDE 用パスワード」と表示されたら、自分で決めたパスワードを入力して Enter を押し、確認のためにもう一度入力します。入力した文字は画面に出ませんが、そのまま打って構いません。このセットアップでは Isaac のイメージも一緒に作るので、エラーが出ずに入力待ちへ戻るまで待ってください。

セットアップが済んだら、起動するときは毎回、同じ端末で次を実行します。

```bash
./dev-env/scripts/run-dev gui
```

1. 端末に表示された KDE の URL を、同じ PC のブラウザで開きます。標準の URL は [KDE を開く](https://127.0.0.1:6443/) です。
2. 表示されたユーザー名と、先ほど決めたパスワードでログインします。デスクトップが見えたら、ブラウザは開いたままにしておきます。
3. 画面が出ないときは、PC で `./dev-env/scripts/run-dev urls` を実行して接続先を確かめます。起動そのものに失敗した場合は、`./dev-env/scripts/run-dev doctor` でどの項目が失敗したかを調べます。

## 2　Microduck を動かす

PC の端末を、リポジトリ直下でもう一つ開きます。最初の行で、この端末から `duck` を実行できるようにします。同じ機種の SIM を先に起動していた場合は、Ctrl+C で終了させてから次を実行します。

```bash
export PATH="$PWD/sdk:$PATH"
duck demo
```

実行すると、KDE に Lichtblick が開きます。機体が着座した状態から立ち上がり、前進を始めるまで待ってください。最初の 7 秒は前進指令がゼロなので、すぐには歩き出しません。歩き始めたら、左右の膝が交互に動き、IMU の角速度が歩行に合わせて変化しているかを見ます。デモは 800 回計測したところで記録を確定します。

記録の保存先は、端末に `Recording /robo-dev-env/workspace/microduck/results/recordings/robotd-sil-…` の形で表示されます。PC 上では、リポジトリ直下の `workspace/microduck/results/recordings/` です。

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

4 で接続を確かめた機体で、PC で作った C++ アプリを duck_bridge と一緒に動かします。純正 Debian 13 と Yocto のどちらでも同じ手順です。機体の glibc は 2.38 以上、`systemctl --user` が使えることが必要です（[06 の要件](06-deploy.md)）。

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

---

初めての方は [02　MuJoCo での学習](02-mujoco.md) に進み、終わったら 04 を開きます。NVIDIA GPU の Isaac Sim で学習する場合は、[03　Isaac Sim での学習](03-isaac.md) を選びます。学習を使わずに C++ を書く場合は [05 の 4 章](05-sil.md) に進みます。
