# パッケージの診断を見る

新しく作成した S1 と Microduck のアプリ・推論テンプレートは、ROS 2 接続中に `diagnostic_msgs/msg/DiagnosticArray` を約 100 ms 間隔で配信します。購読者がいないときも有効です。YAML のコメント解除や診断用コードの追加は不要です。

| 実行先 | 診断トピック | 時計 |
|---|---|---|
| MuJoCo、Isaac | `/sim/diagnostics` | 診断は実時間、推論は [SIM 時刻](config.md) |
| S1 実機 | `/s1_シリアル番号/diagnostics` | 実時間 |
| Microduck 実機 | `/duck_機体ID/diagnostics` | 実時間 |

[S1 の新規アプリ](RoboMaster-S1/02-project.md) と [Microduck の機体のアプリ](Microduck/06-deploy.md) の実機診断は、機体内と Wi-Fi 上の Zenoh ピアから購読できます。PC では `s1 topic echo /s1_シリアル番号/diagnostics` または `duck topic echo /duck_機体ID/diagnostics` を使います。Lichtblick には別途ブリッジが必要です。

## 標準の ROS 2 コマンドで確認する

ROS 2 Jazzy の `rmw_zenoh_cpp` からも、LWRCL が ROS 2 互換の型で配信するトピックを検出・購読できます。バックエンドの選択だけでは、マルチキャスト探索が無効な設定や、異なるドメインのノードには接続できません。

開発デスクトップの S1 は自動接続です。以下で実機ごとの名前空間と SIM の `/sim` を確認できます。

```bash
s1 topic list
ros2 node list
ros2 topic list -t
```

Microduck は `duck topic list -t` を使います。例の「機体ID」「シリアル番号」は実際の一覧の値に置き換えます。アプリの診断トピックは、該当するアプリの実行中に確認してください。

S1、Microduck、SIM は ROS 2 の既定ドメイン（0）を使います。`ROS_DOMAIN_ID` の設定は不要です。

## Lichtblick と記録の確認

1. [アプリを作成](quickstart.md) して、`duck sim myduck --live` または `s1 sim myapp --live` を実行します。
2. Lichtblick の **Diagnostics** を開きます。S1 は診断一覧と Diagnostics タブ、Microduck は右下の Diagnostics タブと Details タブで確認できます。以前のレイアウトも残ります。必要なら名前に Diagnostics が入ったレイアウトを選択します。
3. 短い試験では MCAP Navigator で記録を開き、アプリの実行区間を再生します。Raw Messages パネルに `/sim/diagnostics` を指定しても確認できます。

同じ ROS ドメインと Zenoh ルーターに接続した端末では `ros2 topic echo /sim/diagnostics` も使えます。S1 のパッケージ試験は専用ルーターを起動するので、通常の別端末では Lichtblick か MCAP を使うと簡単です。

## Watchdog と接続数の読み方

ノードごとに `watchdog` と `links` が表示されます。たとえば S1 推論の `/sim/s1_goal_policy/watchdog` は推論処理の活動状況、`/sim/s1_goal_policy/links` は ROS の接続状況です。

| 項目 | 意味 |
|---|---|
| watchdog | starting または waiting は初回待ち、ok は更新中、stale は更新期限超過 |
| rx_count / tx_count | 主な入力を受け取った回数と出力処理を終えた回数。全トピックの総数や相手の受信確認とは異なります |
| rx_age_ms / tx_age_ms | 最後の更新からの実時間。未受信は unknown |
| limit_ms / trips | 監視期限と期限超過に移った回数。S1 の通常アプリは 1000 ms、S1 推論は 200 ms、Microduck の通常アプリと推論は 500 ms |
| linked_nodes / peers | 入出力トピックと相手の型が一致した ROS ノードの数と完全名 |
| upstream_nodes / downstream_nodes | 購読先の配信ノード数と、配信先の購読ノード数 |

接続数はアプリの診断機能が集計します。送受信の両方に現れる相手も完全名で 1 件に数えます。レコーダーや可視化ノードが購読していれば含めます。自分自身、診断、時計、rosout、parameter_events は除きます。ROS 外のソケットや機体台数は数えません。実際のデータの流れは受信回数と経過時間で確認してください。

診断用 Watchdog は異常を表示します。制御指令は送りません。SIM を一時停止しても実時間で監視するため、入力が止まると STALE になります。S1 ドライバーの通信監視 `/sdk/watchdog` は別に動作します。プロセスの終了後は、そのプロセスからの配信も終了します。

## ユーザーが編集するファイル

| パッケージ | 編集先 |
|---|---|
| S1・Microduck のアプリ（`project new 名前`） | io.yaml と、app.hpp の USER CODE 区画（`App::control()` など） |
| S1・Microduck の推論アプリ（`project new 名前 --from 学習名`） | app.hpp の USER CODE 区画。最初は `policy::step(*this);` |
| 以前の形式の Microduck の CMake アプリ | src/behavior.cpp の control() |
| 以前の形式の学習パッケージ | control.hpp と [任意信号の設定](signals.md)、signal_control.hpp |

既存のソースは自動で上書きしません。古いアプリは別名で作成し、ユーザー処理だけを移します。S1 推論は元の学習済みモデルから別名で生成します。Microduck 推論は `duck sim` で再生成されます。ROS を起動しないオフライン学習や、ROS 接続を無効にした単体バイナリは対象外です。
