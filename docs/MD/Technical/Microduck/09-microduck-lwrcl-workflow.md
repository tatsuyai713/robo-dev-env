# 09　LWRCL を使った機体制御

名前付きプロジェクトで LWRCL の標準 Zenoh を使う場合は [Yocto 機体内で複数の C++ アプリを動かす](../../User/Microduck/06-deploy.md) を参照してください。

この手順では、機体内のセンサー読出しから関節目標の書込みまでを自分のコードで管理し、指令と計測を LWRCL Native でつなぎます。SDK の duck_nodes は、IMU と 15 軸の入出力、保持、ONNX 推論、記録をつなぐノード群です。B2 からは実機なしで試せます。実機への出力は支持台での試験用で、実機での検証は済んでいません。

## 制御と通信のアーキテクチャ

![図1　上段が推論、中央が関節への出力、下段が記録。センサー値は次の周期に戻ります。](figures/b-loop.svg)

この図では、右上の推論結果を目標角に変換してから、左側の機体 I/O に戻します。周期内に終わらせる必要がある処理は、一つの制御ループに集めます。ログは別プロセスで保存し、記録や外部通信が遅れても制御が止まらないようにします。

| 実装段階 | 誰が推論するか | 誰が関節に出力するか |
|---|---|---|
| 標準アプリと robotd | robotd | robotd |
| 標準アプリと直接 MuJoCo | Python の同梱ポリシー | MuJoCo と BAM |
| SDK の関節制御 | duck_policy | bus と実機 I/O または MuJoCo |

## システム構成と配置

![図2　上段は開発と配備、中段は機体内の制御、下段は制御から独立した計測経路です。](figures/b-system.svg)

| 場所 | 用意するもの | 検証すること |
|---|---|---|
| PC・x86_64 | C++ アプリ、疑似機体、記録の再生、CTest | 軸順、指令の期限、推論の一致 |
| PC・Yocto SDK | ARM64 コンパイラ、Native ヘッダー、対象 ABI の推論ライブラリ | リンクと QEMU 上の通信 |
| 機体・ARM64 | /opt/native-libs、ONNX、校正、機体ドライバー | バスの排他、周期、停止と復旧 |
| 計測 PC | 必要に応じて Zenoh、ROS 2、MCAP | 機体ログとの連番照合、欠落数 |

コマンドは、ホストのリポジトリ直下で Bash から実行します。[開発環境](10-microduck.md) と [Yocto SDK](11-lwrcl-yocto.md) を用意しておいてください。モデルと基準記録を用意する場合は、[robotd による評価手順](08-microduck-robotd-workflow.md) が使えます。実機へ進む前に、B5 の試験順を確かめてください。本文中の `vendor/` へのリンクは、`./dev-env/scripts/prepare-assets microduck` でソースを取得した後に開けるようになります。

## B1. 置き換え範囲

以下の `microduck/sdk/…` は相対名です。SIM の完全名には `/sim/`、名前付き Yocto アプリでは `/duck_機体ID/` が付きます。対象の完全名は `duck topic list -t` で確認してください。

次の 4 つの指定は、互いに独立しています。`--backend native` でビルドしただけでは、robotd の担当範囲は変わりません。LWRCL が提供するのは通信とコールバックで、ONNX の実行、サーボの入出力、停止の判断はアプリ側で用意します。

| 指定箇所 | 値 | 決まること |
|---|---|---|
| `sdk/build … --backend` | `native` / `zenoh` | LWRCL の通信方式。SIL と Yocto で共通に使える 2 方式 |
| `duck sil … --backend` | `robotd` / `mujoco` | robotd の JSON-RPC を使うか、Python の MuJoCo と JSON Lines で話すか |
| `duck deploy/check/run … --transport` | `native` / `zenoh` | Yocto のローカル成果物と機体上の配置先 |
| `duck check/run … --backend` | `robotd` / `jsonl` / `direct` | 実機側の機体接続方式。`direct` は独自実装が前提 |

