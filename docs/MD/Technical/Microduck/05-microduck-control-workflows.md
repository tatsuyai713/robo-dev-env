# 05　Microduck の制御方式と開発手順

最初は PC 上のシミュレーター（SIM）で動かしてみます。1～3 は実機がなくても最後まで進められ、実機に初めて接続するのは 4 です。

## 1　PC をセットアップしてログインする

Ubuntu 24.04（x86_64）に Docker Engine と Compose v2 を用意します。初回だけはネット接続が必要です。ファイル管理画面でダウンロード済みのプロジェクトを開き、`sdk` と `dev-env` が並ぶ場所の余白を右クリックして **端末で開く** を選びます。この場所を以後「リポジトリ直下」と呼びます。

初回だけ、次の行を端末に貼り付けて Enter を押します。ここで用意する KDE は、ブラウザで開く開発用デスクトップです。

```bash
./dev-env/scripts/run-dev setup
```

「KDE 用パスワード」と表示されたら、自分で決めたパスワードを入力して Enter を押し、確認のためにもう一度入力します。入力した文字は画面に出ませんが、そのまま打って構いません。このセットアップでは Isaac のイメージも一緒に作るので、エラーが出ずに入力待ちへ戻るまで待ってください。

起動するときは毎回、同じ端末で次を実行します。

```bash
./dev-env/scripts/run-dev gui
```

