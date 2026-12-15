# 09　Microduck｜LWRCL で機体の制御系を作る

**到達点**　機体内のセンサー読出しから関節目標の書込みまでを自分のコードで管理し、LWRCL Native で指令と計測をつなぎます。SDK の duck_nodes は IMU と 15 軸の入出力、保持、ONNX 推論、記録を接続します。B2 から実機なしで試せます。実機出力は支持台での試験用で、実機検証は済んでいません。

## 制御と通信のアーキテクチャ

![図1　上段が推論、中央が関節への出力、下段が記録。センサー値は次の周期に戻ります。](figures/b-loop.svg)

**図の読み方**　右上の推論結果は、目標角に変換してから左側の機体 I/O に戻します。周期内に完了する必要がある処理は一つの制御ループに集めます。記録や外部通信の遅れが制御を止めないように、ログは別プロセスで保存します。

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

**準備**　ホストのリポジトリ直下で Bash を使います。[開発環境](10-microduck.md) と [Yocto SDK](11-lwrcl-yocto.md) を用意します。モデルと基準記録を用意する場合は [robotd による評価手順](08-microduck-robotd-workflow.md) を利用できます。実機へ進む前に B5 の試験順を確認してください。

## B1. 何を置き換えるか決める

次の 4 つの指定は独立です。**`--backend native` でビルドしただけでは robotd の担当範囲は変わりません。** LWRCL は通信とコールバックを提供します。ONNX の実行、サーボの入出力、停止判断はアプリ側で用意します。

| 指定箇所 | 値 | 決まること |
|---|---|---|
| `sdk/build … --backend` | `native` / `zenoh` | LWRCL の通信方式。SIL と Yocto で共通に使える 2 方式 |
| `sdk/microduck sil … --backend` | `robotd` / `mujoco` | robotd の JSON-RPC を使うか、Python の MuJoCo と JSON Lines で話すか |
| `sdk/microduck deploy/check/run … --transport` | `native` / `zenoh` | Yocto のローカル成果物と機体上の配置先 |
| `sdk/microduck check/run … --backend` | `robotd` / `jsonl` / `direct` | 実機側の機体接続方式。`direct` は独自実装が前提 |

#### 今あるコードで試せるところ

```bash
./sdk/microduck new my_duck
./sdk/build my_duck --target sil --backend native -- \
  -DDUCK_NAME=duck_native -DDUCK_MESSAGING=ON -DDUCK_COMMANDS=OFF -DDUCK_FRAMES=0
./sdk/microduck sil duck_native --backend mujoco --steps 200
./sdk/build my_duck --target yocto --backend native -- \
  -DDUCK_NAME=duck_native -DDUCK_MESSAGING=ON -DDUCK_COMMANDS=OFF -DDUCK_FRAMES=0
./dev-env/scripts/run-dev lwrcl-yocto native duck_native --self-test
```

`new` は初回だけ実行します。上の SIL は [direct.py](../../../../../sdk/sim/microduck/direct.py) が同梱の velstand を読み、MuJoCo を進めます。ここには別途用意した自作モデルは自動で引き継がれません。`--self-test` は通信の初期化とテスト送信までで、機体との通信や ONNX は検査しません。

[テンプレート](../../../../../samples/microduck-app/src/main.cpp) は 15 関節とジャイロを取り出し、[transport.cpp](../../../../../samples/microduck-app/src/transport.cpp) が `/microduck/sdk/state` を String の JSON で配信し、`/microduck/sdk/cmd_vel` を Twist で購読します。[behavior.cpp](../../../../../samples/microduck-app/src/behavior.cpp) は有限値を確認し、指令を前後 ±0.1 m/s、左右 ±0.05 m/s、旋回 ±0.3 rad/s に制限します。250 ms 以上更新されなければ次の処理時にゼロ指令になります。

速度制御を試す段階では **SIL だけ** `-DDUCK_COMMANDS=ON` で再ビルドします。同じコンテナ内の別ノードから Twist を周期送信し、指令を止めてゼロへ戻ることを確認します。送信ノードは別途作成します。Native ではホストの ROS 2 CLI から直接送れません。アプリが指令を担当する試験で `--vx` は併用しません。テンプレートのタイムアウトは `read()` が止まると評価されないため、実機の停止監視には別の仕組みが必要です。

## B2. SDK の関節制御ノードを起動する

リポジトリ直下で実行します。B1 の速度アプリは不要です。最初のコマンドは Native ビルド、CTest、MuJoCo での推論と記録まで実行します。

```bash
./sdk/microduck nodes sil --steps 200
# dev-env/artifacts/walk.onnx に自作モデルを置いた場合
./sdk/microduck nodes sil --steps 200 --model /workspace/artifacts/walk.onnx
./sdk/microduck nodes build --target yocto
./dev-env/scripts/run-lwrcl-yocto native duck_nodes bus --steps 50
```

