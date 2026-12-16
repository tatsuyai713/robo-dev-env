# 09　学習アプリを機体に配る（Microduck）

[04](04-application.md) で作ったアプリ（`duck project new 名前 --from 学習名`）を機体に配り、duck_bridge と一緒に常駐させます。SIM で動かしたものと同じソースを機体用（aarch64）にビルドして配ります。

**機体が歩きます。** 周囲を空け、持ち上げられる状態で試してください。アプリが送る速度は duck_bridge が制限しますが、目標点を遠くに置けば、そこまで歩き続けます。

[01 の SSH 接続確認](01-drive.md) と、[06](06-deploy.md) の duck_bridge の項目（`/run/robotd.sock` の権限と linger）を先に済ませてください。機体の glibc は 2.38 以上が必要です。

## 1　配る

```bash
duck project deploy mygoalapp user@robot-host
```

`user@robot-host` を省くと、`duck select` で保存した接続先に配ります。このコマンドは次の順で進みます。

1. アプリを機体用にビルドし、実行に要るライブラリと一緒にまとめる。
2. 機体の duck_bridge と PC の duck_bridge の SHA-256 を比べる。機体になければインストールし、違えば更新する。同じなら `duck_bridge は最新です` と表示する。
3. アプリを転送して SHA-256 を照合し、機体の上で C のモデルの自己試験（`--self-test`）を行う。失敗したときは、前のアプリをそのまま残す。
4. systemd のユーザーサービス `microduck-node-mygoalapp.service` として登録し、起動する。

アプリのサービスは `After=`、`Wants=`、`PartOf=` で `microduck-bridge.service` の後に並びます。duck_bridge が先に起動し、duck_bridge を止めるとアプリも止まります。アプリは robotd のソケットを開きません。使うのは duck_bridge のトピックだけです。

## 2　管理する

| 目的 | 端末で実行 |
|---|---|
| 状態とログ | `duck project status mygoalapp`、`duck project logs mygoalapp --lines 30` |
| 停止・起動・再起動 | `duck project stop mygoalapp`、`duck project start mygoalapp`、`duck project restart mygoalapp` |
| 自動起動の無効化・有効化 | `duck project disable mygoalapp`、`duck project enable mygoalapp`（`--now` で今すぐ） |
| 転送したファイルの照合 | `duck project check mygoalapp` |
| 撤去 | `duck project remove mygoalapp` |

**止めたときの機体の動き**　アプリを止めると、速度指令が届かなくなります。duck_bridge は 300 ms 指令が届かないと速度 0 を送り、robotd が歩行を止めます。アプリ自身が速度 0 を送ってから終わるわけではないので、止まるまでに 1 秒弱かかり、その間に数 cm 進みます。

## 3　目標を送る

アプリは `/duck_機体ID/microduck/goal`（`geometry_msgs/msg/Point`、odom 座標 m）を購読します。機体 ID は `duck id` で確かめます。目標は、同じネットワークの PC から ROS 2 のノードで配信します。odom の原点は robotd が決めます。robotd SIM と下の代わりの環境では出発点が原点でしたが、実機では確かめていません。

```bash
ros2 topic pub -r 10 /duck_機体ID/microduck/goal geometry_msgs/msg/Point "{x: 1.0, y: 0.0, z: 0.0}"
```

記録と表示は [06](06-deploy.md) の `duck record`、`duck live` を使います。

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
| 作り直したイメージの新しい代わりの環境で、目標 (1.0, 0.5) m を 45 秒 | (0.00, 0.00) から (0.79, 0.39) まで歩き、目標まで 0.238 m で止まった。0.25 m 以内に入ったのは配信開始の約 8 秒後で、転倒なし。robotd SIM で同じアプリを動かしたとき（0.226 m）とほぼ同じ位置 |
| 歩行中に `duck project stop goalapp` | 最後の指令から 0.28 秒は同じ速度、0.31 秒から duck_bridge が減速、0.87 秒で速度 0。止まるまでに進んだのは 0.081 m |

この環境で確かめていないことは次のとおりです。実機のボード、実機の robotd とその udev とグループの設定、実機の IMU とモータ、Wi-Fi での遅れ。代わりの環境は qemu で arm64 を動かすので、systemd の一部のサンドボックスと、補助グループを持つユーザーの D-Bus 接続を外してあります。duck_bridge の自己診断が qemu の上でまれに止まることがあり、そのときは `duck project deploy` をもう一度実行すると通りました。実機では、この現象は確かめていません。

---

[戻る　00　Microduck 開発ガイド](00-start.md)
