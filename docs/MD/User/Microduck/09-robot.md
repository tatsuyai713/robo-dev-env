# 09　学習アプリを機体に配る（Microduck）

[04](04-application.md) で作ったアプリ（`duck project new 名前 --from 学習名`）を機体に配り、duck_bridge と一緒に常駐させます。SIM で動かしたものと同じソースを機体用（aarch64）にビルドして配ります。

**機体が歩きます。** 周囲を空け、持ち上げられる状態で試してください。アプリが送る速度の適用値は robotd が決めます。目標点を遠くに置けば、そこまで歩き続けます。

[01 の SSH 接続確認](01-drive.md) と、[06](06-deploy.md) の duck_bridge の項目（`/run/robotd.sock` の権限と linger）を先に済ませてください。機体の glibc は 2.38 以上が必要です。

## 1　配る

`user@robot-host` を実際の接続先に置き換え、この端末で操作する機体を指定します。`duck id` の表示が配布先と一致することを確認してから、アプリを配ります。

```bash
export DUCK_ID=user@robot-host
duck id
duck project deploy mygoalapp
duck project start mygoalapp
```

次の管理操作も同じ端末で行います。`DUCK_ID` は `duck select` で保存した接続先より優先されます。作業後は `unset DUCK_ID` で解除できます。

配布は次の順で進みます。

1. アプリを機体用にビルドし、実行に要るライブラリと一緒にまとめる。
2. 機体の duck_bridge と PC の duck_bridge の SHA-256 を比べる。機体になければインストールし、違えば更新する。同じなら `duck_bridge は最新です` と表示する。
3. アプリを転送して SHA-256 を照合し、機体の上で C のモデルの自己試験（`--self-test`）を行う。失敗したときは、前のアプリをそのまま残す。
4. systemd のユーザーサービス `microduck-node-mygoalapp.service` として登録し、起動する。

アプリのサービスは `After=`、`Wants=`、`PartOf=` で `microduck-bridge.service` の後に並びます。duck_bridge が先に起動し、duck_bridge を止めるとアプリも止まります。アプリは robotd のソケットを開きません。使うのは duck_bridge のトピックだけです。アプリが固まって 10 秒進まなくなると自分で終わり、systemd が 2 秒後に起動し直します。新しい版が起動しなかったときは、前の版に戻します。

## 2　管理する

| 目的 | 端末で実行 |
|---|---|
| 状態とログ | `duck project status mygoalapp`、`duck project logs mygoalapp --lines 30` |
| 停止・起動・再起動 | `duck project stop mygoalapp`、`duck project start mygoalapp`、`duck project restart mygoalapp` |
| 自動起動の無効化・有効化 | `duck project disable mygoalapp`、`duck project enable mygoalapp`（`--now` で今すぐ） |
| 転送したファイルの照合 | `duck project check mygoalapp` |
| 撤去 | `duck project remove mygoalapp` |

**止めたときの機体の動き**　アプリは終了するときに速度 0 を送ります（偽の robotd を使った試験で、SIGTERM から 1 ms）。アプリが強制終了されて速度 0 を送れなかったときも、duck_bridge が 300 ms 後に速度 0 を送り、robotd が歩行を止めます。

**入力が途絶えた場合と推論結果が異常な場合**

- 入力が io.yaml の `timeout_ms` で指定した時間以上届かないと、送信中のアプリは速度 0 を 1 回送り、入力がそろうまで送信を休みます。`--example goal` のサンプルでは odom が 300 ms（`timeout_ms: {odom: 300}`）、書いていない目標は既定の 500 ms です。`timeout_ms: {default: 500}` の `default` で、書いていない入力の時間を変えられます。
- 推論の結果に NaN や無限大が含まれると、そのたびにモデルの全出力を 0 に置き換えて送ります。初回と 100 回ごとにエラーの回数をログに出します。

**持ち上げたときと置いたとき**　持ち上げ、転倒、脱力の間、duck_bridge は速度を転送しません。アプリは `microduck/status` の `motion_blocked` を見て速度 0 を送り続けます。置いてから 2 秒たつと duck_bridge が再開を許し、アプリは推論を再開します。偽の robotd で試したところ、持ち上げてから 7 ms で速度 0 が届き、置いてから 2.2 秒で歩き出しました。

## 3　目標を送る

アプリは `/duck_機体ID/microduck/goal`（`geometry_msgs/msg/Point`、odom 座標 m）を購読します。`duck id` が表示するのは SSH 接続先です。機体 ID は `duck project logs mygoalapp --lines 30` の `Namespace: /duck_…` にある 12 桁です。

**目標を送ると機体が歩きます。** [06 の既定の設定](06-deploy.md#指令を受け付ける相手) でも、同じネットワークから届いた目標を基に機体内のアプリが速度指令を出します。odom の原点は robotd が決めます。robotd SIM と下の代わりの環境では出発点が原点でしたが、実機では確かめていません。

開発コンテナで新しい Bash を開き、配布した機体と同じ接続先を指定します。

```bash
export DUCK_ID=user@robot-host
duck id
duck project logs mygoalapp --lines 30
duck topic list -t
```

目標の送信先はトピック名で決まります。ログに表示された機体 ID と一覧の `/duck_機体ID/microduck/goal` が一致することを確かめ、次の `0123456789ab` をその ID に置き換えてから配信します。

```bash
source /sdk/tools/peer-ros2.bash duck
ros2 topic pub -r 10 /duck_0123456789ab/microduck/goal geometry_msgs/msg/Point "{x: 1.0, y: 0.0, z: 0.0}"
```

Ctrl+C で目標の配信を止めます。機体が停止したことを確認してください。記録と表示は [06](06-deploy.md) の `duck record`、`duck live` を使います。

## 4　機体の代わりの環境で確かめたこと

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

---

[戻る　00　Microduck 開発ガイド](00-start.md)