| SDK 内のファイル | 動作 |
|---|---|
| [joint_io.hpp](../../../../../sdk/robot/microduck/joint_io.hpp) | JointIO、疑似機体、IMU の座標変換、関節の単位と可動範囲 |
| [dynamixel.hpp](../../../../../sdk/robot/microduck/dynamixel.hpp) | UART、CRC、Sync Read / Write、試験台の出力制限 |
| [nodes.cpp](../../../../../sdk/robot/microduck/nodes/nodes.cpp) | bus、hold、policy、record の 4 役を別プロセスで実行 |
| [policy.py](../../../../../sdk/robot/microduck/nodes/policy.py) | duck_policy として配置。観測生成と ONNX の CPU 推論 |
| [sil.py](../../../../../sdk/robot/microduck/nodes/sil.py) | MuJoCo の状態を bus に渡し、目標角を BAM に適用 |

標準モデルは velstand です。自作モデルには float32 の単一入出力、固定形状の 61 → 14 または 65 → 15 を使います。指令がなければ速度はゼロです。首と胴体の追加入力はゼロ、口の指令は閉じた角度です。再帰モデルには別の推論処理が必要です。

**結果の確認**　端末の Accepted と overruns を確認し、`dev-env/artifacts/native-sil-*/trace.jsonl` を保存します。受理率が 95% 未満なら試験は失敗します。受理率だけで歩行性能や実機の周期保証は判断できません。QEMU の例は疑似バスだけを起動するため writes は 0 です。

### 速度指令と関節目標の境界

[Body](../../../../../sdk/robot/microduck/body.hpp) の move は速度指令用です。関節単位の制御では bus が UART を単独で所有し、同じ周期の IMU と関節状態をまとめて配信します。センサーごとに UART を開かないでください。

```text
  Twist → duck_policy → duck_nodes policy ── goal ──→ bus
              ↑                         ← sample ──┘  ↕
              └── 観測と前回行動                   UART または MuJoCo
  record ← sample / goal / trace / health
```

**保持試験**　Yocto の Native ランタイムがある同じ環境で、次の例を実行します。ポートを指定しない場合は疑似関節を使います。hold は最初の有効な関節角を保持します。hold と duck_policy はどちらか一つだけ起動します。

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

**推論試験**　hold の行を `./duck_policy walk.onnx --steps 80 & ctl=$!` に変更します。Python 3、NumPy、ONNX Runtime を対象機に用意し、duck_policy と重みを同じディレクトリに転送します。record の周期数は health の受信数です。センサーが準備できるまで制御器は入力を数えません。

**Zenoh**　ビルド時に `--backend zenoh` を追加できます。SIL の成果物は duck_nodes_zenoh と duck_policy_zenoh です。実機の駆動出力は Native のみです。SIL 自動実行は Native を使います。

## B3. LWRCL の通信と記録項目を決める

bus は JointState を /microduck/joint_states に、姿勢と角速度を Imu として /microduck/imu に送ります。加速度は未取得です。control 以下は String に格納した JSON です。

| トピック | 送信 → 受信 | 保存・検証する項目 |
|---|---|---|
| `/microduck/sdk/cmd_vel` | 行動 → 指令選択 | Twist の linear.x、linear.y、angular.z。受信側で時刻を付ける |
| `/microduck/sdk/state` | B1 のテンプレート専用 | 既存 JSON を保つ場合は joints と imu.gyro が必要 |
| `/microduck/control/sample` | I/O → 推論・記録 | 起動 ID、連番、採取時刻、15 軸角度・速度、姿勢、角速度、電流、電圧、温度、ready |
| `/microduck/control/goal` | 制御 → I/O | session、seq、t_ns、controller、15 軸の targets |
| `/microduck/control/trace` | 推論 → 記録 | モデル SHA、観測、行動、推論時間、目標、速度指令 |
| `/microduck/control/health` | 監視 → 記録 | モード、適用有無、累積書込み数、周期超過数、異常理由 |

同じ機体上では同じ UID、`ROS_DOMAIN_ID`、`LWRCL_IPC_DIR` を合わせます。IPC 用ディレクトリは他ユーザーと共有せず、すべてのプロセスから同じ実体が見えるようにします。別の Docker コンテナの `/tmp` は通常分離されています。同じパス文字列だけでは接続できません。

