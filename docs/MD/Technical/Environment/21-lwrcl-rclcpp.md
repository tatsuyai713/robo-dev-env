# 21　LWRCL の rclcpp 互換の範囲

アプリは `#include "rclcpp/rclcpp.hpp"` と rclcpp の API で書き、LWRCL（[dev-env/vendor/lwrcl](../../../../dev-env/vendor/lwrcl/README.md)）でビルドします。この章は、LWRCL がどこまで rclcpp と同じに動くか、どこが違うか、何がないかを、ビルドの種類ごとにまとめたものです。API の一覧は LWRCL の [api_specification.md](../../../../dev-env/vendor/lwrcl/docs/api_specification.md) にあります。

## どのビルドで使えるか

この章の API は、サブモジュール `dev-env/vendor/lwrcl` の `c6e3a5c` のものです。ビルド済みのイメージはまだ `642286e` で作ったものですが、`642286e` から `c6e3a5c` への変更は LWRCL の中の作りの整理と Native のグラフの発見の追加なので、次のどのビルドでも同じ API を使えます（[16 の「今の状態」](16-lwrcl-images.md#今の状態2026-年-12-月-20-日に確認)）。

- SIM と SIL（`s1 sim`、`s1 project start --sim`、`duck sim`、`duck project start --sim`）
- S1 の機体用のすべてのビルド（`s1 project build`、`deploy`、`s1 bench`、`--backend native`。Android SDK イメージ `…-642286e-shm1`）
- Microduck の機体用のビルド（`duck project build`、`deploy`。`--backend native` は Yocto Native SDK `wrynose-642286e`）
- `sdk/build lwrcl`、CI の QEMU ジョブ

パラメーター API のメッセージ（`ParameterDescriptor`、`ParameterType`、`IntegerRange`、`FloatingPointRange`、`ListParametersResult`、サービスの `ListParameters`、`DescribeParameters`）は、LWRCL の中の手書きの定義ではなく、データ型パッケージ（`data_types/src/ros-data-types-*`）が生成する `rcl_interfaces` から取ります。`rclcpp.hpp` がこれらの生成ヘッダーを読み込み、プログラムは rclcpp と同じく `rcl_interfaces` のライブラリにリンクします（SDK の CMake のターゲットは自動でリンクします）。

メッセージのライブラリをデスクトップの土台 `robot-kde-base` から取るビルド（SIM、SIL、CI の SIL ジョブ）も同じです。土台の 1.0.2 は同じ LWRCL `642286e` で作ってあり、この `rcl_interfaces` の型を持ちます（LWRCL `2433980` で作った 1.0.1 は持たないので使えません）。詳しくは [16 の「今の状態」](16-lwrcl-images.md#今の状態2026-年-12-月-20-日に確認) にあります。

## 対応している API

LWRCL の Zenoh と Native のバックエンドが rclcpp と同じ形で受け付けるものです。SIM（`--target sil`）は Zenoh、S1 の Native アプリと Microduck の `--backend native` は Native です。

| 分類 | 内容 |
|---|---|
| 初期化と終了 | `rclcpp::init`、`ok`、`shutdown`、`spin`、`spin_some`、`spin_until_future_complete`、`remove_ros_arguments`。`init` は `--ros-args -p`、`--params-file`、`--log-level` を読む |
| ノード | `Node::make_shared`、`rclcpp::Node` からの派生。`get_name()`、`get_namespace()`、`get_fully_qualified_name()` は rclcpp と同じく `const char*` |
| 配信と購読 | `create_publisher`、`create_subscription`。購読のコールバックは `SharedPtr`、`ConstSharedPtr`、`const T&`、`UniquePtr`、それぞれに `const MessageInfo&` を足した形と、`SerializedMessage` を受け取る形。`publish` は `const T&`、`unique_ptr`、借用メッセージ、`SerializedMessage`。型名で作る `create_generic_publisher`、`create_generic_subscription`（Zenoh だけ） |
| サービス | `create_service`（`(request, response)` と `(rmw_request_id_t, request, response)`）、`create_client`、`async_send_request`（`FutureAndRequestId`、`SharedFuture` のコールバック付き、要求付きのコールバック付き）、`remove_pending_request`、`prune_pending_requests`、`prune_requests_older_than`、`wait_for_service`、`service_is_ready`、`get_service_name` |
| タイマーと時刻 | `create_timer`（ROS 時刻、`use_sim_time` に従う。コールバックグループと `autostart`）、`create_wall_timer`、`Time`、`Duration`、`Clock`、`Rate`、`WallRate`、`GenericRate`、`builtin_interfaces::msg::Time` との相互変換 |
| QoS | `KeepLast`、`KeepAll`、`reliable`、`best_effort`、`transient_local`、`SensorDataQoS`、`ClockQoS` などのプリセット。どこまで通信に反映されるかはバックエンドによる |
| パラメーター | 型付きの `declare_parameter<T>`、`declare_parameters`、`get_parameter` の各形、`set_parameters` と `SetParametersResult`、`ParameterDescriptor` の `read_only`、`dynamic_typing`、範囲、設定前後のコールバック |
| ログ | `RCLCPP_{DEBUG,INFO,WARN,ERROR,FATAL}` と、`_ONCE`、`_EXPRESSION`、`_FUNCTION`、`_SKIPFIRST`、`_THROTTLE`、`_SKIPFIRST_THROTTLE`、`_STREAM` の全派生形。`Logger::set_level`、`get_child` |
| Executor | `rclcpp::Executor`、`SingleThreadedExecutor`、`MultiThreadedExecutor`（スレッド数の指定）、`StaticSingleThreadedExecutor`、`experimental::executors::EventsExecutor`、`ExecutorOptions`。`add_node`／`remove_node`、`add_callback_group`／`remove_callback_group`、`spin_once(timeout)`、`spin_some(max)`、`spin_all(max)`、`spin_until_future_complete`（`std::future`、`shared_future`、`FutureAndRequestId`）、`cancel`、`is_spinning` |
| コールバックグループ | `create_callback_group`（`MutuallyExclusive`、`Reentrant`、Executor に自動で加えるかどうか）、`get_default_callback_group`。`MultiThreadedExecutor` では `Reentrant` のコールバックが並列に走り、`MutuallyExclusive` のコールバックは重ならない |
| WaitSet | `WaitSet`、`ThreadSafeWaitSet`、`StaticWaitSet`、`GuardCondition`。購読、ガード条件、タイマーを加えて `wait(timeout)` が `Ready`、`Timeout`、`Empty` を返す |
| その他 | シリアライズ（`rclcpp::Serialization<T>`）、tf2／tf2_ros、`RCLCPP_SMART_PTR_DEFINITIONS` |

## 1 つのプロセスで Zenoh と Native IPC に参加する

rclcpp では、2 つのドメインにまたがるプログラム（`domain_bridge` など）は、ドメインごとに `rclcpp::Context` を作り、ノードを `rclcpp::NodeOptions().context(ctx)` でそれぞれの Context に置きます。LWRCL も同じ書き方を受け付けます。

- ノードは Context のドメイン ID（`InitOptions::set_domain_id`、なければ `ROS_DOMAIN_ID`）に参加する。
- Context の `init()` の引数に rcl の `--ros-args --enclave <名前>` があると、Zenoh のプログラムでも、そのノードは Zenoh ではなく Native IPC のグラフに参加する。`/` はミドルウェアの設定が指すグラフ（Native のプログラムと同じく `LWRCL_NATIVE_CONFIG`、なければ `LWRCL_IPC_DIR`、なければ `/tmp/lwrcl-<uid>`）、ほかの名前はグラフのディレクトリーの元のパス。どちらもディレクトリーの名前の末尾は `-<ドメイン ID>`。
- 同じグラフのノードは 1 つの Native のコンテキストを共有する。借用メッセージ（`borrow_loaned_message`）は Native の共有メモリーに書く。`ConstSharedPtr` か `const T&` で受けたコールバックの中で `publish(*msg)` すると、Native の配信はそのメッセージをコピーせずに渡す（中継で割り当てが増えない）。

```cpp
auto ipc = std::make_shared<rclcpp::Context>();
const char* args[] = {"bridge", "--ros-args", "--enclave", "/"};
ipc->init(4, args);
auto local = std::make_shared<rclcpp::Node>("bridge_ipc", rclcpp::NodeOptions().context(ipc));
rclcpp::executors::SingleThreadedExecutor executor;  // 別のスレッドで spin する
executor.add_node(local);
```

SDK の中継プログラム（[relay.cpp](../../../../sdk/robot/relay/relay.cpp)）と S1 のカメラ（[preview.hpp](../../../../sdk/robot/s1/onboard/preview.hpp) の IPC グループへの配信）はこの書き方です。制限: Zenoh のプログラムの Native IPC のノードは配信と購読だけ（サービス、クライアント、型名で作る配信と購読、パラメーターのサービス、`/clock` はない）。Context を `shutdown()` しても、そのノードの Executor は止まらない（`rclcpp::shutdown()` と `Executor::cancel()` で止まる）。本物の rclcpp では enclave はセキュリティの設定の名前で、セキュリティを使わなければ無視されます。

## rclcpp と違うところ

| 項目 | LWRCL の振る舞い |
|---|---|
| コールバックグループ | Zenoh と Native だけが rclcpp と同じに実行する。他のバックエンドは受け付けるだけで、1 つのノードのコールバックを 1 つずつ実行する。サービスのコールバックはグループに従わず、ノードの排他で 1 つずつ実行する |
| `async_send_request` のコールバック | Native はノードの spin のスレッド、Zenoh は応答を受けたスレッドで呼ぶ（rclcpp は Executor のスレッド） |
| `cancel()` | spin の前に呼ぶと、次の spin がすぐ戻る（rclcpp は spin の外での `cancel()` を無視する） |
| `EventsExecutor`、`StaticSingleThreadedExecutor` | `SingleThreadedExecutor` と同じ実装 |
| QoS のイベント | `event_callbacks`（期限切れ、一致など）、`qos_overriding_options`、`topic_stats_options` は受け付けるが、イベントのコールバックは呼ばない |
| 型名で作る配信と購読 | Zenoh だけ。Native は例外を投げる。型のハッシュは `AMENT_PREFIX_PATH` の型の記述、なければ同じトピックの他のエンドポイントが告げたものを使う。型の付いた購読の `SerializedMessage` のコールバックには、受け取ったメッセージを CDR に直したものを渡す |
| `set_parameters` | 宣言していないパラメーターも作る（rclcpp は `allow_undeclared_parameters` なしでは拒否する） |
| Native の `transient_local` | 後から購読した相手に最後のメッセージを渡すのは、同じプロセスの中だけ |
| ログの printf 形式の引数 | trivially copyable な型だけ。`std::string` を `%s` に渡すとコンパイルエラー（`.c_str()` で渡す） |
| パラメーターの拡張 | Zenoh と Native だけ。Fast DDS、CycloneDDS、RTI Connext、vsomeip、Adaptive AUTOSAR は小さい API のまま（この SDK のビルドはこれらを使わない） |

### コールバックとスレッド

アプリの購読のコールバックとタイマーの関数は、`rclcpp::spin` を呼んだスレッドで順に実行されます。`MultiThreadedExecutor` では、rclcpp と同じく、同じ `MutuallyExclusive` グループ（ノードの既定のグループを含む）のコールバックは同時に走らず、`Reentrant` グループのコールバックと別のグループのコールバックは別々のスレッドで並行に動きます。既定のグループしか持たないノードは、`MultiThreadedExecutor` でも 1 つのスレッドで動きます。生成したアプリのスレッドの構成は [17 の「アプリのスレッドとプロセス」](17-policy-api.md#アプリのスレッドとプロセス) にあります。

### グラフの問い合わせ

| バックエンド | `count_publishers`、`count_subscribers`、`get_topic_names_and_types`、`get_node_names` |
|---|---|
| Zenoh（SIM、S1 と Microduck の Zenoh アプリ） | ROS 2 の liveliness のグラフ全体を読む。`rmw_zenoh_cpp` のノードも数える。`count_services`、`count_clients` もある |
| Native | グラフがない。数は、このプロセスも使っているトピックと型の組についてだけ他のプロセスを含む。名前の一覧はこのプロセスの中だけ |
| DDS 系 | このプロセスのエンティティから答える。`count_subscribers` は自分の配信に一致した購読の数 |

## 対応していないもの

`create_generic_client`、`TypeAdapter`、コンテンツフィルター、ロガーと型の記述のサービス、Topic Statistics、Native での型名で作る配信と購読。Lifecycle ノード、Action、Component、ノードのインターフェースの範囲と違いは [api_specification.md の 8 章](../../../../dev-env/vendor/lwrcl/docs/api_specification.md#8-rclcpp-conformance) にあります。

## ログのレベル

既定のレベルは INFO で、`RCLCPP_DEBUG` は出ません。下げ方は 3 つあります。

| 方法 | 書き方 |
|---|---|
| コマンドライン | `./app --ros-args --log-level debug`、1 つのロガーだけなら `--log-level app_name:=debug` |
| 環境変数 | `LWRCL_LOG_LEVEL=debug`（`debug`、`info`、`warn`、`error`、`fatal`） |
| コード | `node->get_logger().set_level(rclcpp::Logger::Level::Debug);` |

SDK の CLI はアプリを引数なしで起動します。このため、`s1 sim`、`s1 project start`、`duck sim`、`duck project start` から `--ros-args --log-level` は渡せません。

- **S1 の SIM:** `s1 sim` と `s1 project start --sim` は、CLI の環境変数を受け継いでアプリを起動します（[s1_once.py](../../../../sdk/tools/s1_once.py) の `launch`、[s1_sim_units.py](../../../../sdk/tools/s1_sim_units.py) の `environment`）。コードを読む限り、`LWRCL_LOG_LEVEL=debug s1 sim NAME` で DEBUG が出ます（実際には試していません）。
- **Microduck の SIM と機体:** アプリは robotd コンテナの中（`docker exec`）か、機体の systemd のユニット（環境変数は固定）で起動するので、CLI の環境変数は届きません。上の表の「コード」の方法を使います。
- **S1 の機体:** 上の表の「コード」の方法なら、起動のしかたによらず効きます。

## rclcpp 適合試験

[test_rclcpp_conformance.cpp](../../../../dev-env/vendor/lwrcl/test/src/test_rclcpp_conformance.cpp) は、同じ 1 つのソースを本物の rclcpp（ROS 2 Jazzy）と LWRCL の両方でビルドして、結果が同じことを確かめる試験です。初期化と終了、ノード名とロガー名、`std::bind` のコールバックを持つ派生ノード、ログの全派生形とレベル、パラメーター、QoS、配信の各形、購読のコールバックの全形、グラフの問い合わせ、タイマー、サービス、時刻、シリアライズ、Executor とコールバックグループを扱います。

この SDK では [rclcpp_conformance/run.sh](../../../../sdk/tests/rclcpp_conformance/run.sh) が、SIM のビルドと同じくサブモジュールのソースから Zenoh 版と Native 版を作って実行し、ROS 2 Jazzy があれば rclcpp 版も作ります。`RCLCPP_*` に `std::string` を渡すとコンパイルエラーになることも確かめます。`python3 -m unittest discover -s sdk/tests` の [test_rclcpp_conformance.py](../../../../sdk/tests/test_rclcpp_conformance.py) がこれを呼びます。`/opt/zenoh-libs` と `/opt/zenoh` がない環境（CI のランナーなど）では skip になります（[CI の文書](../../../../ci/README.md)）。
