# 03　robotd と duck_bridge の通信仕様

この文書では、robotd（機体のセンサーとサーボを扱う純正の常駐プロセス）とアプリの通信、機体バスの読み書き、duck_bridge（robotd と ROS 2 互換トピックをつなぐ C++ プロセス）のトピックと安全規則を説明します。自作アプリや ROS 2 ノードから機体を扱う人が対象です。純正 OS 全体の構成は [02](02-microduck-internals.md)、SIM と実機観測の構成は [04](04-robotd.md) にあります。

## 01　robotd の役割と接続の窓口

robotd は機体内の Linux で常駐する Rust 製の制御プロセスです。胴体の姿勢と 15 個の関節の状態を読み、歩行モデルで次の目標角を計算してサーボへ送ります。アプリは機体内のソケットで状態を要求し、必要に応じて歩行速度などを渡します。

![図1　機体内の制御と外部観測の境界](figures/robotd-overview.svg)

例として、左膝のサーボには ID 23 が割り当てられています。robotd がこのサーボを含めてまとめて位置を読み、ラジアンに変換するので、アプリは `robot.state` 通知の `params.joints[3]` を読むだけで済みます。サーボ ID の 23 と配列の添字の 3 は別の番号です。

| 目的 | 接続の窓口 |
|---|---|
| 機体上のプログラムが robotd と直接話す | `/run/robotd.sock`（Unix ソケット）。SDK の [client.hpp](../../../../sdk/robot/microduck/client.hpp) |
| PC や ROS 2 ノードで見る・記録する・指令する | duck_bridge が状態を Zenoh に配信し、指令を robotd に中継する（05〜08 節） |
| io.yaml から作ったアプリ | duck_bridge のトピックだけを使う。robotd のソケットは開かない（[06](06-microduck-app.md)） |
| PC で純正制御を試す | `robotd --sim` が MuJoCo の模擬機体（body_server）を機体として使う（[04](04-robotd.md)） |

この資料の基準は、開発環境が固定する Pollen Robotics の Microduck ソース `7ebe9ae2`（通信 API の版 78）と、この SDK の実装です。出荷機の版、配線、実機での周期は未確認です。

## 02　アプリと robotd の通信仕様

アプリは Unix ドメインソケットをストリーム型で開きます。既定のパスは `/run/robotd.sock` です。通信内容は JSON-RPC 2.0 で、JSON を 1 件ごとに改行で区切ります。同じ接続の上で、要求への応答と周期通知の両方を受け取ります。

![図2　購読の開始、応答、通知、指令の順序](figures/robotd-ipc.svg)

```json
{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}
```

最初の応答には同じ `id` と `result.accepted` があり、読み込んだポリシー名や利用できない理由が入る場合もあります。そのあとに届く `robot.state` は id のない通知で、データは `params` に入っています。再購読すると通知の頻度が変わりますが、50 Hz の制御ループに 100 Hz を要求しても新しい計測値は増えません。

| メソッド | 方向と意味 |
|---|---|
| `robot.subscribe` | アプリ → robotd。hz を省略すると原則として毎周期通知 |
| `robot.state` | robotd → アプリ。関節、目標、IMU、制御状態などの通知 |
| `robot.move` | 前進 vx、左方向 vy（m/s）、左旋回を正とする vyaw（rad/s） |
| `robot.head` | 首 pitch、頭 pitch・yaw・roll（rad） |
| `robot.mouth`、`robot.do` | 口の開き（0〜1）、robotd が報告したスキルの実行 |
| `robot.enable` | ポリシーの動作を切り替える |
| `robot.health`、`robot.mode` | 電圧・残量などの健康状態と、動作モード |

SDK の `Client::state()` は改行までの受信データを組み立て、エラー応答なら例外にします。method が `robot.state` の通知が来るまで通常の応答を読み飛ばし、params を返します。左膝の角度は、生の通信では `params.joints[3]`、SDK の戻り値では `s.at("joints").at(3)` です。受信のタイムアウトは 5 秒です。

