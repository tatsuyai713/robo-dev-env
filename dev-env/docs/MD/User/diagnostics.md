# パッケージの診断を見る

新しく作成した S1 と Microduck のアプリ・推論テンプレートは、ROS 2 接続中に `diagnostic_msgs/msg/DiagnosticArray` を約 100 ms 間隔で配信します。購読者がいないときも有効です。YAML のコメント解除や診断用コードの追加は不要です。

| 実行先 | 診断トピック | 時計 |
|---|---|---|
| MuJoCo、Isaac | `/sim/diagnostics` | 診断は実時間、推論は [SIM 時刻](config.md) |
| 実機の ROS 2 グラフ | `/diagnostics` | 実時間 |

[S1 の新規アプリ](RoboMaster-S1/02-project.md) と [Microduck の Yocto アプリ](Microduck/06-deploy.md) の実機診断は、機体内と Wi-Fi 上の Zenoh ピアから購読できます。PC では `s1 topic echo /diagnostics` または `duck topic echo /diagnostics` を使います。Lichtblick には別途ブリッジが必要です。

## 標準の ROS 2 コマンドで確認する

ROS 2 Jazzy の `rmw_zenoh_cpp` からも、LWRCL が ROS 2 互換の型で配信するトピックを検出・購読できます。バックエンドの選択だけでは、マルチキャスト探索が無効な設定や、異なるドメインのノードには接続できません。

開発コンテナの新しい Bash で次を実行します。最初の 1 行は ROS 2 環境、Zenoh の peer モード、マルチキャスト探索、実機のドメインを設定します。設定はその端末だけで有効です。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
ros2 topic echo /diagnostics --once
```

Microduck では 1 行目を `source /sdk/tools/peer-ros2.bash duck` に変更します。S1 はドメイン 78、Microduck は 0 を使います。`--no-daemon` は別の通信設定で起動済みの ROS 2 デーモンを使わずに探索します。SIM には別の端末を使ってください。

Wi-Fi のマルチキャストが WSL や Docker の境界を越えない場合、S1 の起動時に表示された Wi-Fi 側のアドレスを `export ROBOT_ZENOH_PEER=192.168.1.23:17678` のように設定し、再度 source します。自動探索に戻すには `unset ROBOT_ZENOH_PEER` を実行して再度 source します。機体の選択操作は通信を分離しないため、同じネットワーク・ドメインの他機体も探索対象になります。

### peer-ros2.bash が変更する設定

`source` は現在の Bash に設定を読み込みます。機体への書き込みやルーターの起動は行いません。設定はその端末と、そこから起動するプロセスに引き継がれます。通常の SIM 用設定に戻すには新しい端末を開きます。

S1 を ROS 2 Jazzy で自動探索する場合、スクリプトを使わず次のコマンドを実行しても同じ接続設定になります。Microduck ではドメイン番号を 0 に変更します。

```bash
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=78
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export ZENOH_ROUTER_CHECK_ATTEMPTS=-1
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=true;scouting/multicast/interface="auto";listen/endpoints=["tcp/0.0.0.0:0"];connect/endpoints=[]'
```

| 設定 | 動作 |
|---|---|
| ROS 2 の setup.bash | ROS 2 のコマンドとライブラリを読み込みます。スクリプトは ROS_DISTRO が設定済みならそのディストリビューションを使い、未設定なら jazzy を使います。 |
| ROS_DOMAIN_ID | S1 は 78、Microduck は 0。機体のノードと同じ ROS 2 ドメインを使います。 |
| RMW_IMPLEMENTATION | ROS 2 の通信に rmw_zenoh_cpp を選びます。 |
| ZENOH_ROUTER_CHECK_ATTEMPTS | −1 にして ROS 2 起動時のルーター確認を省きます。 |
| unset | 別の端末設定から引き継いだ固定ルーターやセッション設定ファイルの指定を解除します。 |
| mode と scouting | peer として参加し、自動選択したネットワークインターフェースでマルチキャスト探索を有効にします。 |
| listen/endpoints | PC 側の全 IPv4 インターフェースで TCP 接続を受け付けます。末尾の 0 は OS が空きポートを選ぶ指定です。信頼できるネットワークで使ってください。 |
| connect/endpoints | 自動探索時は接続先を固定しません。 |

**接続先を直接指定する場合**　スクリプトは `ROBOT_ZENOH_PEER` にホスト名または IPv4 アドレスとポートが設定されていると、自動探索用の設定を次の内容に置き換えます。マルチキャスト探索と PC 側の待ち受けを無効にし、PC から指定先へ TCP で接続します。次のアドレスは例です。

```bash
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=false;listen/endpoints=[];connect/endpoints=["tcp/192.168.1.23:17678"]'
```

**設定を確認するには**　次のコマンドで現在の値を表示できます。

```bash
printenv ROS_DOMAIN_ID RMW_IMPLEMENTATION ZENOH_ROUTER_CHECK_ATTEMPTS ZENOH_CONFIG_OVERRIDE
```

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

接続数は SDK の ROS ブリッジが集計します。送受信の両方に現れる相手も完全名で 1 件に数えます。レコーダーや可視化ノードが購読していれば含めます。自分自身、診断、時計、rosout、parameter_events は除きます。ROS 外のソケットや機体台数は数えません。実際のデータの流れは受信回数と経過時間で確認してください。

診断用 Watchdog は異常を表示します。制御指令は送りません。SIM を一時停止しても実時間で監視するため、入力が止まると STALE になります。S1 ドライバーの通信監視 `/sdk/watchdog` は別に動作します。プロセスの終了後は、そのプロセスからの配信も終了します。

## ユーザーが編集するファイル

| パッケージ | 編集先 |
|---|---|
| S1 アプリ | main.cpp の control()。受け取った JSON から返す文字列を作ります |
| Microduck アプリ | src/behavior.cpp の control() |
| S1・Microduck 推論 | control.hpp と [任意信号の設定](signals.md)、signal_control.hpp |

既存のソースは自動で上書きしません。古いアプリは別名で作成し、ユーザー処理だけを移します。S1 推論は元の学習済みモデルから別名で生成します。Microduck 推論は `duck sim` で再生成されます。ROS を起動しないオフライン学習や、ROS 接続を無効にした単体バイナリは対象外です。
