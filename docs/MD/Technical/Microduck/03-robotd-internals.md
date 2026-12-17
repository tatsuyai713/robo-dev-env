# 03　robotd の通信と内部処理

## 01　誰がセンサーを読み、誰がサーボを動かすのか

robotd は、機体内の Linux で常駐する Rust 製の制御プロセスです。胴体の姿勢と 15 個の関節の状態を読み、歩行モデルから次の目標角を計算してサーボへ送ります。自作アプリは、機体内の接続窓口に状態を要求し、必要に応じて歩行速度などを渡します。

![図1　機体内の制御と外部観測の境界](figures/robotd-overview.svg)

### 左膝の角度を知りたいとき

左膝のサーボには ID 23 が割り当てられています。robotd がこのサーボも含めてまとめて位置を読み、ラジアンに変換するので、アプリは `robot.state` 通知の `params.joints[3]` を読むだけで済みます。サーボ ID の 23 と、配列の添字の 3 は別の番号です。

### 道具の使い分け

| 目的 | どこに接続するか |
|---|---|
| 純正機に自作アプリを載せる | 機体上の stock 版アプリから `/run/robotd.sock` を開く。 |
| 開発 PC で見る・記録する | duck_bridge が状態を ROS 2 と Zenoh に中継する。実機では機体上、SIM では PC 上で同じソースが動く。 |
| ROS 2 ノードから指令する | duck_bridge が `microduck/cmd_vel` などを robotd の `robot.move` などに変換する。robotd の安全層を通る。 |
| Zenoh 経由で指令を扱う | lwrcl 版の `duck_node` が指令を購読し、制御関数を通して robotd に渡す。 |
| PC で純正制御を試す | `robotd --sim` が MuJoCo を機体として使う。実機への接続は不要。 |

この資料が仕様の基準にしているのは、開発環境が固定する Pollen Robotics の Microduck ソース `7ebe9ae2`、通信 API 78 と、SDK の実装です。出荷機の版や配線、実機での周期は未確認です。サーボの通信仕様と SDK の実行例は、区別して読んでください。

## 02　アプリと robotd の通信仕様

アプリは、Linux の Unix ドメインソケットをストリーム型で開きます。既定のパスは `/run/robotd.sock` です。通信内容は JSON-RPC 2.0 で、JSON を 1 件ごとに改行で区切ります。接続したあとは、同じソケット上で、要求への返答と周期通知の両方を受け取ります。

![図2　購読の開始、応答、通知、指令の順序](figures/robotd-ipc.svg)

### 購読要求と応答を区別する

```json
{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}
```

最初の応答には同じ `id` と `result.accepted` があり、読み込んだポリシー名や利用できない理由が入る場合もあります。そのあとに届く `robot.state` は id のない通知で、データは `params` に入っています。再購読すると、同じ接続の通知頻度が変わります。ただし、50 Hz の制御ループに 100 Hz を要求しても、新しい計測値は増えません。

| メソッド | 方向と意味 |
|---|---|
| `robot.subscribe` | アプリ → robotd。hz を省略すると原則として毎周期通知。 |
| `robot.state` | robotd → アプリ。関節、目標、IMU、制御状態などを通知。 |
| `robot.move` | 前進 vx、左方向 vy は m/s。左旋回を正とする vyaw は rad/s。 |
| `robot.head` | 首 pitch、頭 pitch・yaw・roll を rad で指定。テンプレートは送信しない。 |
| `robot.enable` | ポリシーの動作を切り替える。実機観測クライアントは送信しない。 |

### 左膝を取り出す位置

SDK の `Client::state()` は、改行までの受信データを組み立て、エラー応答であれば例外にします。通知の method が `robot.state` になるまで通常の応答を読み飛ばし、params の中身を返します。したがって、左膝の角度は生の通信では `params.joints[3]`、SDK の戻り値では `s.at("joints").at(3)` になります。