1. 端末に表示された KDE の URL を同じ PC のブラウザで開きます。標準は [KDE を開く](https://127.0.0.1:6443/) です。
2. 表示されたユーザー名と先ほど決めたパスワードでログインします。デスクトップが見えたら、ブラウザは開いたままにしておきます。
3. 画面が出ないときは、PC で `./dev-env/scripts/run-dev urls` を実行して接続先を確かめます。起動そのものに失敗した場合は、`./dev-env/scripts/run-dev doctor` でどの項目が失敗したかを調べます。

## 2　Microduck を動かす

ブラウザの KDE でターミナルを開きます。同じ機種の SIM を先に起動していた場合は、Ctrl+C で終了しておきます。

```bash
duck demo
```

KDE に Lichtblick が開きます。最初の 7 秒は前進指令がゼロなので、機体が着座から立ち上がって前進を始めるまで待ちます。歩き始めたら、左右の膝が交互に動き、IMU の角速度が歩行に合わせて変化するかを見ます。デモは 800 回計測したところで記録を確定します。

記録の保存先は、端末に `Recording /robo-dev-env/workspace/microduck/results/recordings/robotd-sil-…` と表示されます。PC 上では、リポジトリ直下の `workspace/microduck/results/recordings/` です。

## 3　もう一度見る

[MCAP Navigator](https://127.0.0.1:8081/) で **Refresh → bags → workspace → microduck → results → recordings** を展開し、先ほどのフォルダの `_0.mcap` を開きます。下部の ▶ を押すと再生が始まるので、機体が最初に動いた時刻で一時停止して、グラフを見比べます。

開けないときは、`./dev-env/scripts/run-dev urls` で実際の URL を確かめてください。それでも接続できなければ、`./dev-env/scripts/run-dev doctor` で失敗した項目を調べます。

## 4　実機を使う場合だけ、Microduck の接続を確認する

PC と機体を USB ケーブルでつなぐ作業はありません。PC 上のデモ、学習、記録再生には、機体への接続そのものが要りません。実機を使う場合も、PC と機体が同じ LAN に参加していれば、接続の確認から配布、観測まで Wi-Fi だけで進められます。

PC だけで進める場合は、この節を飛ばしてください。初めての実機試験では、純正 OS の robotd を使います。robotd は、機体の状態をアプリに受け渡すサービスです。

1. PC と機体を同じネットワークに接続します。あわせて、機体に設定したユーザー名、ホスト名または IP アドレス、機体に登録済みの SSH 公開鍵と対になる秘密鍵を用意します。
2. PC の端末で、下の `user` と `robot-host` を実際の値に置き換えて実行します。初めての接続でホスト鍵が表示されたら、機体の管理者から受け取った指紋と照合してから承認します。

```bash
target=user@robot-host
ssh "$target" 'test -S /run/robotd.sock && echo ROBOTD_OK'
```

3. `ROBOTD_OK` と表示されたら、接続先を、ユーザーガイドの [06　実機への配布と観測](../../User/Microduck/06-deploy.md) で使えるように控えておきます。ここで確かめたのはソケットがあることだけで、アプリがそこへ接続する権限を持っているかどうかは、そこで配布するときに確かめます。認証に失敗した場合は、ユーザー名と登録済みの鍵を見直してください。接続はできたのに何も表示されない場合は、robotd が動いているかを調べます。


## 5　制御方式を選ぶ

| 目的 | 手順書 | PDF |
|---|---|---|
| 自作の重みを比較し、関節・姿勢・歩行距離を計測する | [A　robotd で自作の歩行モデルを評価する](08-microduck-robotd-workflow.md) | [A を開く](../../../PDF/Technical/Microduck/08-microduck-robotd-workflow.pdf) |
| 推論・通信・ドライバー・停止監視を自分で実装する | [B　LWRCL で機体の制御系を作る](09-microduck-lwrcl-workflow.md) | [B を開く](../../../PDF/Technical/Microduck/09-microduck-lwrcl-workflow.pdf) |

歩き方を良くしたいときは、A の robotd 経路で重みだけを変えます。推論の入力、関節目標の生成、制御周期、異常時の処理まで変えたいときは、B の独自制御経路を使います。B に進む場合も、同じモデルの記録を A で比較用に残しておくと、どの段階で挙動が変わったかを後から追えます。

| 決めること | A. robotd に自作 ONNX を載せる | B. 自前の LWRCL 制御系を作る |
|---|---|---|
| 速度指令から関節目標まで | robotd の walk スロット | 自作の観測生成・推論・目標変換 |
| IMU・サーボ・停止処理 | robotd が担当 | 自作の機体ドライバーが担当 |
| 記録 | 既存の ROS 2 ブリッジで MCAP に保存 | record で JSONL を保存 |
| 今すぐ動かせる範囲 | モデル差し替え、SIL、計測、実機の読み取り | 関節 SIL、ONNX 推論、疑似 UART、ARM64 ビルド |
| 追加開発 | 独自の観測形式なら変換が必要 | 機体別校正、独立した異常監視、起立・着座と歩行の検証 |

### C. 学習したモデルを duck_bridge 経由で動かす

A と B のほかに、robotd と純正の歩行ポリシーはそのまま使い、その上で「どこへ歩くか」を決めるモデルを学習する経路があります。モデルは io.yaml で選んだ duck_bridge のトピック（`microduck/odom`、`microduck/goal` など）を読み、`microduck/cmd_vel`、`cmd_head`、`cmd_mouth` を送ります。学習は `duck train`（MuJoCo、Isaac Lab、robotd SIM に合わせた surrogate）、アプリは onnx2c が生成した C のモデルを含む LWRCL のノードです。同じソースを SIM 用（x86_64）と機体用（aarch64）にビルドし、機体には duck_bridge と一緒に配ります。

| 決めること | C. duck_bridge の上で学習したモデル |
|---|---|
| 速度指令から関節目標まで | robotd の walk スロット（純正の velstand.onnx） |
| IMU・サーボ・停止処理 | robotd と duck_bridge（300 ms の指令切れで停止） |
| 記録 | `duck sim` と `duck record` の MCAP |
| 手順 | [User 02](../../User/Microduck/02-mujoco.md)、[03](../../User/Microduck/03-isaac.md)、[04](../../User/Microduck/04-application.md)、[09](../../User/Microduck/09-robot.md) |

## 最初の試験

初めて計測する場合は、[08 の A3](08-microduck-robotd-workflow.md#a3-robotd-sim-で-sim2sim-を行う) で同梱の velstand を robotd SIM で動かし（`duck stock sim velstand`）、A4 で記録を検査してください。A5 の実機への導入は、実機では試していません。歩行モデルと設定のハッシュ、MCAP、集計結果は一組にして残します。

独自の制御系を作る場合は、B1 で Native と MuJoCo がつながることを確かめます。続く B2 の duck nodes sil では、関節制御と記録を試せます。機体のバスを所有するプロセスは、必ず一つだけにしてください。


次は [06　Microduck の CMake アプリ開発](06-microduck-app.md) に進みます。