実装は [通信型 duck-ipc-proto](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L4731-L4775)、[要求処理 robotd](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/main.rs#L5508-L5576)、[client.hpp](../../../../sdk/robot/microduck/client.hpp) にあります。

## 03　サーボと胴体 IMU を同じバスで読む

Radxa Zero 3W 用の設定では `/dev/ttyS2` を使い、1 Mbps の Dynamixel Protocol 2.0 で通信します。接続先は基板の配線と設定によって変わります。胴体の IMU 基板は Dynamixel 機器と同じ形式で応答するので、サーボとまとめて読めます。

![図3　アドレス124から135の読出し領域。IMUとサーボで解釈が異なる](figures/robotd-packet.svg)

robotd は ID 200 の IMU 基板を先頭に、サーボ 15 台と合わせた 16 台から各 12 バイトを要求します。応答データは合計 192 バイトで、通信ヘッダーなどは別に付きます。Fast Sync Read を使うには全機器が対応している必要があり、設定で通常の Sync Read に切り替えられます。

- 胴体 IMU からは、LSM6DSV16X のジャイロ 3 軸と、姿勢の四元数の x、y、z を受け取ります。w を復元し、取付方向を補正します。通常の 12 バイトに生の加速度は含まれません。
- サーボの応答は、リトルエンディアンで電流、速度、位置を復号します。位置は `2π × count / 4096 − π` rad、速度は 1 カウントあたり 0.229 rpm を rad/s に変換します。電流は絶対値です。電圧と温度は別の低頻度の読み出しで取得します。

| 配列の添字 | 機器 ID | 関節の順序 |
|---|---|---|
| 0〜4 | 20〜24 | 左脚の股関節 yaw、roll、pitch、膝、足首 |
| 5〜9 | 30〜34 | 首 pitch、頭 pitch、yaw、roll、口 |
| 10〜14 | 10〜14 | 右脚の股関節 yaw、roll、pitch、膝、足首 |

実装は [bus.rs の read と write](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/bus.rs#L655-L719)、[IMU 復号](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-control/src/imu.rs#L1-L60)、[関節名と ID](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/duck-ipc-proto/src/lib.rs#L923-L952) にあります。

## 04　歩行指令が関節の目標角に変わるまで

歩行中の robotd は、既定で毎秒 50 回（約 20 ms ごと）に制御を更新します。この周期は目標値です。アプリの要求ごとにサーボを動かすのではなく、新しい指令と直近のセンサー値を組み合わせて次の位置目標を計算します。

![図4　通常歩行の閉ループ。次の読出しで実際の応答を確認する](figures/robotd-loop.svg)

`robot.move` の値は、前後・左右・旋回の速度要求として保持されます。純正の制御処理がこの指令を調停・平滑化し、関節角、速度、胴体の角速度、重力方向、前回の行動などと組み合わせて、ONNX Runtime で行動を推論します。

| ポリシーの種類 | 観測入力 | 推論出力 | 口の扱い |
|---|---|---|---|
| 従来型（legacy） | 61 要素 | 14 軸 | 口の目標は別処理 |
| 口対応型（mouth-v1） | 65 要素 | 15 軸 | 口も含めて推論 |

各関節の目標は、基本的に「基準角 ＋ スケール × 推論出力」で決まります。robotd は非有限値を拒否し、目標をサーボの動作範囲（±π）に収めたあと、Sync Write で各軸の目標位置をまとめて送ります。XL330 が内部で位置を追従し、robotd は次の周期に実測値を読み直します。着座、起立、保持などは通常歩行とは別の処理を通ります。

| 指令が途絶えたときの判定 | 時間 | 動作 |
|---|---|---|
| duck_bridge（07 節） | 300 ms | 速度 0 を 1 回送る |
| robotd の deadman | 500 ms | 速度の目標を 0 にする。姿勢保持のため関節は動く場合がある |
| samples/microduck-app の Zenoh 入力 | 250 ms | 要求速度を 0 とみなす（アプリが動いている間だけ） |

頭部 IMU は別系統で、機種に応じて tofd または robotd が I²C から取得します。カメラは mediad、距離センサーは tofd が担当します。`robot.state` の `frames` はセンサーの位置と姿勢で、画像や深度データは含みません。

実装は [control.rs](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/robotd/src/control.rs#L810-L983)、純正の設定例の[制御周期](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L96-L103)と[指令が途絶えたときの停止](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/deploy/robotd.toml#L295-L301) にあります。

## 05　Zenoh に接続する二つの経路

純正 robotd 自体は Zenoh に接続しません。接続を担うのは、C++ の duck_bridge と、LWRCL をリンクした C++ アプリです。

![図5　緑は観測ブリッジ、青と橙はアプリの配信と指令受信](figures/robotd-zenoh.svg)

### 経路 A　duck_bridge で観測・記録・指令する

[duck_bridge](../../../../sdk/robot/microduck/bridge/bridge.cpp) は robotd に 2 本の接続を開きます。状態用の接続は `hello` と `robot.subscribe`（50 Hz）を送り、受け取った `robot.state` を解析して全トピックを配信します。指令用の接続は `robot.move` などの送信と、1 Hz の `robot.health` と `robot.mode` を受け持ちます。指令の処理で状態の配信が止まることはありません。/tf は C++ 側で 15 関節から計算します。

| 動かす場所 | 起動のしかた | 名前空間 |
|---|---|---|
| robotd SIM（PC） | `robotd_session.py` が x86_64 版を robotd コンテナで起動 | `/sim` |
| 機体 | `duck bridge deploy` で aarch64 版を systemd のユーザーサービス `microduck-bridge.service` として登録 | `/duck_機体ID`（`/etc/machine-id` の先頭 12 桁） |
| PC（SSH 転送した実機ソケット） | `run-dev robotd-live` が `--observe` で起動。指令トピックを作らない | なし |

トピック名は名前空間からの相対名です。対象の完全名は `duck topic list -t` で確認します。

### 経路 B　C++ アプリで制御を組み込む

io.yaml から作ったアプリ（[06](06-microduck-app.md)）は経路 A の duck_bridge のトピックを使います。これとは別に、通信サンプル [samples/microduck-app](../../../../samples/microduck-app/src/transport.cpp) の `duck_node` は、LWRCL で状態を配信し、`microduck/sdk/cmd_vel` を購読して制御関数に渡します。CMake の `DUCK_COMMANDS` が既定で OFF なので、速度を表示しても robotd へは送りません。純正機向けの stock 版（`local.cpp`）は Zenoh のトピックを作りません。

## 06　duck_bridge のトピック

| トピック | 型 | 方向と内容 |
|---|---|---|
| `microduck/joint_states` | sensor_msgs/JointState | 配信。15 関節の位置 rad・速度 rad/s。effort は電流 A（mA × 0.001。トルクではない） |
| `microduck/joint_targets` | sensor_msgs/JointState | 配信。robotd の目標関節角 |
| `microduck/imu` | sensor_msgs/Imu | 配信。姿勢（robotd の w,x,y,z を ROS の x,y,z,w に並べ替え）と角速度。加速度はないので `linear_acceleration_covariance[0]` が −1 |
| `microduck/odom` | nav_msgs/Odometry | 配信。frame `odom`、child `trunk_base`。twist は odom の差分を胴体座標にしたもの |
| `microduck/base_pose` | geometry_msgs/PoseStamped | 配信。オドメトリ位置と IMU 姿勢 |
| `microduck/cmd_vel_applied` | geometry_msgs/Twist | 配信。robotd が実際に適用した速度（`move.applied`） |
| `microduck/status` | std_msgs/String | 配信 10 Hz。mode、policy、enabled、fallen、limp、picked_up、gain、loop_hz、missed、move_source、limited_by、api_version、api_mismatch、motion_blocked、bridge{…} の JSON |
| `microduck/battery` | sensor_msgs/BatteryState | 配信 1 Hz。`robot.health` の電圧と残量。不明なら NaN |
| `microduck/robot_state` | std_msgs/String | 配信。`robot.state` の params をそのまま |
| `microduck/clock`、`tf` | Clock、TFMessage | 配信。状態のスタンプと同じ時刻、16 個の座標変換 |
| `/diagnostics` | DiagnosticArray | 配信。ノード診断 |
| `microduck/cmd_vel`、`microduck/sdk/cmd_vel` | geometry_msgs/Twist | 購読 → `robot.move` |
| `microduck/cmd_head` | std_msgs/Float64MultiArray | 購読 → `robot.head`（4 値） |
| `microduck/cmd_mouth` | std_msgs/Float32 | 購読 → `robot.mouth` |
| `microduck/cmd_skill` | std_msgs/String | 購読 → `robot.do`。robotd が報告したスキル名だけ |
| `microduck/cmd_enable` | std_msgs/Bool | 購読 → `robot.enable` |

- ヘッダー時刻には robotd の `t_ns`（CLOCK_MONOTONIC）を CLOCK_REALTIME に換算した値を入れます。受信時刻から 1 秒以上ずれた場合は受信時刻を使い、`status` の `bridge.stamp` が `receipt` になります。元の `t_ns` は `robot_state` に残ります。
- `status.bridge` には、`commands`（`robot_only`、`network`、観測専用では `none`）、`observe_only`、`state_timeout_ms`、`holdoff_ms`、`safety_stops`（停止の回数）、`stamp` なども出ます。
- BatteryState は Jazzy と同じ型ハッシュで配信するので、rosbag2 と Foxglove で読めます。LWRCL の BatteryState は型が古く、LWRCL アプリからは購読できません。電圧が必要なアプリは `status` を使います。
- Yocto サンプル（`DUCK_ONBOARD`）は `imu`、`joint_states`、`base_pose`、`tf` を同じ名前空間に配信します。duck_bridge と同時に動かすと、この 4 トピックは配信元が 2 つになります。

## 07　duck_bridge の安全規則

規則の判定は [safety.hpp](../../../../sdk/robot/microduck/bridge/safety.hpp) の `Gate` にまとめてあり、単体テスト（test_bridge.cpp）が遷移を確かめます。偽の robotd に実際に届いた要求で確かめる試験は [duck_bridge_rules.py](../../../../sdk/tools/duck_bridge_rules.py) で、`python3 -B sdk/test` から実行します。

1. **有効化しない。** robotd を自分から有効化しません。`cmd_enable true` を受け取ったときだけ `robot.enable` を送り、`fallen`、`picked_up`、`limp` の間は送りません。`cmd_enable false` は速度 0 のあとに送り、`cmd_enable true` まで動作を止めます（`disabled`）。
2. **古い状態では止める。** 200 ms より新しい `robot.state` がない間は動作指令を転送しません（`--state-timeout-ms` 50〜400、環境変数 `DUCK_BRIDGE_STATE_TIMEOUT_MS`。50 Hz の 3 フレーム分以上）。起動直後も同じです。動いている間に状態が古くなると速度 0 を 1 回送ります。`safety.picked_up` を含まない状態では持ち上げを判定できないので止めたままにします（`safety_unknown`）。
3. **指令切れで止める。** `cmd_vel` が 300 ms 途絶えると速度 0 を 1 回送り、そのあとは何も送りません。robotd の 500 ms の deadman より先に止めます。速度 0 の送信に失敗したときは、届くまで 20 ms ごとに送り直します。
4. **危険な状態では転送しない。** `picked_up`、`fallen`、`limp` の間は速度、スキル、頭、口の指令を転送しません。理由は `status.motion_blocked` に出ます。
5. **停止のあとは再武装を待つ。** 4 の状態、2 の古い状態、`cmd_enable false`、robotd との再接続で止まったあとは、原因が消えてから 2 秒（`--holdoff-ms` 500〜30000、`DUCK_BRIDGE_HOLDOFF_MS`）待ちます（`motion_blocked` は `hold_off`）。そのあと、速度 0 の `cmd_vel` を 1 回受け取るか、300 ms 以上途絶えたあとに次の `cmd_vel` を受け取ると再開します（それまでは `rearm`）。状態を見ずに速度を送り続けるノードは再開できません。待ちの間はスキルも送りません。2 秒は、持ち上げの検出と解除の繰り返しや、脱力しながらの転倒（約 1 秒）が収まるまでの余裕です。
6. **指令値を検査する。** duck_bridge は Twist の全 6 成分、頭の 4 成分、口の開度を検査します。非有限値や要素数の誤りは拒否し、受理した値はそのまま robotd に渡します。実際の速度と制限理由は robot.state の move.applied と move.limited_by で確認します。robotd を使わない学習 SIM と直接関節制御は各実行環境で範囲を管理します。
7. **送り元は一つ。** 最初に届いた `cmd_vel` または `sdk/cmd_vel` が 300 ms の間だけ権利を持ち、もう一方は拒否して数えます。同じトピックに 2 つのノードが送る場合は検出できません。`cmd_vel` の Publisher が 2 つ以上あると警告を出し、`bridge.cmd_vel_publishers` に数を出します。robotd への送信は最大 100 Hz です。
8. **終了時に止める。** SIGINT、SIGTERM、systemd の停止では、直前 1 秒以内に 0 でない速度を送っていれば、新しい接続で `hello` のあと速度 0 を送ってから終わります。SIGKILL や SIGSTOP では送れないので、最後の指令から 500 ms で robotd の deadman が働き、`move.limited_by` に `deadman` が出ます。
9. **再接続する。** robotd との接続が切れるか 3 秒データが来ないと、100 ms から 2 秒までの間隔で再接続します。ソケットがない間は 20 ms ごとに確認します。状態の配信は指令の処理を待ちません。
10. **版の違いは警告だけ。** robotd の `api_version` が想定（78）と違うと警告を出して `status.api_mismatch` を true にし、転送は続けます。安全判定に使う項目がなければ 2 の規則で止まるためです。


### キーボード操縦（`duck teleop`）と安全規則

`duck teleop` は、PC のキーボードで歩行、頭、口を動かすコマンドです（[robot_teleop.py](../../../../sdk/tools/robot_teleop.py)、[teleop_core.py](../../../../sdk/tools/teleop_core.py)）。使い方は利用者向けの [01-drive の第 6 節](../../User/Microduck/01-drive.md#6キーボードで手動操縦する) にあります。duck_bridge の外から指令を送るだけで、上の規則はすべてそのまま働きます。

- **指令。** `microduck/sdk/cmd_vel`（Twist）を 20 Hz の一定周期で送ります。頭（`microduck/cmd_head`）と口（`microduck/cmd_mouth`）は値が変わったときに 3 回送ります。速さは 4 段階（前進 0.20〜0.40 m/s、旋回 0.3〜1.0 rad/s）で、既定は前進 0.25 m/s です。
- **押している間だけ動く。** キーのくり返し入力が 0.2 秒途切れたら 0 を送ります（最初の押下だけは 0.6 秒待ちます）。0 を送ることで規則 5 の再武装も満たします。
- **終了。** q、Ctrl+C、SIGTERM、SIGHUP、端末を閉じたときは 0 を 3 回送って終わります。SIGKILL では、規則 3 の 300 ms の指令切れで duck_bridge が 0 を送ります。
- **拒否。** 端末がないとき、SIM が動いていないとき、別の `duck teleop` が動いているとき、`microduck/cmd_vel` か `microduck/sdk/cmd_vel` にほかの配信元があるとき、S1 の SIM が `/sim` にあるときは動かしません。実機では、`status` の `bridge.commands` が `network`（`duck bridge deploy --remote-commands` で配置したとき）でなければ拒否します（第 8 節）。`motion_blocked` は日本語にして状態行に出します。
- **持ち手の権利。** 規則 7 により、ほかのノードが `cmd_vel` を送っている間は teleop の指令は拒否されます。teleop は開始時に配信元を数えて、先に拒否します。

SIM で測った値（`sdk/tests/teleop_sim/run.sh duck`）は、W を 5 秒押して約 0.70 m、最後のキー入力から約 0.4〜0.7 秒で停止、走行中の SIGKILL から約 0.5〜0.65 秒で停止です（歩行が止まるまでの惰性を含みます）。実機では未確認です。

## 08　指令の受け付け先と通信の保護

### 指令を受け付ける相手（信頼モデル）

機体の duck_bridge は、指令トピック（`cmd_vel`、`sdk/cmd_vel`、`cmd_enable`、`cmd_skill`、`cmd_head`、`cmd_mouth`）を**機体の上のプロセスからだけ**受け付けます。状態のトピックは Wi-Fi の PC からも読めます。仕組みは Zenoh 1.10 のアクセス制御で、[duck-peer](../../../../sdk/tools/duck-peer) が機体の全プロセスに同じ設定を与えます。

- 指令のキーへの put と delete は、ループバック（`lo`）以外のリンクから届くと捨てます。Wi-Fi、有線、USB のリンクはすべて拒否側です。
- duck_bridge は `127.0.0.1:7449` で待ち受け、機体のノードはマルチキャスト探索を使わずにそこへ接続します。探索を使うと、ノードがブリッジの Wi-Fi 側の住所を選び、外からのリンクと同じ扱いになることがあるためです。
- 機体の全プロセスが同じ設定を持つので、ノードが外からの指令をブリッジへ中継することもありません。
- `duck bridge deploy HOST --remote-commands`（`duck project deploy APP HOST --remote-commands` も同じ）で配布すると、この制限を外します。同じネットワークの誰でも指令を送れるので、配布時に警告を出します。現在の受け付け先は `duck bridge status` に出ます。Native の配布（`--backend native`）では指定できません。

**機体上のアプリが購読する目標やセンサー入力は、外部から届きます。** 例えば目標追従アプリを動かしているときに PC から `microduck/goal` を送ると、機体上のアプリが速度を計算して duck_bridge に送るので、既定の設定でも機体が動きます。

### 制約と注意

- 通信の暗号化と認証はありません。状態は同じネットワークの誰でも読めます。
- 機体にログインできる人とプロセスは、すべて信頼されます（同じ機体の別ユーザーも含む）。
- 拒否した指令は黙って捨てられ、送った側にはエラーが返りません。
- `ZENOH_CONFIG_OVERRIDE` の書式が壊れていると、Zenoh は警告を出すだけで制限なしで動きます。duck-peer の設定は単体テスト（test_duck_bridge.py の `PeerConfig`）で構文と内容を確かめています。別のホストから送った指令を Zenoh が実際に捨てることは、自動試験ではなく機体の代わりの環境での手作業の試験だけで確かめています（[User 09](../../User/Microduck/09-robot.md)）。
- 新しい指令トピックを足すときは、duck-peer のキー一覧にも足す必要があります。

暗号化と認証が必要な場合は、Zenoh の TLS（`tls/` のリンク）と相互認証（mTLS、`transport/link/tls/enable_mtls`）を使います。機体と PC に証明書を配り、duck-peer の `listen/endpoints` と PC 側の `connect/endpoints` を `tls/住所:ポート` に変えます。この SDK では試験していません。

## 09　記録例　左膝の動きを状態通知から読む

純正 robotd の MuJoCo SIL で収録した `/microduck/robot_state` 151 件を復号した結果です。横軸は最初の通知からの経過秒で、機体側の単調時計 `t_ns` の差を使っています。上段は左膝の実測角と目標角、下段は同じ周期に読んだ胴体の角速度です。

![図6　純正 robotd の SIL 記録。左膝の実測と目標、胴体ジャイロ](figures/robotd-trace.svg)

| JSON の params 以下 | 値（丸め） | 読み方 |
|---|---|---|
| `policy` | homing | 初期姿勢へ移行中の記録 |
| `joints[3]` | 1.2957 rad | ID 23 の左膝に相当する模擬関節の角度 |
| `targets[3]` | 1.1984 rad | 同じ左膝に対する目標角 |
| `imu.gyro[2]` | −0.0301 rad/s | 胴体座標の z 軸角速度 |
| `t_ns` の先頭との差 | 0.9986 s | この通知が制御ループ上で採取された時点 |

表は 51 件目の通知です。この時点では実測角が目標を約 0.0973 rad（約 5.6°）上回っています。ただし、測定と目標更新には順序があるので、この差が同じ通知の目標に対する最終的な追従誤差とは限りません。複数の周期を並べて変化を見てください。

`velocities` の単位は rad/s、`currents_ma` の単位は mA です。SIL の電流は負荷の近似値です。`imu.quat` は w、x、y、z の順です。この記録の収録日は 2026-12-13 で、実機の測定ではなく、純正制御プロセスと模擬機体を組み合わせた記録です。