実装は [通信型 duck-ipc-proto](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L4731-L4775)、[要求処理 robotd](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/main.rs#L5508-L5576)、[SDK の client.hpp](../../../../sdk/robot/microduck/client.hpp) にあります。

## 03　サーボと胴体 IMU を同じバスで読む

Radxa Zero 3W 用の設定では `/dev/ttyS2` を使い、1 Mbps の Dynamixel Protocol 2.0 で通信します。接続先は、基板の配線と設定によって変わります。胴体の IMU 基板は Dynamixel 機器と同じ形式で応答するので、サーボとまとめて読めます。

![図3　アドレス124から135の読出し領域。IMUとサーボで解釈が異なる](figures/robotd-packet.svg)

### サーボ 16 台の応答

robotd は、ID 200 の IMU 基板を先頭に、サーボ 15 台と合わせて各 12 バイトを要求します。応答データは合計 192 バイトで、通信ヘッダーなどは別に付きます。Fast Sync Read を使うには、全機器が対応している必要があります。設定で通常の Sync Read に切り替えることもできます。

- 胴体 IMU からは、LSM6DSV16X のジャイロ 3 軸と、姿勢の四元数の x、y、z を受け取ります。そこから w を復元し、取付方向を補正します。通常の 12 バイトに生の加速度は含まれません。
- サーボの応答は、リトルエンディアンで電流、速度、位置を復号します。位置は `2π × count / 4096 − π` rad で、速度は 1 カウントあたり 0.229 rpm を rad/s に変換します。電流は絶対値として扱います。電圧と温度は、別の低頻度の読み出しで取得します。

| 配列の添字 | 機器 ID | 関節の順序 |
|---|---|---|
| 0〜4 | 20〜24 | 左脚の股関節 yaw、roll、pitch、膝、足首 |
| 5〜9 | 30〜34 | 首 pitch、頭 pitch、yaw、roll、口 |
| 10〜14 | 10〜14 | 右脚の股関節 yaw、roll、pitch、膝、足首 |

実装は [bus.rs の read と write](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/bus.rs#L655-L719)、[IMU 復号](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/imu.rs#L1-L60)、[関節名と ID](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L923-L952) にあります。

## 04　歩行指令が関節の目標角に変わるまで

歩行中の robotd は、既定で毎秒 50 回、約 20 ms ごとに制御を更新します。この周期は目標値です。また、アプリから要求が来るたびに全サーボを個別に動かす仕組みではなく、新しい指令と直近のセンサー値を組み合わせて、次の位置目標を計算します。

![図4　通常歩行の閉ループ。次の読出しで実際の応答を確認する](figures/robotd-loop.svg)

### 例として前進速度を指定した場合

`robot.move` の値は、前後・左右・旋回の速度要求として保持されます。純正の制御処理がこの指令を調停・平滑化し、関節角、速度、胴体の角速度、重力方向、前回の行動などと組み合わせます。通常歩行時は、ONNX Runtime で行動を推論します。

| ポリシーの種類 | 観測入力 | 推論出力 | 口の扱い |
|---|---|---|---|
| 従来型の歩行モデル | 61 要素 | 14 軸 | 口の目標は別処理 |
| 口対応モデル | 65 要素 | 15 軸 | 口も含めて推論 |

各関節の目標は、基本的に「基準角 ＋ スケール × 推論出力」で決まります。robotd は非有限値や可動範囲を検査したあと、Sync Write で各軸の目標位置をまとめて送ります。XL330 が内部で位置を追従し、robotd は次の周期に実測値を読み直します。着座、起立、保持などは、通常歩行とは異なる処理を通ります。

### タイムアウトはどの層で働くか

SDK の Zenoh 入力は、最後のコールバックから 250 ms たつと要求速度をゼロにします。この判定が働くのは、アプリが処理を続けているときです。robotd にも指令が途絶えたときの判定があり、既定は 500 ms です。なお、速度要求がゼロになっても、姿勢保持のために関節が動く場合があります。

頭部 IMU は別系統で、機種に応じて tofd または robotd が I²C から取得します。カメラは mediad、距離センサーは tofd が担当します。`robot.state` にある `frames` はセンサーの位置と姿勢で、画像や深度データは含みません。

実装は [純正機のモデルと制御処理](02-microduck-internals.md)、[歩行制御 control.rs](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/control.rs#L810-L983)、純正の設定例の[制御周期](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L96-L103)と[指令が途絶えたときの停止](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L295-L301) にあります。

## 05　Zenoh に接続する二つの経路

以下の `microduck/sdk/…` は相対名です。SIM の完全名には `/sim/`、名前付き Yocto アプリでは `/duck_機体ID/` が付きます。対象の完全名は `duck topic list -t` で確認してください。

純正 robotd 自体は、この構成では Zenoh に直接接続しません。接続を担うのは、C++ の duck_bridge と、lwrcl をリンクした C++ アプリです。duck_bridge は SIM では PC 上の模擬 robotd の隣で、実機では無改造の robotd の隣で、同じソースから動きます。

![図5　緑は観測ブリッジ、青と橙はアプリの配信と指令受信](figures/robotd-zenoh.svg)

### 経路 A　duck_bridge で観測・記録・指令する

[duck_bridge](../../../../sdk/robot/microduck/bridge/bridge.cpp) は robotd に 2 本の接続を開きます。状態用の接続は `hello` と `robot.subscribe` を送り、受け取った `robot.state` を割り当てなしで解析して、全トピックを配信します。指令用の接続は `robot.move` などの送信と、1 Hz の `robot.health` と `robot.mode` を受け持ちます。指令の処理で状態の配信が止まることはありません。

ROS のヘッダー時刻には robotd の `t_ns`（CLOCK_MONOTONIC）を CLOCK_REALTIME に換算した値を入れます。換算値が受信時刻から 1 秒以上ずれた場合は受信時刻を使い、`status` の `bridge.stamp` が `receipt` になります。/tf は C++ 側で 15 関節から計算します。

SIM では `robotd_session.py` が x86_64 版を子プロセスとして起動し、Python 側は表示用メッシュ、SIM 時刻、真値だけを配信します。rosbag2 が MCAP に記録し、Foxglove Bridge がライブデータを WebSocket に変換します。実機では `duck bridge deploy` が aarch64 版を systemd のユーザーサービスとして入れ、`duck live` と `duck record` が Wi-Fi の Zenoh で受け取ります。SSH 転送した実機ソケットを読む `robotd-live` では、PC 上の duck_bridge を `--observe` で起動し、指令トピックを作りません。

### 経路 B　C++ アプリで制御を組み込む

`duck_node` の `transport.cpp` は、lwrcl の ROS 互換 API で状態を配信し、速度指令を購読します。受け取った Twist のうち、linear.x、linear.y、angular.z を制御関数に渡します。初期設定では DUCK_COMMANDS が OFF なので、速度を表示しても robotd へは送りません。stock 版は local.cpp を使い、SDK の Zenoh トピックを生成しません。

### duck_bridge のトピック

名前はノード名前空間からの相対名です。SIM では `/sim/`、実機では `/duck_機体ID12桁/` が付きます。

| トピック | 型 | 方向と内容 |
|---|---|---|
| `microduck/joint_states` | sensor_msgs/JointState | 配信。15 関節の位置・速度。effort は電流 A |
| `microduck/joint_targets` | sensor_msgs/JointState | 配信。robotd の目標関節角 |
| `microduck/imu` | sensor_msgs/Imu | 配信。姿勢と角速度。加速度はないので `linear_acceleration_covariance[0]` が −1 |
| `microduck/odom` | nav_msgs/Odometry | 配信。frame `odom`、child `trunk_base`。twist は odom の差分を胴体座標にしたもの |
| `microduck/base_pose` | geometry_msgs/PoseStamped | 配信。胴体の位置と姿勢 |
| `microduck/cmd_vel_applied` | geometry_msgs/Twist | 配信。robotd が実際に適用した速度（`move.applied`） |
| `microduck/status` | std_msgs/String | 配信 10 Hz。mode、policy、enabled、fallen、limp、picked_up、gain、loop_hz、missed、move_source、limited_by、api_version、motion_blocked、bridge{…} の JSON |
| `microduck/battery` | sensor_msgs/BatteryState | 配信 1 Hz。`robot.health` の電圧と残量。不明なら NaN |
| `microduck/robot_state` | std_msgs/String | 配信。`robot.state` の params をそのまま |
| `microduck/clock`、`tf`、`/diagnostics` | Clock、TFMessage、DiagnosticArray | 配信。時刻、16 個の座標変換、ノード診断 |
| `microduck/cmd_vel`、`microduck/sdk/cmd_vel` | geometry_msgs/Twist | 購読 → `robot.move`。vx ±0.4、vy ±0.3、wz ±1.0 に制限 |
| `microduck/cmd_head` | std_msgs/Float64MultiArray | 購読 → `robot.head`。4 値を関節の可動範囲に制限 |
| `microduck/cmd_mouth` | std_msgs/Float32 | 購読 → `robot.mouth`。0〜1 に制限 |
| `microduck/cmd_skill` | std_msgs/String | 購読 → `robot.do`。robotd が報告したスキル名だけ |
| `microduck/cmd_enable` | std_msgs/Bool | 購読 → `robot.enable`。false の前に速度 0 を送る。true は転倒、持ち上げ、脱力の間は送らない |

Yocto 版のサンプルアプリ（`DUCK_ONBOARD`）は `imu`、`joint_states`、`base_pose`、`tf` を同じ名前空間に配信します。duck_bridge と同時に動かすと、この 4 トピックは配信元が 2 つになります。

BatteryState は Jazzy と同じ型ハッシュで配信するので、rosbag2 と Foxglove で読めます。LWRCL の BatteryState は型が古く、LWRCL アプリからは購読できません。電圧が必要なアプリは `status` か `robot.health` を使ってください。

### duck_bridge の安全規則

規則の判定は [safety.hpp](../../../../sdk/robot/microduck/bridge/safety.hpp) の `Gate` にまとめてあり、単体テスト（test_bridge.cpp）がすべての遷移を確かめます。偽の robotd に実際に届いた要求で確かめる試験は `python3 -m tools.duck_bridge_rules`（23 項目、`python3 -B sdk/test` から実行）です。

1. 実機で robotd を自分から有効化しません。`cmd_enable` を受け取ったときだけ `robot.enable` を送ります。`cmd_enable true` は `fallen`、`picked_up`、`limp` の間は送らず、ログに理由を出します。
2. 新しい `robot.state` がない間は動作指令を転送しません。既定では 200 ms より古い状態を古いとみなします（`--state-timeout-ms` 50〜400、環境変数 `DUCK_BRIDGE_STATE_TIMEOUT_MS`。50 Hz で 3 フレーム分以上）。起動して最初の状態が届くまでも同じです。動いている間に状態が古くなると、速度 0 を 1 回送ります。`safety.picked_up` を含まない状態（古い robotd）では、持ち上げを判定できないので動作を止めたままにします（`safety_unknown`）。
3. `cmd_vel` が 300 ms 途絶えると速度 0 を 1 回送り、そのあとは何も送りません。robotd の 500 ms の deadman より先に止めます。速度 0 の送信に失敗したときは、届くまで 20 ms ごとに送り直します。
4. `picked_up`、`fallen`、`limp` の間は、速度、スキル、頭、口の指令を転送しません。理由は `status.motion_blocked` に出ます。
5. 停止のあと（4 の状態、2 の古い状態、`cmd_enable false`、robotd との再接続）は、原因が消えてから 2 秒（`--holdoff-ms` 500〜30000、環境変数 `DUCK_BRIDGE_HOLDOFF_MS`）待ちます。そのあと、速度 0 の `cmd_vel` を 1 回受け取るか、300 ms 以上途絶えたあとに次の `cmd_vel` を受け取ると再開します（再武装）。途絶えるだけでは再開せず、途絶えたあとの最初の指令はそのまま転送されます。状態を見ずに速度を送り続けるノードは再開できません。`motion_blocked` は待ちの間 `hold_off`、再武装の前 `rearm` です。2 秒の根拠: robotd は持ち上げの停止を最短 0.3 秒続け、手を離して 80 ms で解除します。置いた直後の揺れで持ち上げと解除を繰り返すことがあり、脱力しながらの転倒は約 1 秒かけて進みます。2 秒は、これらが収まるまでの余裕です。待ちの間はスキルも送りません。
6. `cmd_enable false` は速度 0 のあとに送り、動作を止めたままにします（`disabled`）。`cmd_enable true` で解除し、5 の再武装を待ちます。
7. 頭の 4 値は関節の可動範囲（neck_pitch −1.571〜1.047、head_pitch ±1.571、head_yaw ±2.967、head_roll ±0.436 rad、MJCF の値）に、口は 0〜1 に制限します。robotd 自身は ±π にしか制限しません。
8. 終了時（SIGINT、SIGTERM、systemd の停止）は、直前 1 秒以内に 0 でない速度を送っていれば、新しい接続で `hello` のあと速度 0 を送ります。送信は Zenoh を閉じる前に行います。起動の途中で届いた SIGTERM でも終了します。SIGKILL や停止（SIGSTOP）では何も送れないので、最後の指令から 500 ms を過ぎると robotd の deadman が速度の目標を 0 にします。状態の `move.limited_by` に `deadman` が現れ、`move.applied` の速度は徐々に 0 に近づきます。
9. robotd との接続が切れると、100 ms から 2 秒までの間隔で再接続します。ソケットがない間は 20 ms ごとに確認します。
10. 状態の配信は指令の処理を待ちません。
11. 速度指令の送り元は一度に一つです。最初に届いた `cmd_vel` または `sdk/cmd_vel` が 300 ms の間だけ権利を持ち、もう一方は拒否して数えます。LWRCL は送信者を区別できないので、同じトピックに 2 つのノードが送る場合は検出できません。`cmd_vel` の Publisher が 2 つ以上あるときは、警告を出して `bridge.cmd_vel_publishers` に数を出します。
12. 速度は使わない軸を含む 6 成分を検査します。NaN や無限大を含む指令は拒否して `bridge.rejected` に数えます。
13. robotd の `api_version` がブリッジの想定（78）と違うときは、警告を出して `status.api_mismatch` を true にし、転送は続けます。拒否しない理由: 安全判定に使う項目（`safety.picked_up` など）がなければ 2 の規則で止まるので、版の数字より項目の有無で判断する方が確実です。

`status.bridge` には `commands`（`robot_only` か `network`）、`state_timeout_ms`、`holdoff_ms`、`safety_stops`（停止の回数）も出ます。

### 指令を受け付ける相手（信頼モデル）

実機の duck_bridge は、指令トピック（`cmd_vel`、`sdk/cmd_vel`、`cmd_enable`、`cmd_skill`、`cmd_head`、`cmd_mouth`）を**機体の上のプロセスからだけ**受け付けます。状態のトピックは Wi-Fi の PC からも読めます。仕組みは Zenoh 1.10 のアクセス制御で、[duck-peer](../../../../sdk/tools/duck-peer) が機体の全プロセスに設定します。

- 指令のキーへの put と delete は、ループバック（`lo`）以外のリンクから届くと捨てます。Wi-Fi、有線、USB のリンクはすべて拒否側です。
- duck_bridge は `127.0.0.1:7449` で待ち受け、機体のノードはマルチキャスト探索を使わずにそこへ接続します。探索を使うと、ノードがブリッジの Wi-Fi 側の住所を選ぶことがあり、そのリンクは外からのリンクと同じ扱いになるためです。
- 機体の全プロセスが同じ設定を持つので、ノードが外からの指令をブリッジへ中継することもありません。
- `duck bridge deploy HOST --remote-commands`（`duck project deploy APP HOST --remote-commands` も同じ）で配布すると、この制限を外します。同じネットワークの誰でも指令を送れるようになるので、配布時に警告を出します。`duck bridge status` に現在の受け付け先が出ます。

この制限の対象は上記の指令トピックです。**機体上のアプリが購読する目標やセンサー入力は、外部から届きます。** 例えば `mygoalapp` を動かしているときに PC から `microduck/goal` に目標を送ると、機体上のアプリが速度を計算して duck_bridge に送るため、既定の設定でも機体が動きます。信頼できる機器だけが接続するネットワークを使ってください。

### 通信相手と設定の注意点

- 通信の暗号化と認証はありません。状態のトピックは同じネットワークの誰でも読めます。
- 機体にログインできる人とプロセスは、すべて信頼されます（同じ機体上の別ユーザーも含む）。
- 拒否した指令は黙って捨てられ、送った側にはエラーが返りません。
- `ZENOH_CONFIG_OVERRIDE` の書式が壊れていると、Zenoh は警告を出すだけで制限なしで動きます。duck-peer が作る設定は、単体テスト（test_duck_bridge.py の `PeerConfig`）で構文と内容を確かめています。ただし、別のホストから送った指令を Zenoh が実際に捨てることを確かめる自動試験はなく、確かめたのは代わりの環境での手作業の試験だけです（[User 09](../../User/Microduck/09-robot.md)）。
- 新しい指令トピックを足すときは、duck-peer のキー一覧にも足す必要があります。

暗号化と認証が必要な場合は、Zenoh の TLS（`tls/` のリンク）と相互認証（mTLS、`transport/link/tls/enable_mtls`）を使います。機体と PC に証明書を配り、duck-peer の `listen/endpoints` と PC 側の `connect/endpoints` を `tls/住所:ポート` に変えます。本 SDK では試験していません。

### 遅延と CPU（SIM の実測）

`python3 -m tools.duck_bridge_bench latency` を robotd コンテナ内で 30 秒、3 回実行した値です。2026-12-17、x86_64 の開発 PC、負荷平均 3〜35 で測りました。単位は ms で、p50 / p95 / p99 です。

| 区間 | 旧 Python ブリッジ | duck_bridge |
|---|---|---|
| robotd の採取時刻（`t_ns`）→ ブリッジの配信 | 1.03〜1.16 / 1.36〜1.58 / 1.6〜1.9 | 0.71〜1.10 / 1.11〜1.75 / 1.33〜1.94 |
| 配信 → ROS 2 購読者の受信 | 0.12 / 0.25 / 0.32 | 0.11〜0.15 / 0.23〜0.27 / 0.28〜0.32 |
| `t_ns` → ROS 2 購読者の受信 | 1.17〜1.30 / 1.57〜1.75 / 1.87〜2.07 | 0.82〜1.25 / 1.32〜1.95 / 1.57〜2.17 |
| `cmd_vel` の配信 → robotd が次の周期で反映 | 指令経路なし | 約 10 / 19 / 20 |
| ブリッジの CPU（1 コアに対する %） | 6.8〜7.4 | 1.4〜1.9 |

`t_ns` から配信までの大半は robotd 自身の送信待ちで、ブリッジの解析と変換は 1 件あたり約 0.02 ms です。指令の遅延は 50 Hz の制御周期で決まり、ブリッジ内の処理は 0.01 ms 程度です。Zenoh の送信バッチ（最大 1 ms 待つ）を既定で切っており、これを有効にしたままだと配信 → 受信の p95 は約 1.1 ms でした。

安全規則（新しい状態の確認、待ちと再武装、頭の制限）の処理を含めた測定では、CPU は 1.70〜1.97 %、指令の受信 → 書き込みの p50 は 0.011〜0.012 ms、`cmd_vel` → robotd の周期の p50 は 10.6〜11.5 ms です（2026-12-17、ほかの作業で負荷平均 21〜25 のときの値）。

| 確認したいもの | トピックと意味 |
|---|---|
| 観測側が読んだ状態 | `/microduck/robot_state` に通知の params を JSON で保存 |
| 可視化用の計測値 | `/microduck/joint_states` と `/microduck/imu` |
| アプリが読んだ状態 | `microduck/sdk/state` は std_msgs/String に入れた JSON |
| アプリへの入力 | `microduck/sdk/cmd_vel` は geometry_msgs/Twist |

### 片方の経路だけが動く場合

Lichtblick で IMU が見えていても、指令を受信するアプリが動いているとは限りません。実機の `robotd-live` は購読専用で、速度指令を中継しません。実機を ROS 2 から動かすときは、機体上の duck_bridge（`duck bridge deploy`）を使います。指令の経路は、SDK 側の受信、制御関数が返した速度、純正状態の `move.requested` と `move.applied` の順に調べて切り分けます。

実装は [duck_bridge](../../../../sdk/robot/microduck/bridge/bridge.cpp)、[安全規則](../../../../sdk/robot/microduck/bridge/safety.hpp)、[SIM 表示用メッシュ](../../../../sdk/robot/microduck/bridge.py)、[lwrcl 通信](../../../../samples/microduck-app/src/transport.cpp)、[セッション設定](../../../../dev-env/config/zenoh-session.json5) にあります。

## 06　左膝の動きを実際の状態通知から読む

純正 robotd の MuJoCo SIL で収録した `/microduck/robot_state` 151 件を復号した結果です。横軸は最初の通知からの経過秒で、機体側の単調時計 `t_ns` の差を使っています。上段は左膝の実測角と目標角、下段は同じ周期に読んだ胴体の角速度です。

![図6　純正 robotd の SIL 記録。左膝の実測と目標、胴体ジャイロ](figures/robotd-trace.svg)

### 51 件目の通知を分解する

| JSON の params 以下 | 値（丸め） | 読み方 |
|---|---|---|
| `policy` | homing | 初期姿勢へ移行中の記録 |
| `joints[3]` | 1.2957 rad | ID 23 の左膝に相当する模擬関節の角度 |
| `targets[3]` | 1.1984 rad | 同じ左膝に対する目標角 |
| `imu.gyro[2]` | −0.0301 rad/s | 胴体座標の z 軸角速度 |
| `t_ns` の先頭との差 | 0.9986 s | この通知が制御ループ上で採取された時点 |

この時点では、実測角が目標を約 0.0973 rad（約 5.6°）上回っています。ただし、測定と目標更新には順序があるので、この差が同じ通知の目標に対する最終的な追従誤差とは限りません。複数の周期を並べて、変化を見てください。

`velocities` の単位は rad/s、`currents_ma` の単位は mA です。SIL の電流は負荷の近似値です。姿勢の `imu.quat` は w、x、y、z の順です。ROS の四元数では、これを x、y、z、w に対応付けて表示します。

この記録の収録日は 2026-12-13 です。実機の測定データではなく、純正制御プロセスと模擬機体を組み合わせた記録です。

## 07　観測プログラムの接続先

機体上のプログラム、PC からの観測、PC 内のシミュレーションは、同じ RPC を使いますが、接続先がそれぞれ違います。純正機への接続を試す前に、SIL で同じデータ項目を見ておけます。

![図7　機体内の接続、SSH 転送、SIL の接続先](figures/robotd-connect.svg)

### 機体上の C++ から左膝とジャイロを読む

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

このコードは `RobotSDK::microduck` にリンクします。既定の接続先は機体内の `/run/robotd.sock` で、独自のパスを使う場合は `MICRODUCK_SOCKET` で指定します。上のコードは状態を 1 件受信して終了し、動作指令は送りません。

### 接続できないときの確認順

1. ソケットがあるかどうかと、その権限を調べます。SSH ログインに成功しても、Unix ソケットの転送が許可されているとは限りません。
2. `robot.state` が届くかどうかを調べます。IMU フィールドは、未取得のときや、このフィールドを持たない版の robotd では欠ける場合があります。SDK の受信タイムアウトは 5 秒です。
3. 状態が届くようになってから、Zenoh の接続先、ROS_DOMAIN_ID、購読トピックを見直します。既定のルーターは Compose 内部にあるので、実機からは到達できるルーターを別に指定します。

詳しい手順は [実機への配布と SIL](06-microduck-app.md)、[robotd の起動と SSH 転送](04-robotd.md#実機の読み取り)、[受信処理](../../../../sdk/robot/microduck/robotd.py) を見てください。