#### 今あるコードで試せるところ

```bash
duck new my_duck
./sdk/build my_duck --target sil --backend native -- \
  -DDUCK_NAME=duck_native -DDUCK_MESSAGING=ON -DDUCK_COMMANDS=OFF -DDUCK_FRAMES=0
duck sil duck_native --backend mujoco --steps 200
./sdk/build my_duck --target yocto --backend native -- \
  -DDUCK_NAME=duck_native -DDUCK_MESSAGING=ON -DDUCK_COMMANDS=OFF -DDUCK_FRAMES=0
./dev-env/scripts/run-dev lwrcl-yocto native duck_native --self-test
```

`new` を実行するのは初回だけです。上の SIL では、[direct.py](../../../../sdk/sim/microduck/direct.py) が同梱の velstand を読み込んで MuJoCo を進めます。別に用意した自作モデルは、ここには自動では引き継がれません。`--self-test` が行うのは通信の初期化とテスト送信までで、機体との通信や ONNX は検査しません。

[テンプレート](../../../../samples/microduck-app/src/main.cpp) は 15 関節とジャイロを取り出します。[transport.cpp](../../../../samples/microduck-app/src/transport.cpp) は、`microduck/sdk/state` を String の JSON で配信し、`microduck/sdk/cmd_vel` を Twist で購読します。[behavior.cpp](../../../../samples/microduck-app/src/behavior.cpp) は、値が有限であることを確かめたうえで、指令を前後 ±0.1 m/s、左右 ±0.05 m/s、旋回 ±0.3 rad/s に制限します。指令が 250 ms 以上更新されなければ、次の処理のときにゼロ指令になります。

速度制御を試す段階では、SIL だけを `-DDUCK_COMMANDS=ON` で再ビルドします。同じコンテナ内の別ノードから Twist を周期的に送り、送信を止めると指令がゼロへ戻ることを確かめます。送信ノードは別に作る必要があります。Native では、ホストの ROS 2 CLI から直接は送れません。アプリが指令を担当する試験では、`--vx` を併用しないでください。なお、テンプレートのタイムアウトは `read()` が止まると評価されなくなるので、実機の停止監視には別の仕組みが必要です。

## B2. SDK の関節制御ノードを起動する

コマンドはリポジトリ直下で実行します。B1 の速度アプリは要りません。最初のコマンドは、Native ビルド、CTest、MuJoCo での推論と記録までを続けて実行します。

```bash
duck nodes sil --steps 200
# dev-env/artifacts/walk.onnx に自作モデルを置いた場合
duck nodes sil --steps 200 --model /robo-dev-env/dev-env/artifacts/walk.onnx
duck nodes build --target yocto
./dev-env/scripts/run-lwrcl-yocto native duck_nodes bus --steps 50
```

| SDK 内のファイル | 動作 |
|---|---|
| [joint_io.hpp](../../../../sdk/robot/microduck/joint_io.hpp) | JointIO、疑似機体、IMU の座標変換、関節の単位と可動範囲 |
| [dynamixel.hpp](../../../../sdk/robot/microduck/dynamixel.hpp) | UART、CRC、Sync Read / Write、試験台の出力制限 |
| [nodes.cpp](../../../../sdk/robot/microduck/nodes/nodes.cpp) | bus、hold、policy、record の 4 役を別プロセスで実行 |
| [policy.py](../../../../sdk/robot/microduck/nodes/policy.py) | duck_policy として配置。観測生成と ONNX の CPU 推論 |
| [sil.py](../../../../sdk/robot/microduck/nodes/sil.py) | MuJoCo の状態を bus に渡し、目標角を BAM に適用 |

標準モデルは velstand です。自作モデルは、float32 の単一入出力で、固定形状の 61 → 14 または 65 → 15 にします。指令がなければ速度はゼロになります。首と胴体の追加入力はゼロ、口の指令は閉じた角度になります。再帰モデルには別の推論処理が必要です。