Native のトピックは既存の ROS 2 レコーダーから直接見えません。機体上で Native の購読ノードが連番付きのローカル記録を書き、PC に必要な項目だけを別の Zenoh プロセスへ渡す構成が一例です。両プロセス間は Unix ソケットなどで定義します。通信方式ごとに別の実行ファイルを作り、既存トピックとの二重配信を避けます。制御スレッドはディスク書込みやネットワーク応答を待たず、記録キュー飽和時は欠落件数を残します。

## B4. 観測・推論・関節目標を 1 周期ずつ検証する

初期の制御周期は学習と同じ 50 Hz、1 周期 20 ms とします。これは目標値です。LWRCL のコールバック到着をそのまま駆動周期にせず、単調時計の絶対期限で動かします。通信のコールバックは最新の検証済み要求を更新し、周期の先頭で一度だけ読み出します。

![図3　期限内に完了した周期と、期限を超えた目標を棄却する周期の例です。](figures/b-timing.svg)

1. **読出し**　同一フレームの関節角、角速度、IMU を取得します。[機体の軸順](../../../../../sdk/robot/microduck/robotd.py) は左脚 5、首と頭 4、口 1、右脚 5 です。ハードウェア ID と配列番号は別に管理します。欠測、時刻逆行、古いフレーム、非有限値を除外します。
2. **観測**　ジャイロは胴体座標 rad/s、関節角は rad、速度は rad/s です。姿勢の四元数を正規化し、世界の下向き単位ベクトルを胴体座標へ回して重力を求めます。内部の wxyz と ROS の xyzw を変換します。関節角から [学習と同じ基準姿勢](../../../../vendor/microduck/duck-control/src/model.rs) を引きます。
3. **推論**　起動時にモデルを読み、入力名・形状・出力名・メタデータを検証してウォームアップします。実行中にモデルファイルを毎回開きません。前回行動は学習時と同じ定義で保存し、初期化時、モデル変更時、異常復帰時に履歴や隠れ状態をリセットします。
4. **変換**　位置目標型のモデルでは基本式は `目標角 = 基準角 + 学習時のスケール × 行動` です。関節別のスケール、口の所有者、遅延やフィルターはモデルに合わせます。legacy の行動 9〜13 を機体 10〜14 に写します。頭の要求は観測に入っているので、推論後に同じ要求を重ねません。
5. **出力**　全軸の有限性、可動域、変化量、姿勢、電流、温度、入力連番と期限を確認します。異常時は未検証の目標を書かず、監視側で定義した停止処理に移ります。古い目標の再送や遅れを取り戻すための連続書込みを避けます。
6. **計測**　同じ連番に採取、推論開始・終了、書込み完了の単調時刻を付けます。推論時間と `書込み完了 − 採取` の p50、p99、最大、20 ms 超過件数を別々に集計します。機体と PC の単調時計を直接引き算しません。

| 観測ブロック（0 始まり、終端を含まない） | legacy | mouth-v1 |
|---|---|---|
| 胴体角速度・重力 | 0:3、3:6 | 0:3、3:6 |
| 基準角との差・関節速度 | 6:20、20:34 | 6:21、21:36 |
| 前回行動 | 34:48 | 36:51 |
| 速度 3、首・頭 4、胴体 6 | 48:61 | 51:64 |
| 口の指令 | なし | 64 |

胴体 6 要素は x、y、z、roll、pitch、yaw の順です。純正互換では x、y、yaw の指令枠はゼロです。実装は [layout.py](../../../../vendor/microduck_rl/src/mjlab_microduck/layout.py) を基準にし、上表をテスト用に使います。純正の robot.state だけでは正確な前回行動と全観測を復元できません。Python 側で観測と行動の対を保存し、同じ入力を C++ に与えて最大絶対差を比較してください。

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

**③ の実装上の注意**　既存の `--backend mujoco` は速度を受けて内部で ONNX を実行します。B2 の sil.py は、状態採取 → 自作推論 → 関節目標 → BAM・物理ステップ → 次の状態、の順で同期します。既存の `Microduck.step()` は内部で推論するため、そのまま呼ぶと自作推論と競合します。純正の robotd SIL と物理モデルが違う場合は、同じ物理モデル上で基準制御器も再測定します。

**⑤ の依存関係**　Yocto の `RobotSDK::lwrcl` は Native の通信とメッセージ型を提供します。独自の C++ 推論には対象 ABI の ONNX Runtime または選定した推論ライブラリを別途組み込み、ヘッダー、リンク先、共有ライブラリ、モデルの転送先を決めます。SDK の `deploy` は実行ファイル 1 本が対象です。モデル、設定、ドライバー、別ノードは個別に配置して SHA-256 を照合します。QEMU での所要時間から実機の期限遵守は判断できません。

## B6. 機体への切替と復旧

B2 でビルドした ARM64 実行ファイルを配置します。check はファイルとランタイムの事前検査です。B2 の疑似バス試験を終えてから UART を使います。

