# 17　共通の推論 API と LWRCL

## io.yaml から生成するアプリ（S1 と Microduck）

```mermaid
flowchart TD
 A["MuJoCo / Isaac Lab"] --> W["PyTorch"]
 W --> O["model.onnx"]
 O --> C["onnx2c"]
 C --> F["model::forward"]
 I["io.yaml"] --> P["policy::observe"]
 P --> F
 F --> M["policy::command"]
 M --> D["Microduck duck_bridge"]
 M --> S["S1 推論トピック"]
```

機種別に学習した PyTorch モデルの推論処理を ONNX に書き出し、onnx2c で C に変換します。生成される `policy.hpp`（[app_io.py](../../../../sdk/policy/app_io.py) の `policy_header`）は、`observe`、`command`、`publish` が両機種で同じで、`step` の中身が機種ごとに違います。

| 関数 | 両機種で共通の動作 |
|---|---|
| `policy::observe(app, x)` | io.yaml の `model.inputs` の順に `x` を埋める。未受信の入力、`timeout_ms` より古い入力、数値でない値があれば false |
| `model::forward(x, y)` | onnx2c が生成した計算（`model.c`）。C の数学関数だけを使う |
| `policy::command(y)` | `model.outputs` の順の `y` から、送るメッセージ（`policy::Command`）を組み立てる |
| `policy::publish(app, out)` | `Command` の各メッセージを、その出力の publisher で送る |
| `policy::step(app)` | 上の 4 つを続けて行う。`app.hpp` の最初のタイマーの関数から呼ぶ。入力や出力が異常なときの動作は下の表 |

| `step` が出会う状態 | S1 | Microduck |
|---|---|---|
| 入力が未受信、`timeout_ms` より古い、数値でない | 呼ばれるたびに、すべての出力を 0 にして送る（送り続ける） | 速度の出力（`velocity`、`cmd_vel`、`wheel_rates`）だけに 0 を 1 回送り、その後は送らない。入力が戻ると推論を再開する |
| モデルの出力に数値でない値がある | すべての出力を 0 にして送る | すべての出力を 0 にして送り、回数を標準エラーに表示する（1 回目と 100 回ごと） |
| duck_bridge が動作を止めている（`microduck/status` の `motion_blocked`） | — | 推論せず、速度の出力だけに 0 を送り続ける。解除されたら推論を再開する |
| `timeout_ms` の既定 | io.yaml に書いた値だけ（ひな形は `default: 200`）。書かなければ古さを調べず、未受信だけを調べる | io.yaml に書かなくても 500 ms（ひな形も `default: 500`） |

Microduck が 0 を 1 回だけ送って止めるのは、古い入力で歩き続けず、送り元の権利をほかのノードに渡すためです。そのあとは duck_bridge が、指令が 300 ms 途絶えたときの停止を受け持ちます。S1 は送り続けます。SIM の目標追従の試験（[sil.py](../../../../sdk/sim/learning/s1/sil.py)）は、オドメトリが止まってから 300 ms 以内に速度 0 が届くことを求めます（[app_io.py](../../../../sdk/policy/app_io.py) の `S1_INPUT_TIMEOUT_MS` のコメント）。

モデルの出力を加工してから送るときは、`app.hpp` で `policy::step(*this);` を次の形に置き換えます（生成された `app.hpp` のコメントと同じ）。この場合、上の表の異常時の動作は自分で書きます。

```cpp
float x[policy::inputs], y[policy::outputs] = {};
if (policy::observe(*this, x)) model::forward(x, y);
y[0] = std::clamp(y[0], -0.05f, 0.05f);
policy::publish(*this, policy::command(y));
```

Microduck のアプリは、`/microduck/odom`（duck_bridge のオドメトリ）や `/microduck/goal` を読み、`/microduck/cmd_vel`、`/microduck/cmd_head`、`/microduck/cmd_mouth` に送ります。速度の適用値は robotd が決めます。duck_bridge は指令が 300 ms 途絶えると速度 0 を送ります。アプリを作るとき（`--from`）に、manifest.json の SHA-256 と model.onnx、reference.npz を照合し、C のモデルが PyTorch と同じ出力になるか（最大差の表示）を確かめます。ビルドしたノードの `--self-test` は、`model_reference.hpp` の入力で同じ照合を行い、rclcpp の初期化の前に終わります。実装は [duck_app_io.py](../../../../sdk/policy/duck_app_io.py) と [signal_io.py](../../../../sdk/policy/signal_io.py) にあります。