結果は、端末に出る Accepted と overruns で確かめ、`workspace/microduck/results/recordings/native-sil-*/trace.jsonl` を保存しておきます。受理率が 95% 未満なら、試験は失敗になります。ただし、受理率だけでは歩行性能も実機での周期保証も判断できません。QEMU の例は疑似バスだけを起動するので、writes は 0 になります。

### 速度指令と関節目標の境界

[Body](../../../../sdk/robot/microduck/body.hpp) の move は速度指令用です。関節単位で制御する場合は、bus が UART を単独で所有し、同じ周期の IMU と関節状態をまとめて配信します。センサーごとに UART を開かないでください。

```text
  Twist → duck_policy → duck_nodes policy ── goal ──→ bus
              ↑                         ← sample ──┘  ↕
              └── 観測と前回行動                   UART または MuJoCo
  record ← sample / goal / trace / health
```

保持試験は、Yocto の Native ランタイムがある同じ環境で、次の例のように実行します。ポートを指定しなければ、疑似関節を使います。hold は、最初に得た有効な関節角を保持します。hold と duck_policy は、どちらか一つだけを起動してください。

```bash
cd ~/.microduck/native/bin
export LWRCL_IPC_DIR="$(mktemp -d)/duck"
./duck_nodes record --steps 90 > trace.jsonl & rec=$!
./duck_nodes hold --steps 80 & ctl=$!
sleep 1
./duck_nodes bus --steps 100
wait "$ctl"
wait "$rec"
```

推論試験では、hold の行を `./duck_policy walk.onnx --steps 80 & ctl=$!` に変えます。対象機に Python 3、NumPy、ONNX Runtime を用意し、duck_policy と重みを同じディレクトリに転送しておきます。record の周期数は、health を受信した数です。センサーの準備ができるまで、制御器は入力を数えません。

Zenoh を使う場合は、ビルド時に `--backend zenoh` を追加します。SIL の成果物は duck_nodes_zenoh と duck_policy_zenoh です。ただし、実機の駆動出力に対応しているのは Native だけで、SIL の自動実行も Native を使います。

## B3. LWRCL の通信と記録項目

bus は、JointState を /microduck/joint_states に、姿勢と角速度を Imu として /microduck/imu に送ります。加速度は取得していません。control 以下のトピックは、String に JSON を入れたものです。

| トピック | 送信 → 受信 | 保存・検証する項目 |
|---|---|---|
| `microduck/sdk/cmd_vel` | 行動 → 指令選択 | Twist の linear.x、linear.y、angular.z。受信側で時刻を付ける |
| `microduck/sdk/state` | B1 のテンプレート専用 | 既存 JSON を保つ場合は joints と imu.gyro が必要 |
| `/microduck/control/sample` | I/O → 推論・記録 | 起動 ID、連番、採取時刻、15 軸角度・速度、姿勢、角速度、電流、電圧、温度、ready |
| `/microduck/control/goal` | 制御 → I/O | session、seq、t_ns、controller、15 軸の targets |
| `/microduck/control/trace` | 推論 → 記録 | モデル SHA、観測、行動、推論時間、目標、速度指令 |
| `/microduck/control/health` | 監視 → 記録 | モード、適用有無、累積書込み数、周期超過数、異常理由 |

同じ機体上のプロセスでは、UID、`ROS_DOMAIN_ID`、`LWRCL_IPC_DIR` をそろえます。IPC 用のディレクトリは他のユーザーと共有せず、すべてのプロセスから同じ実体が見えるようにしてください。別の Docker コンテナの `/tmp` は通常は分離されているので、パスの文字列が同じというだけでは接続できません。

