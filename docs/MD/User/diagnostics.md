# パッケージの診断を見る

診断トピック `diagnostics`（`diagnostic_msgs/msg/DiagnosticArray`、約 100 ms ごと）を配信するのは、SDK が動かすドライバーとブリッジです。**`project new` で作ったアプリと推論アプリ（S1、Microduck とも）は、自分では診断を配信しません。** ひな形は rclcpp の API だけを使う作りにしているためです。アプリの様子は、アプリ自身のログ（`s1 sim` の終了時の表示や `project logs`）と、ノードとトピックの一覧（`s1 node list --sim`、`s1 topic hz トピック名 --sim` など）で確かめます。下の表のノードが配信する接続数（links）は、Microduck では `duck sim` のアプリにも出ますが、S1 では決まった名前のアプリにしか出ません（[Watchdog と接続数の読み方](#watchdog-と接続数の読み方)）。

| ノード | 動く場所 | 配信する診断 |
|---|---|---|
| `duck_bridge` | Microduck の SIM と機体 | `duck_bridge/watchdog`（robotd との送受信の状況） |
| `microduck_robotd` | Microduck の SIM（`duck sim`、`duck demo`） | `microduck_robotd/watchdog`（robotd のフレームの受信状況）と、`duck sim` で動かしているアプリの `links`（例 `/sim/app_myduck/links`） |
| `robomaster_driver` | S1 の SIM と、PC で動かす S1 のドライバー | 通信状態と、ROS のノード名が `s1_app`、`s1_policy`、`s1_goal_policy` のどれかであるアプリの `links`。`s1` コマンドで起動したアプリはこの名前にならないので、`links` は出ません |

| 実行先 | 診断トピック | 時計 |
|---|---|---|
| MuJoCo、Isaac | `/sim/diagnostics` | 診断は実時間、推論は [SIM 時刻](config.md) |
| S1 実機 | `/s1_シリアル番号/diagnostics` | 実時間 |
| Microduck 実機 | `/duck_機体ID/diagnostics` | 実時間 |

S1 と Microduck の SIM は、どちらも `/sim/diagnostics` に配信します。両方の SIM を同時に動かすと、診断が混ざります（`robomaster_driver` と `duck_bridge` が同じトピックに並びます）。片方ずつ動かしてください。

機体の診断は、機体内と Wi-Fi 上の Zenoh ピアから購読できます。PC では `s1 topic echo /s1_シリアル番号/diagnostics` または `duck topic echo /duck_機体ID/diagnostics` を使います。Lichtblick で見るときは `s1 live` または `duck live`（SIM は `--sim` を付ける）を実行します。Lichtblick との中継もこのコマンドが起動します。

## 標準の ROS 2 コマンドで確認する

ROS 2 Jazzy の `rmw_zenoh_cpp` からも、LWRCL が ROS 2 互換の型で配信するトピックを検出・購読できます。バックエンドの選択だけでは、マルチキャスト探索が無効な設定や、異なるドメインのノードには接続できません。

開発デスクトップの S1 は自動接続です。`s1 topic list` は Wi-Fi 上の実機のトピック（`/s1_シリアル番号/…`）を表示します。SIM のトピック（`/sim/…`）は `--sim` を付けて表示します。

```bash
s1 topic list
s1 topic list --sim
s1 node list --sim
```

Microduck の機体は `duck topic list -t`、PC の SIM は `duck topic list --sim` と `duck topic echo /sim/diagnostics --sim` を使います。例の「機体ID」「シリアル番号」は実際の一覧の値に置き換えます。

S1、Microduck、SIM は ROS 2 の既定ドメイン（0）を使います。`ROS_DOMAIN_ID` の設定は不要です。

## Lichtblick と記録の確認

1. [アプリを作成](quickstart.md) して、`duck sim myduck --live` または `s1 sim myapp --live` を実行します。S1 のアプリ自身の `links` は表示されません。S1 で確かめられるのは `robomaster_driver` の診断です。
2. Lichtblick の **Diagnostics** を開きます。S1 は診断一覧と Diagnostics タブ、Microduck は右下の Diagnostics タブと Details タブで確認できます。必要なら名前に Diagnostics が入ったレイアウトを選択します。
3. 短い試験では MCAP Navigator で記録を開き、アプリの実行区間を再生します。Raw Messages パネルに `/sim/diagnostics` を指定しても確認できます。

同じ ROS ドメインと Zenoh ルーターに接続した端末では `ros2 topic echo /sim/diagnostics` も使えます。S1 のパッケージ試験は専用ルーターを起動するので、通常の別端末では Lichtblick か MCAP を使うと簡単です。

## Watchdog と接続数の読み方

診断を配信するノードごとに `watchdog` が、ドライバーが見張るアプリには `links` が表示されます。たとえば `/sim/duck_bridge/watchdog` は duck_bridge と robotd のやり取りの活動状況、`/sim/app_myduck/links` は ROS の接続状況です。

ドライバーが見張るアプリは、機種で違います。Microduck は `duck sim` で動かしているアプリです。S1 は、ROS のノード名が `s1_app`、`s1_policy`、`s1_goal_policy` のどれかであるアプリだけです。SDK で起動したアプリのノード名は、`s1 sim`、常駐の SIM（`s1 project start NAME --sim`）、実機のどれでも、プロジェクト名の `-` を `_` に置き換えた名前です（ノードを持つプロジェクトは `プロジェクト名_ノード名`。ログの `[myapp]` のような表示も同じ名前です）。この名前は上の 3 つと違うので、S1 では SDK で起動したアプリに `links` は出ません。S1 のアプリが通信できているかは、常駐の SIM では `s1 node list --sim` と `s1 topic hz トピック名 --sim`、`s1 sim`（一時実行。専用の中継を使うので `--sim` の一覧には出ません）では report.json の `counts` と MCAP、どちらもアプリのログで確かめます。

| 項目 | 意味 |
|---|---|
| watchdog | starting または waiting は初回待ち、ok は更新中、stale は更新期限超過 |
| rx_count / tx_count | 主な入力を受け取った回数と出力処理を終えた回数。全トピックの総数や相手の受信確認とは異なります |
| rx_age_ms / tx_age_ms | 最後の更新からの実時間。未受信は unknown |
| limit_ms / trips | 監視期限と期限超過に移った回数。duck_bridge と microduck_robotd は 500 ms |
| linked_nodes / peers | 入出力トピックと相手の型が一致した ROS ノードの数と完全名 |
| upstream_nodes / downstream_nodes | 購読先の配信ノード数と、配信先の購読ノード数 |

接続数はドライバーの診断機能が集計します。送受信の両方に現れる相手も完全名で 1 件に数えます。レコーダーや可視化ノードが購読していれば含めます。自分自身、診断、時計、rosout、parameter_events は除きます。ROS 外のソケットや機体台数は数えません。実際のデータの流れは受信回数と経過時間で確認してください。

診断用 Watchdog は異常を表示します。制御指令は送りません。SIM を一時停止しても実時間で監視するため、入力が止まると STALE になります。S1 ドライバーの通信監視 `/sdk/watchdog` は別に動作します。プロセスの終了後は、そのプロセスからの配信も終了します。

## ユーザーが編集するファイル

| パッケージ | 編集先 |
|---|---|
| S1・Microduck のアプリ（`project new 名前`） | io.yaml と、app.hpp の USER CODE 区画（`App::control()` など） |
| S1・Microduck の推論アプリ（`project new 名前 --from 学習名`） | app.hpp の USER CODE 区画。最初は `policy::step(*this);` |

診断を配信するのは上の表のドライバーとブリッジで、アプリのひな形には診断のコードは入っていません。