## io.yaml から実行ファイルまで

生成するファイル、USER CODE の区画の引き継ぎ、`.bak`、ビルド前の検査（`check_generated`）は [機体プロファイルと共通 CLI](../Robot-SDK.md) の「io.yaml からのコード生成」にあります。ここでは、生成したコードが実行時にどう動くか、`--backend` でビルドの何が変わるかをまとめます。

```mermaid
flowchart TD
  Y["io.yaml"] --> R["signal_io.read と app_io.parse_all で検査"]
  R --> G["app_io.generate_app（Microduck は duck_app_io.generate_app）"]
  G --> F["node.hpp、app.hpp、main.cpp、signals.cmake、推論アプリは policy.hpp"]
  F --> B["sdk/build PROJECT --target ... --backend ..."]
  B -->|"zenoh"| Z["LWRCL Zenoh とリンク。中継なし"]
  B -->|"native、relay あり"| N1["native-build：中継 onboard_relay を先にビルドし、契約の SHA-256 を両方に埋め込む"]
  N1 --> N2["アプリに supervise.cpp を -Wl,--wrap=main で加える"]
  B -->|"native、S1 の ipc_group だけ"| N3["アプリに ipc_group.cpp を加える。中継なし"]
```

### 呼び出しのきっかけ（timers と model.trigger）

- `timers` の各行は、`node.hpp` のコンストラクタで `create_wall_timer` になり、周期ごとに `app.hpp` の同じ名前の関数を呼びます。周期は実時間です。
- 推論アプリでは、最初のタイマーの関数が `policy::step` を呼びます。`model.trigger` があると（既定は `model.inputs` の最初の `odom` か `pose`）、その入力を受信したときに最初のタイマーの関数を呼びます。前回から周期が過ぎていなければ呼ばず（受信間隔の平均の半分を見込んで間引く）、その入力が周期の 1.5 倍より長く届かない間だけ、タイマーが周期ごとに呼びます（`trigger_members`）。`model: {trigger: timer}` と書くと、タイマーだけで呼びます。
- 入力ごとの `on_信号名_` は、購読コールバックが最新値を保存した直後に呼ばれます。

```mermaid
sequenceDiagram
  participant S as odom の購読コールバック
  participant N as node.hpp の control_on_input_
  participant T as 見張りのタイマー
  participant A as app.hpp の control
  S->>N: 受信のたびに呼ぶ
  N->>A: 前回から周期が過ぎていれば呼ぶ
  T->>A: odom が周期の 1.5 倍より遅れている間だけ呼ぶ
  A->>A: step で observe、forward、command、publish を続けて行う
```

### `--backend` で変わるもの