```bash
target=user@robot-host
./sdk/microduck deploy duck_nodes "$target" --target yocto --transport native
./sdk/microduck check duck_nodes "$target" --target yocto --transport native --backend direct
```

機体上では実際のサービス管理方式を確認します。systemd の `robotd.service` を使う構成なら、停止前に `systemctl status robotd` と `systemctl cat robotd` で起動条件と実行ユーザーを確認します。機体を支持して通常の手順で駆動を停止し、他のクライアント、再起動監視、バス所有プロセスを確認してから `sudo systemctl stop robotd` を実行します。停止できない場合やバスを別プロセスが所有している場合は独自 I/O を起動しません。

```bash
# 機体内で実行。TTY は確認済みのデバイス名に設定する
cd ~/.microduck/native/bin
./duck_nodes record --steps 120 > probe.jsonl & rec=$!
sleep 1
./duck_nodes bus --port "${TTY:?}" --mount zero3 --steps 150
wait "$rec"
```

**実機読出し**　IMU の取付に応じて zero3 または beta を選びます。1 Mbps、IMU ID 200、関節 ID 20–24、30–34、10–14 を想定します。読出し中も要求パケットを送ります。位置・トルクへの書込みは既定で無効です。電圧と温度は 25 周期ごとに更新します。機体の型番、電源、校正、[通信仕様](https://emanual.robotis.com/docs/en/dxl/protocol2/)と[レジスター配置の例](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/)を照合してください。

**試験台限定**　Native の bus で有限の steps と `--bench` を指定した場合だけ出力を許可します。初期姿勢から ±0.10 rad、前回目標から ±0.025 rad に制限します。指令断や異常、終了時はトルク解除を要求して読み戻します。通信断、強制終了時は解除を保証できません。転倒を防ぐ支持台、独立した電源遮断手段と監視を用意してください。実機歩行には使えません。

関節制御版はモデル・校正・監視・記録が正常になるまでは読出し専用で起動し、出力許可を独立させます。純正の起立・着座、転倒時の処理、拾い上げ検出、コントローラー連携、状態 RPC は自動では引き継がれません。必要な機能を個別に実装・試験してください。復旧時は独自系の駆動停止、プロセス終了、バス解放を確認し、元が稼働中だった場合に機体上で `sudo systemctl start robotd`、`systemctl status robotd`、`robotctl policy list` の順に確認します。[実機の購読](04-robotd.md#実機の読み取り)が再開できることも確かめます。

## 試験結果の残し方

試行ごとに次の項目をまとめると、モデル変更と制御実装変更を切り分けられます。

- **構成**　試行 ID、基準版か候補版か、robotd / 自作、SIL / 実機、物理モデル、LWRCL 方式、コード版、イメージ ID、校正の版。
- **入力**　モデル SHA-256、タスク、観測レイアウト、起動姿勢、指令時系列、試行時間、実機なら床面・電源条件。
- **結果**　MCAP とログ、歩行区間、前進・横ずれ、転倒と停止の理由、通知間隔、推論時間、期限超過、欠測、関節別の目標差、電流、温度。未計測の項目には「未計測」と記載。
- **次の判断**　モデルだけ変更、制御コードだけ変更、試験条件の見直し、旧構成に復旧のいずれかを記録。一度に複数の条件を変えないようにします。

### 実機切替の確認表

担当者と試行 ID を記入し、確認に使ったログを残します。未確認の項目がある場合は、対応する試験段階に戻ります。

| 確認する項目 | 記録する証拠 | 結果 |
|---|---|---|
| 推論入力の一致 | テスト入力 ID と最大絶対差 | ＿＿＿＿ |
| 関節番号と方向 | 全軸の読出し記録・校正版 | ＿＿＿＿ |
| 制御周期 | 採取から書込みまでの p99 と最大 | ＿＿＿＿ |
| 期限監視 | 遅延した連番と棄却理由 | ＿＿＿＿ |
| 出力停止 | 指令断・プロセス停止時の状態遷移 | ＿＿＿＿ |
| バスの排他 | 所有プロセスと起動条件 | ＿＿＿＿ |
| 純正への復旧 | 再購読した機体状態・モデル名 | ＿＿＿＿ |

**確認例**　推論の平均時間が短くても、書込みが期限を超える場合は採取、推論、通信、書込みを連番で照合します。ログを止めたときだけ改善するなら、記録処理が制御周期を妨げていないか確認します。

関連資料　[robotd の通信と機体 I/O](03-robotd-internals.md) ／ [アプリの作成と転送](06-microduck-app.md) ／ [Native SDK と QEMU](11-lwrcl-yocto.md) ／ [純正機の内部構成](02-microduck-internals.md)