Native のトピックは、既存の ROS 2 レコーダーからは直接見えません。一つの例は、機体上で Native の購読ノードが連番付きのローカル記録を書き、PC に必要な項目だけを別の Zenoh プロセスへ渡す構成です。この二つのプロセスの間は、Unix ソケットなどで定義します。通信方式ごとに別の実行ファイルを作り、既存トピックと二重に配信しないようにします。制御スレッドは、ディスクへの書込みやネットワークの応答を待ちません。記録キューがあふれたときは、欠落した件数を残します。

## B4. 観測・推論・関節目標を 1 周期ずつ検証する

制御周期は、最初は学習と同じ 50 Hz、1 周期 20 ms にします。これは目標値です。LWRCL のコールバックが届いたタイミングをそのまま駆動周期にするのではなく、単調時計の絶対期限で動かします。通信のコールバックは、検証済みの最新の要求を更新するだけにし、要求は周期の先頭で一度だけ読み出します。

![図3　期限内に完了した周期と、期限を超えた目標を棄却する周期の例です。](figures/b-timing.svg)

1. 読出しでは、同じフレームの関節角、角速度、IMU を取得します。[機体の軸順](../../../../sdk/robot/microduck/robotd.py) は、左脚 5、首と頭 4、口 1、右脚 5 の順です。ハードウェア ID と配列番号は別々に管理します。欠測、時刻の逆行、古いフレーム、有限でない値は除外します。
2. 観測では、ジャイロを胴体座標の rad/s、関節角を rad、速度を rad/s で扱います。重力は、姿勢の四元数を正規化し、世界の下向き単位ベクトルを胴体座標へ回して求めます。四元数は、内部の wxyz と ROS の xyzw を変換します。関節角からは [学習と同じ基準姿勢](../../../../dev-env/vendor/microduck/duck-control/src/model.rs) を引きます。
3. 推論では、起動時にモデルを読み、入力名、形状、出力名、メタデータを検証してからウォームアップします。実行中に毎回モデルファイルを開くことはしません。前回行動は学習時と同じ定義で保存し、初期化時、モデル変更時、異常からの復帰時には、履歴や隠れ状態をリセットします。
4. 変換では、位置目標型のモデルなら `目標角 = 基準角 + 学習時のスケール × 行動` が基本の式になります。関節別のスケール、口の所有者、遅延やフィルターは、モデルに合わせます。legacy では、行動 9〜13 を機体 10〜14 に写します。頭の要求は観測に入っているので、推論後に同じ要求を重ねないでください。
5. 出力では、全軸の値が有限であること、可動域、変化量、姿勢、電流、温度、入力の連番と期限を検査します。異常があれば、未検証の目標は書き込まず、監視側で定義した停止処理に移ります。古い目標を再送したり、遅れを取り戻すために連続で書き込んだりしないでください。
6. 計測では、同じ連番に、採取、推論の開始と終了、書込み完了の単調時刻を付けます。推論時間と `書込み完了 − 採取` について、p50、p99、最大、20 ms を超えた件数を別々に集計します。機体と PC の単調時計を、直接引き算しないでください。

| 観測ブロック（0 始まり、終端を含まない） | legacy | mouth-v1 |
|---|---|---|
| 胴体角速度・重力 | 0:3、3:6 | 0:3、3:6 |
| 基準角との差・関節速度 | 6:20、20:34 | 6:21、21:36 |
| 前回行動 | 34:48 | 36:51 |
| 速度 3、首・頭 4、胴体 6 | 48:61 | 51:64 |
| 口の指令 | なし | 64 |

胴体の 6 要素は x、y、z、roll、pitch、yaw の順です。純正互換では、x、y、yaw の指令枠はゼロです。実装は [layout.py](../../../../dev-env/vendor/microduck_rl/src/mjlab_microduck/layout.py) を基準にし、上の表はテスト用に使ってください。純正の robot.state だけからは、正確な前回行動と全観測を復元できません。そこで、Python 側で観測と行動の対を保存し、同じ入力を C++ に与えて、最大絶対差を比べてください。

## B5. SIL から実機までの試験順