ソースと io.yaml は同じで、変わるのはリンクする LWRCL と、配布物に加わるものです（LWRCL をどこから取るかは [16 の「ビルドが LWRCL を取る場所」](16-lwrcl-images.md#ビルドが-lwrcl-を取る場所)）。

| 方式 | リンクと定義 | 加わるもの |
|---|---|---|
| `zenoh` | LWRCL の Zenoh 版。`ZENOHCXX_ZENOHC` | なし |
| `native` で `relay` あり | LWRCL の Native 版。`LWRCL_NATIVE_IPC=1` | [native-build](../../../../sdk/tools/native-build) が中継 `onboard_relay` をビルドし、[NativeSupervisor.cmake](../../../../sdk/cmake/NativeSupervisor.cmake) がアプリに [supervise.cpp](../../../../sdk/robot/relay/supervise.cpp) を加えて `main` を包む |
| `native` で S1 の `runtime.ipc_group` だけ | 同じ | [RobotSDKConfig.cmake](../../../../sdk/cmake/RobotSDKConfig.cmake) が [ipc_group.cpp](../../../../sdk/robot/relay/ipc_group.cpp) を加え、IPC ディレクトリを `/tmp/s1-native-グループ名` にする |

**中継との契約の照合。** `native-build` は、io.yaml、信号カタログ、`signal_io.py`、`app_io.py`、`sdk/robot/relay/build` の各ファイルの SHA-256 をまとめた値（契約）を作り、中継とアプリの両方に `ROBOT_RELAY_CONTRACT` として埋め込みます。ビルドの途中で io.yaml や契約が変わると止まります。起動時には、アプリの `main` の前に `supervise.cpp` が中継を fork と exec で起動し、中継がパイプに書く `R1:契約` が自分の値と一致したときだけ `main` に進みます。一致しない、または準備できないときは、アプリを起動せず終了コード 70 で終わります。中継が先に終わると、アプリに SIGTERM を送って止めます。

## アプリのスレッドとプロセス

生成したアプリの `main.cpp`（S1 は [s1_app/main.cpp](../../../../sdk/policy/s1_app/main.cpp)、Microduck は [duck_app/main.cpp](../../../../sdk/policy/duck_app/main.cpp)）は、ノード `App` を 1 つ作って `rclcpp::spin(node)` を呼びます。次の図と表は、LWRCL のソース（`dev-env/vendor/lwrcl/lwrcl`）と SDK のコードから読み取れる範囲です。

```mermaid
flowchart TD
  subgraph App["アプリのプロセス"]
    Spin["メインスレッド：rclcpp::spin"]
    ZT["Zenoh のスレッド（zenoh-c）"]
    Q["購読ごとの待ち行列（depth 件）"]
    WD["Microduck だけ：見張りのスレッド"]
    MON["native と relay：中継の終了を待つスレッド"]
  end
  Relay["中継 onboard_relay（子プロセス）"]
  ZT -->|"受信したメッセージを入れる"| Q
  Q -->|"コールバックを実行"| Spin
  Spin -->|"タイマーの関数、on_信号名_、policy::step"| Spin
  MON -.->|"終了を検知"| Relay
  Relay <-->|"Native IPC（共有メモリ）"| Spin
```

| 部分 | 動き | 根拠 |
|---|---|---|
| コールバックとタイマー | 購読のコールバック、`on_信号名_`、タイマーの関数は、すべて `rclcpp::spin` を呼んだメインスレッドで順に実行されます。利用者のコードどうしで排他制御は要りません。1 つの関数が長くかかると、ほかのコールバックとタイマーも待たされます。例外は、自分で `MultiThreadedExecutor` を使うとき（同じ `MutuallyExclusive` グループ（ノードの既定のグループを含む）のコールバックは重ならず、`Reentrant` グループのコールバックは並行に動く。[LWRCL の rclcpp 互換の範囲](21-lwrcl-rclcpp.md#コールバックとスレッド)）、Zenoh 版の `Client::async_send_request(request, callback)` のコールバック（応答を受けた Zenoh のスレッドで実行）、`use_sim_time` の `/clock` の受信（専用スレッド。時刻を進めるだけでユーザーの関数は呼ばない）です | Zenoh 版 `Node::spin`（`zenoh/lwrcl/src/lwrcl.cpp`）、Native 版 `Node::spin`（`native/src/lwrcl.cpp`） |
| Zenoh の受信 | zenoh-c のスレッドが受信し、購読ごとの待ち行列に入れてメインスレッドを起こします。待ち行列は QoS の depth 件までで、あふれると古いものから捨てます | `zenoh/lwrcl/include/subscription.hpp` の `push_message`、`invoke_pending` |
| Native の受信 | 受信用のスレッドはありません。メインスレッドが epoll（eventfd）で通知を待ち、共有メモリのメッセージを取り出してコールバックを呼びます | `native/include/lwrcl.hpp` の `wait_for_events`、`common/include/transport/native_wait_set.hpp` |
| 時計 | 生成したアプリのタイマーは `create_wall_timer`（実時間）で、SIM の時計（`/sim/clock`）には従いません。自作のノードで SIM の時計を使うときの `follow_sim_clock` は、`clock` を通常の購読として受け、メインスレッドで時刻を進めます（下の「SIM の LWRCL ノードと時計」） | [app_io.py](../../../../sdk/policy/app_io.py) の `node_header`、[sim_clock.hpp](../../../../sdk/robot/sim_clock.hpp) |
| Microduck の見張り | `main.cpp` が見張りのスレッドを 1 本作り、`spin` が 10 秒（起動時は 15 秒）進まないと終了コード 70 で終わります | [duck_app/main.cpp](../../../../sdk/policy/duck_app/main.cpp) |
| 中継（Native で relay あり） | `supervise.cpp` が `main` の前に中継を子プロセスとして起動し、終了を待つスレッドを 1 本作ります。中継は親が死ぬと SIGKILL で終わります（`PR_SET_PDEATHSIG`） | [supervise.cpp](../../../../sdk/robot/relay/supervise.cpp) |

**S1 の実機での CPU。** SDK は、ユーザーアプリにも中継にも CPU を指定しません（`sched_setaffinity` を呼ぶのは Launcher と常設ノードだけ。[cpu_placement.h](../../../../sdk/robot/s1/cpu_placement.h)）。中継はアプリから fork するので、アプリと同じ CPU の指定を引き継ぎます。IPC グループのアプリへカラー画像を直接渡す処理（[preview.hpp](../../../../sdk/robot/s1/onboard/preview.hpp) の `NativeCamera`）は、常設ノード `s1_camera` のプロセスの中で動き、`s1_camera` は CPU 3（`S1_MEDIA_CPU`）に置かれます（[onboard/main.cpp](../../../../sdk/robot/s1/onboard/main.cpp)）。プロセスの配置図は [S1 のサービス構成](../RoboMaster-S1/02-s1-services.md) にあります。今の `NativeCamera`、`ipc_group.cpp`、中継の排他の処理は、ソースをまとめ直してから実機で動かしていません。

## rclcpp ノードと機体用の実装

| 実行先 | 入力 | 出力 |
|---|---|---|
| Microduck の io.yaml アプリ（SIM、Yocto、純正 OS） | duck_bridge の /microduck/odom、/microduck/goal | /microduck/cmd_vel、cmd_head、cmd_mouth |
| Microduck 純正 OS | robotd ソケット | robot.move。PC で robot.state を購読 |
| S1 LWRCL SIL | /odom と /rl/goal | /rl/cmd_vel |

S1 の目標追従例では `/rl/cmd_vel` に推論結果を配信します。実機が購読する車体指令 `/cmd_vel` とは別のトピックです。

```cpp
auto node = std::make_shared<rclcpp::Node>("goal_reader");
auto sub = node->create_subscription<geometry_msgs::msg::Twist>(
    "/rl/cmd_vel", 1, [](geometry_msgs::msg::Twist::SharedPtr v) {
        std::cout << v->linear.x << " " << v->linear.y << std::endl;
    });
rclcpp::spin(node);
```

上のコードは初期化後の S1 の購読例です。アプリ固有の処理は生成ファイルの指定された編集区画に記述します。

## 実験と再現性

各学習結果は `workspace/機種名/results/training/学習名/` に保存されます。機種名は `microduck` または `s1` です。両機種の [S1・Microduck の PPO 学習と SIM 検証](../Isaac-PPO.md) では物理エンジン、乱数、並列数、制御周期を併せて確認します。

| ファイル | 確認すること |
|---|---|
| manifest.json、metrics.jsonl | 学習条件、評価、成果物のハッシュと学習経過 |
| io.yaml、model.py、train.py | 入出力、前処理、ネットワークと学習手順 |
| model.onnx、reference.npz | 推論モデルと PyTorch の参照入出力 |
| アプリ側の model.c、model.hpp | ターゲット用にビルドする推論コード |

`s1 results 学習名 --compare 別の学習名` は、独立評価の条件が一致した結果を比較します。

## SIM の LWRCL ノードと時計

SDK が使用する LWRCL の use_sim_time は絶対名 /clock を購読します。SDK の [時刻接続用ヘッダー](../../../../sdk/robot/sim_clock.hpp) は、同じ ROS_TIME の時刻上書き機能を使い、/sim 名前空間内の相対名 clock だけを購読します。use_sim_time の二重指定は避けてください。独自の SIL ノードでは次のように購読を保持します。

```cpp
#include <sim_clock.hpp>

auto node = std::make_shared<rclcpp::Node>("controller", "/sim");
auto source = robot::follow_sim_clock(node);
auto timer = node->create_timer(std::chrono::milliseconds(50), [node] {
    const auto elapsed_ns = node->now().nanoseconds();
    // SIM 内の時間で計算する
});
rclcpp::spin(node);
```

最初の受信まで時刻は 0 です。create_timer は時計が進んだときに実行されます。create_wall_timer は実時間で動きます。時計を配信する物理計算そのものや通信の監視には実時間を使い、時計の受信待ちで物理計算が停止するのを防ぎます。S1 は物理ステップの完了後に、Microduck はボディのシミュレーション時刻から rosgraph_msgs/msg/Clock を配信します。

S1 の標準入出力で `s1 sim drive01` を実行した後、desktop で `/sdk/tests/sim-clock.sh drive01` を実行すると、一時停止と再開を検証できます。独立した ROS ドメインで、時刻を 50、50、99、100 ms と送ったときの累計指令数が 1、1、1、2 になることを確かめます。
