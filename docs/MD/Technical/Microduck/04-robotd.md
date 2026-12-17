# 04　robotd の起動と観測

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](05-microduck-control-workflows.md)

[図解と通信仕様を読む](03-robotd-internals.md)　｜　[PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf)

robotd は、機体の Linux 上でサーボと胴体 IMU を読み、歩行モデルで関節の目標角を計算する常駐プロセスです。純正機では robotd が UART を管理します。自作アプリは `/run/robotd.sock` に接続し、`robot.subscribe` で状態を受け取ります。

![機体内の接続先と物理デバイス](figures/robotd-overview.svg)

たとえば左膝の角度を読む場合、robotd が ID 23 のサーボから現在位置を読み、ラジアンに換算して `robot.state` の `params.joints[3]` に入れます。C++ からは [Client::state()](../../../../sdk/robot/microduck/client.hpp) の戻り値の `joints[3]` を読みます。[バスのデータ配置と全関節の対応](03-robotd-internals.md#03サーボと胴体-imu-を同じバスで読む)も見てください。

## Zenoh に接続するのはどのプロセスか

![二つの通信経路と指令の向き](figures/robotd-zenoh.svg)

- 観測、MCAP 記録、ROS 2 からの指令は、C++ の [duck_bridge](../../../../sdk/robot/microduck/bridge/bridge.cpp) が担います。SIL では robotd コンテナ内で起動し、LWRCL の Zenoh で配信します。実機では `duck bridge deploy` で機体上に常駐させます。SSH 転送を読む `robotd-live` では `--observe` で起動し、動作指令は送りません。
- 自作アプリで制御する場合は、[Zenoh 版 duck_node](../../../../samples/microduck-app/src/transport.cpp) が lwrcl で `/microduck/sdk/cmd_vel` を購読します。出力を有効にした場合に限り、制御関数を通した速度を `robot.move` で渡します。純正向けの stock 版は、この購読をしません。

## SIL と実機観測の構成

```mermaid
flowchart LR
  subgraph SIL["robotd コンテナ · SIL のみ"]
    Body["MuJoCo body_server"] <-->|TCP 127.0.0.1:7801| D["robotd --sim"]
    Motion["起立・速度指令"] --> D
  end
  Body -->|位置の真値| Record
  D -->|robot.state| B["duck_bridge → Zenoh"]
  R["実機の robotd"] -->|Unix ソケットを SSH 転送| B
  B --> Z["rmw_zenoh_cpp → router"]
  Z --> F["foxglove_bridge"]
  F -->|gateway 経由の WSS| L["Lichtblick"]
  Z --> Record["rosbag2 · MCAP"]
  Record --> N["MCAP Navigator"]
```

## セットアップと起動

次のコマンドは、リポジトリ直下から実行します。更新済みのイメージが既にある場合は、`gui` から始めて構いません。`setup` は、KDE のパスワード設定、ローカル CA の登録、依存ソースとモデルの取得、イメージの作成をまとめて行います。

```bash
cd dev-env
./scripts/run-dev setup
./scripts/run-dev gui
```

[KDE](https://127.0.0.1:6443/) の **Microduck robotd SIL** か、Robot Control Center の同じ名前のボタンから、**Stand** または **Walk forward** を選びます。Chrome で Lichtblick が開き、モデル、関節角、胴体角速度、姿勢の四元数のベクトル部、機体位置が表示されます。録画は自動で始まります。終了するときは、起動した端末で Ctrl+C を押すか、Control Center の Stop を使います。終了したら、[MCAP Navigator](https://127.0.0.1:8081/) の **recordings** でファイルを選びます。

ホストの `dev-env/` からも実行できます。デスクトップが起動していれば、ビューアーを開いて IMU の購読を最大 25 秒待ちます。デスクトップがない場合も、シミュレーションと収録は動きます。

```bash
./scripts/run-dev robotd --vx 0.2 --steps 800
```

- `--steps` は、受信する状態通知の件数です。既定値の 0 では、停止するまで続きます。50 Hz で 800 件は約 16 秒に当たります。
- `--vx` は、SIL 専用の前後速度指令です（−0.2〜0.2 m/s、既定 0）。着座から起立する最初の 7 秒はゼロに保ち、そのあとは 100 ms ごとに指令を再送します。転倒検出などは純正制御側が担います。
- `./scripts/run-dev stop` は、収録を終了して関連サービスを停止します。再開するときは、`gui` と希望の SIL を起動します。
- 共有トピックが混ざるのを避けるため、このワークスペースの SDK SIL、純正 SIL、実機観測は同時に起動できません。

## 実機の読み取り

前提として、機体上で `robotd` が稼働していて、SSH 接続先のユーザーが `/run/robotd.sock` に接続できる必要があります。そのうえで、ホストで SSH の Unix ソケット転送を用意します。`user@robot-host` は実際の SSH 接続先に変えてください。機体側が StreamLocal 転送に対応していない場合、この接続方式は使えません。

```bash
mkdir -p -m 700 "$XDG_RUNTIME_DIR/microduck"
ssh -N -o ExitOnForwardFailure=yes -o StreamLocalBindUnlink=yes \
  -L "$XDG_RUNTIME_DIR/microduck/robotd.sock:/run/robotd.sock" user@robot-host
```

転送を維持したまま、ホストの別の端末で `dev-env/` から次のコマンドを実行します。

```bash
./scripts/run-dev robotd-live "$XDG_RUNTIME_DIR/microduck/robotd.sock"
```

実機では、PC 上の duck_bridge が `--observe` で動き、`hello`、`robot.subscribe`、1 Hz の `robot.health` と `robot.mode` だけを送ります。指令トピックを作らず、終了時の速度 0 も送りません。実機に対するトルク操作、速度指令、UART への直接アクセスはしません。ただし、Unix ソケットを読み取り専用でマウントしても、それだけでは RPC は制限されません。信頼できる接続先とコンテナだけを使ってください。通信が切れると duck_bridge は再接続を続けます。転送を復旧すれば、そのまま配信が再開します。

### 機体上で duck_bridge を常駐させる

転送なしで Wi-Fi から見る場合や、ROS 2 ノードから歩かせる場合は、機体に duck_bridge を入れます。純正 Debian 13 と Yocto で同じ aarch64 バイナリを使い、実行に必要なライブラリを同梱します。機体の glibc は 2.38 以上が必要です。

```bash
duck bridge deploy user@robot-host   # ビルド、転送、自己診断、systemd ユーザーサービスの登録
duck bridge status user@robot-host   # logs、stop、start、restart、remove も同じ形
duck record user@robot-host --seconds 30  # /duck_機体ID 以下を MCAP に保存
```

SSH ユーザーは `/run/robotd.sock` を読み書きできる必要があります。足りない場合、deploy は `usermod -aG` の例を出して止まります。duck_bridge は robotd を自分から有効化しません。安全規則は [03 の 05 節](03-robotd-internals.md#05zenoh-に接続する二つの経路) を見てください。

指令トピックは、既定では機体の上のプロセスからだけ受け付けます。PC から直接歩かせる実験には `duck bridge deploy user@robot-host --remote-commands` を使います。同じネットワークの誰でも指令を送れるようになるので、閉じた信頼できるネットワークだけで使ってください。`duck bridge status user@robot-host` の最後の行に受け付け先が出ます。仕組みと限界は [03 の信頼モデル](03-robotd-internals.md#指令を受け付ける相手信頼モデル) にあります。

`duck project deploy` で入れるアプリ（microduck-node-名前.service）は、duck_bridge のトピックだけを使います。

- 起動スクリプトが robotd のソケットの環境変数を消し、ソケットのクライアントもリンクしません。
- ユニットは `RestrictAddressFamilies=AF_INET AF_INET6 AF_NETLINK` で Unix ソケットを禁止し、`NoNewPrivileges`、`LockPersonality`、`RestrictRealtime` も付けます。実機のボードではなく PC 上で、Debian 13（systemd 257）のユーザーユニットで Unix ソケットの作成が拒否され（errno 97）IPv4 の接続は通ること、systemd 255 のユーザーユニットでこの設定の生成アプリが Zenoh で duck_bridge とつながり robotd SIM の機体を歩かせることを確かめました。どのホストやコンテナで試したかの記録は、このリポジトリにはありません。qemu で動かす疑似ボードでは、この制限を外しています（qemu-user は seccomp を扱えないため）。
- アプリは SSH ユーザーと同じユーザーで動きます。そのため、これはプロセスの約束を固めるもので、境界ではありません。同じユーザーで別のプログラムを動かせば、robotd のソケットに接続できます。アプリを境界の外に出すには、root で `robot` グループに属さない専用ユーザーを作り、そのユーザーのユニットとしてアプリを動かします（本 SDK の deploy は対応していません）。
- アプリは 500 ms ごとに生存を記録し、10 秒（起動直後は 15 秒）止まると終了コード 70 で終わります。ユニットの `Restart=on-failure` が 2 秒後に起動し直します。

## 記録と検証

`workspace/microduck/results/recordings/robotd-sil-*` または `workspace/microduck/results/recordings/robotd-hardware-*` に、MCAP と metadata.yaml が生成されます。各メッセージのスタンプには、純正の単調時計 `t_ns` を実時間に換算した値を使います。`t_ns` そのものは生の状態 JSON に残します。

| トピック | 内容 |
|---|---|
| `/microduck/robot_state` | 純正状態の JSON。関節目標、電流、指令、ポリシー、安全状態、制御周期を含む。SIL の電流は負荷の近似値 |
| `/microduck/joint_states` | 15 軸の角度 rad、速度 rad/s、effort に電流 A。robotd が速度や電流を送らない版では空配列 |
| `/microduck/joint_targets`、`/microduck/odom` | 目標関節角と、frame `odom` → `trunk_base` のオドメトリ |
| `/microduck/status`、`/microduck/cmd_vel_applied`、`/microduck/battery` | duck_bridge の状態 JSON、適用速度、1 Hz の電池状態 |
| `/microduck/imu` | 胴体角速度と姿勢。加速度は未提供で共分散の先頭を −1 に設定。IMU がない状態では配信しない |
| `/microduck/base_pose` | 純正オドメトリ位置と IMU 姿勢。IMU 欠測時はオドメトリの yaw のみ使用 |
| `/tf` と `/microduck/model` | duck_bridge が C++ で計算した順運動学と、Python が配信する MJCF のメッシュ。Lichtblick では同じリンク名の URDF を表示 |
| `/microduck/clock` | 状態のスタンプと同じ時刻。シミュレーターの経過時間は `/sim/clock` |
| `/sim/microduck/ground_truth` | SIL 限定。MuJoCo 本体を別途読み出した機体位置と姿勢。状態通知との間に取得時差がある |

同梱の [歩行 MCAP](../../../../samples/microduck/robotd-walk-forward.mcap) では、MuJoCo の x 変位が 0.887 m、純正オドメトリが 1.016 m です。どちらの位置も、着座時を基準とした変位です。テスト環境で確認済みの範囲では、0.10、0.15 m/s の指令ではほぼ前進せず、0.20 m/s で歩行します。指令速度と移動速度は一致しません。[上流のシミュレーション仕様](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/design/simulation.md#L361-L378) でも、MJCF の位置制御と学習時の BAM の差が報告されています。

```bash
./scripts/workspace run --rm --no-deps -T dev python3 -m tools.check_robotd \
  /samples/microduck/robotd-walk-forward.mcap --steps 800 --forward
```

自分の記録を検査するときは、パスを `workspace/microduck/results/recordings/robotd-sil-...` に替えます。この検査は全周期の IMU を要求するので、欠測のある実機ログは不完全と報告されます。`--forward` は SIL 用のオプションで、真値の前進量、転倒状態、前進指令を検査します。

## 実装範囲

[公式ソースの版](../../../../dev-env/config/sources.lock) と [ポリシーの SHA-256](../../../../dev-env/config/robotd-policies.lock) を固定し、[コンテナ](../../../../dev-env/containers/Robotd.Dockerfile) で `robotd` と `robotctl` をビルドします。[SIL](../../../../sdk/sim/microduck/robotd.py) は公式の `body_server` と `robotd --sim` を起動し、[ROS 2 ブリッジ](../../../../sdk/robot/microduck/bridge.py) と [収録処理](../../../../sdk/tools/robotd_session.py) を共用します。[純正実機の構成](02-microduck-internals.md) のうち、OS のブート、実 UART、BLE、音声バンク、持ち上げ検出モデル、カメラ、ToF は、この SIL の検証対象外です。