| 段階 | やること | 次へ進む判断 |
|---|---|---|
| ① オフライン | robotd の MCAP を読み、時系列に沿って観測生成。Python と C++ に同じテスト入力を入れる | 軸順、単位、初期値、口の対応、出力差を説明できる |
| ② 通信 | `./dev-env/scripts/check-lwrcl` で Native の別プロセス受信を確認。自作型でも連番を検証 | 処理遅延、重複、欠落を検出し、古い指令を棄却 |
| ③ 関節 SIL | B2 の nodes sil で自作モデルを指定し、各周期の trace と goal を比較 | 推論が 1 回だけで、起立・静止・直進・停止を再現 |
| ④ 故障試験 | 指令断、無効な IMU、古い目標、推論遅延、記録停止、プロセス終了を SIL に注入 | 書込み側の期限監視が働き、正常復帰だけで勝手に再始動しない |
| ⑤ ARM64 | QEMU でライブラリ解決と通信を検査。対象ボードで駆動禁止のままログ再生と時間計測 | 目標周期に対する余裕があり、連続負荷時の最大遅延も説明できる |
| ⑥ 実機読出し | 支持・駆動停止後、純正のバス所有を解除。自作 I/O だけで読出し、純正の軸順と姿勢を比較 | 全軸の向き、原点、IMU、停止手段、復旧方法を確認 |
| ⑦ 制限付き実機 | 書込み禁止で目標を記録した後、支持下で保持、姿勢遷移、短時間の歩行と停止を順に試す | 監視値と停止履歴を保存し、異常時の復旧を確認 |

③ を実装するときは、次の点に注意してください。既存の `--backend mujoco` は、速度を受けて内部で ONNX を実行します。これに対して B2 の sil.py は、状態の採取、自作推論、関節目標、BAM と物理ステップ、次の状態、の順で同期します。既存の `Microduck.step()` は内部で推論するので、そのまま呼ぶと自作推論と競合します。純正の robotd SIL と物理モデルが違う場合は、同じ物理モデルの上で基準制御器も測り直します。

⑤ では、依存するライブラリを自分でそろえる必要があります。Yocto の `RobotSDK::lwrcl` が提供するのは、Native の通信とメッセージ型です。独自の C++ 推論には、対象 ABI の ONNX Runtime か、選んだ推論ライブラリを別に組み込み、ヘッダー、リンク先、共有ライブラリ、モデルの転送先を決めます。SDK の `deploy` が扱うのは実行ファイル 1 本だけです。モデル、設定、ドライバー、別ノードは個別に配置し、SHA-256 を照合してください。QEMU での所要時間からは、実機で期限を守れるかどうかを判断できません。

## B6. 機体への切替と復旧

B2 でビルドした ARM64 実行ファイルを機体に配置します。check が行うのは、ファイルとランタイムの事前検査です。UART を使うのは、B2 の疑似バス試験を終えてからにしてください。

```bash
target=user@robot-host
duck deploy duck_nodes "$target" --target yocto --transport native
duck check duck_nodes "$target" --target yocto --transport native --backend direct
```

機体上では、実際に使われているサービス管理方式を確かめます。systemd の `robotd.service` を使う構成なら、停止する前に `systemctl status robotd` と `systemctl cat robotd` で起動条件と実行ユーザーを調べます。続いて、機体を支持して通常の手順で駆動を停止し、他のクライアント、再起動監視、バスを所有するプロセスを確かめてから、`sudo systemctl stop robotd` を実行します。robotd を停止できない場合や、バスを別のプロセスが所有している場合は、独自 I/O を起動しないでください。

```bash
# 機体内で実行。TTY は確認済みのデバイス名に設定する
cd ~/.microduck/native/bin
./duck_nodes record --steps 120 > probe.jsonl & rec=$!
sleep 1
./duck_nodes bus --port "${TTY:?}" --mount zero3 --steps 150
wait "$rec"
```

実機から読み出すときは、IMU の取付に応じて zero3 か beta を選びます。想定している構成は、1 Mbps、IMU ID 200、関節 ID 20–24、30–34、10–14 です。読出しの間も、要求パケットは送ります。位置とトルクへの書込みは、既定では無効です。電圧と温度は 25 周期ごとに更新します。機体の型番、電源、校正と、[通信仕様](https://emanual.robotis.com/docs/en/dxl/protocol2/)、[レジスター配置の例](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/)を照合してください。

**関節への出力は試験台での試験に限ります。実機の歩行には使えません。** 出力が許可されるのは、Native の bus で有限の steps と `--bench` を指定した場合だけです。目標は、初期姿勢から ±0.10 rad、前回目標から ±0.025 rad に制限されます。指令が途絶えたとき、異常のとき、終了するときは、トルク解除を要求して読み戻します。ただし、通信断や強制終了のときは、解除を保証できません。転倒を防ぐ支持台と、独立した電源遮断手段、監視を用意してください。

関節制御版は、モデル、校正、監視、記録が正常になるまでは読出し専用で起動し、出力の許可は独立させておきます。純正の起立と着座、転倒時の処理、拾い上げ検出、コントローラー連携、状態 RPC は、自動では引き継がれません。必要な機能は、個別に実装して試験してください。復旧するときは、まず独自系の駆動停止、プロセスの終了、バスの解放を確かめます。そのうえで、元が稼働中だった場合は、機体上で `sudo systemctl start robotd`、`systemctl status robotd`、`robotctl policy list` の順に実行して確かめます。[実機の購読](04-robotd.md#実機の読み取り)を再開できることも確かめてください。

## 試験結果の残し方

試行ごとに次の項目をまとめておくと、挙動の違いがモデルの変更によるものか、制御実装の変更によるものかを切り分けられます。

- 構成として、試行 ID、基準版か候補版か、robotd か自作か、SIL か実機か、物理モデル、LWRCL 方式、コード版、イメージ ID、校正の版を書きます。
- 入力として、モデルの SHA-256、タスク、観測レイアウト、起動姿勢、指令の時系列、試行時間を書きます。実機の場合は、床面と電源の条件も加えます。
- MCAP とログ、歩行区間、前進と横ずれ、転倒と停止の理由、通知間隔、推論時間、期限超過、欠測、関節別の目標差、電流、温度を残します。計測していない項目には「未計測」と書きます。
- 次の判断として、モデルだけを変える、制御コードだけを変える、試験条件を見直す、変更前の構成に戻す、のどれにするかを記録します。一度に複数の条件を変えないようにします。

### 実機切替の確認表

担当者と試行 ID を記入し、確かめるのに使ったログを残します。未確認の項目がある場合は、対応する試験段階に戻ってください。

| 確認する項目 | 記録する証拠 | 結果 |
|---|---|---|
| 推論入力の一致 | テスト入力 ID と最大絶対差 | ＿＿＿＿ |
| 関節番号と方向 | 全軸の読出し記録・校正版 | ＿＿＿＿ |
| 制御周期 | 採取から書込みまでの p99 と最大 | ＿＿＿＿ |
| 期限監視 | 遅延した連番と棄却理由 | ＿＿＿＿ |
| 出力停止 | 指令断・プロセス停止時の状態遷移 | ＿＿＿＿ |
| バスの排他 | 所有プロセスと起動条件 | ＿＿＿＿ |
| 純正への復旧 | 再購読した機体状態・モデル名 | ＿＿＿＿ |

たとえば、推論の平均時間が短いのに書込みが期限を超える場合は、採取、推論、通信、書込みを連番で照合します。ログを止めたときだけ改善するなら、記録処理が制御周期を妨げていないかを調べます。

関連資料　[robotd の通信と機体 I/O](03-robotd-internals.md) ／ [アプリの作成と転送](06-microduck-app.md) ／ [Native SDK と QEMU](11-lwrcl-yocto.md) ／ [純正機の内部構成](02-microduck-internals.md)

