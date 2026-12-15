# 08　Microduck｜robotd で自作の歩行モデルを評価する

学習した歩行モデルの違いを測るために、純正の制御プログラム robotd と機体の設定を固定します。モデルを交換しても、センサーの読出し、起立、関節目標の出力、転倒時の処理は robotd が担当します。

## 制御と計測のアーキテクチャ

![図1　緑が機体を動かす経路、青が計測経路。下の矢印は SIL でだけ取得できる真値です。](figures/a-loop.svg)

**図の読み方**　robotd は直前の機体状態から次の目標角を計算します。計測側は結果を購読します。シミュレーションでは、robotd が推定した移動量と MuJoCo が保持する実際の移動量を別々に記録できるので、推定のずれを確認できます。

| 手元にあるもの | 開始位置 | 得られるもの |
|---|---|---|
| 学習設定またはチェックポイント | A1 | 正規化を含む ONNX |
| 歩行用 ONNX | A2〜A4 | CPU 検証と robotd SIL の別々の記録 |
| robotd の MCAP | A5 | 関節・姿勢・動作周期の比較 |
| 検証済みモデルと実機 | A6 | 実機記録と純正構成への復旧手順 |

## システム構成とファイルの置き場所

![図2　上段で作った ONNX を中段の SIL で評価し、実機の観測は下段の経路で行います。](figures/a-system.svg)

| 場所 | プロセスと役割 | 読み書きするデータ |
|---|---|---|
| 開発 PC・GPU | microduck-train が PPO 学習とエクスポートを実行 | 学習ログ、model_N.pt、walk.onnx |
| 開発 PC・CPU | dev が BAM 付き MuJoCo で推論を確認 | policy_step、遅延適用後の目標角 |
| robotd コンテナ | body_server と robotd が TCP で接続。状態購読は専用 Unix ソケット | 試験用 TOML、機体状態、真値 |
| 実機 Linux | 純正 robotd が機体バスを所有 | /run/robotd.sock、機体側のモデル |
| 観測 PC | ROS 2 Jazzy、Zenoh、rosbag2、Lichtblick | MCAP、metadata.yaml、metrics.json |

**準備**　コマンドはホストのリポジトリ直下で Bash を使います。[初回セットアップ](10-microduck.md) 後、Docker と保存容量を確認してください。学習には NVIDIA GPU が必要です。既存 ONNX の評価は CPU で進められます。試験ごとに設定・モデル・ログを同じフォルダーに保管します。

## A1. 学習するか、手元の重みを使う

**ONNX がある場合は A2 へ**。既存の mjlab チェックポイントがある場合は下のエクスポートから始めます。ここではゼロ速度で立位を保つ歩行を想定し、歩行と復帰を学ぶ `Mjlab-VelStand-Flat-MicroDuck` を例にします。Compose 既定の `Mjlab-Velocity-Flat-MicroDuck` とはタスクが異なります。[タスク登録](../../../../vendor/microduck_rl/src/mjlab_microduck/tasks/__init__.py) と実際の学習設定を合わせてください。

```bash
ws=./dev-env/scripts/workspace
task=Mjlab-VelStand-Flat-MicroDuck
mkdir -p dev-env/artifacts/microduck-training
./dev-env/scripts/prepare-assets microduck
"$ws" build microduck-train
"$ws" run --rm -T -e WANDB_MODE=offline microduck-train \
  uv run --locked train "$task" --env.scene.num-envs 64 --agent.max-iterations 5
```

5 反復では、環境の初期化、報酬の計算、更新、保存までを確認します。損失や観測に NaN が出る、GPU メモリが足りない、起動したタスク名が異なる場合はここで修正します。本学習では並列環境数を GPU に合わせます。以下の 128 は開始例です。反復上限はタスク設定に従います。

```bash
"$ws" run --rm -T -e WANDB_MODE=offline microduck-train \
  uv run --locked train "$task" --env.scene.num-envs 128
find dev-env/artifacts/microduck-training -name 'model_*.pt' -print
```

チェックポイントは、同じ指令での速度追従、転倒、静止時の揺れも見て選びます。学習コードの [export.py](../../../../vendor/microduck_rl/src/mjlab_microduck/export.py) が観測の正規化を ONNX グラフへ組み込みます。推論時にもう一度正規化すると入力が変わります。信頼できる学習元のファイルだけを使用してください。

```bash
# 実際のファイル名と学習タスクに合わせる
ckpt=dev-env/artifacts/microduck-training/logs_example/model_3000.pt
task=Mjlab-VelStand-Flat-MicroDuck
mkdir -p dev-env/artifacts/policies
./dev-env/scripts/workspace run --rm -T microduck-train \
  uv run --locked scripts/export.py "$task" \
  --checkpoint-file "/workspace/${ckpt#dev-env/}" \
  --onnx-file /workspace/artifacts/policies/walk-v1.onnx
```

保存先を使い回すときはモデル名を変えます。学習時のコード、タスク、乱数シード、環境数、反復、報酬設定、チェックポイントと ONNX 両方の SHA-256 を残します。Isaac Lab の立位モデルや別の SB3 モデルは観測・行動の定義が違うため、そのまま walk に入れられません。

## A2. 1 回の試験にモデルと設定を固定する

最初に同梱モデルで一巡し、次に `model` を自作ファイルに変更して A2〜A5 を繰り返します。試験ごとに新しいフォルダーを作るため、同梱の ONNX と [robotd.toml](../../../../config/robotd.toml) は変更されません。以下は同じシェルで続けます。

```bash
set -o pipefail
ws=./dev-env/scripts/workspace
model=dev-env/vendor/microduck-policies/velstand.onnx
# 自作版の回は次を使う
# model=dev-env/artifacts/policies/walk-v1.onnx
run=$(mktemp -d "$PWD/dev-env/artifacts/walk-check-XXXXXX")
cp -- "$model" "$run/walk.onnx"
sed 's|^walk = .*|walk = "/trial/walk.onnx"|' dev-env/config/robotd.toml > "$run/robotd.toml"
grep '^walk =' "$run/robotd.toml"
(cd "$run" && sha256sum walk.onnx robotd.toml > SHA256SUMS)
cp dev-env/config/sources.lock "$run/"
docker image inspect robot-dev-robotd:local --format '{{.Id}}' > "$run/image-id"
echo "$run"
"$ws" up -d --no-build --pull never --wait router
```

**確認点**　`walk` だけが `/trial/walk.onnx`、`stand = "none"`、起立用の `sitstand` などは同梱のままです。自作モデルは速度ゼロで姿勢を維持できる必要があります。起立直後だけの失敗と歩行中の失敗を分けてください。

```bash
"$ws" run --rm --no-deps -T -v "$run:/trial:ro" dev python3 - <<'PY'
import onnxruntime as ort
s = ort.InferenceSession("/trial/walk.onnx", providers=["CPUExecutionProvider"])
for side, tensors in [("in", s.get_inputs()), ("out", s.get_outputs())]:
    print(side, [(t.name, t.shape, t.type) for t in tensors])
m = s.get_modelmeta().custom_metadata_map
print({k: m.get(k) for k in ("task_id","layout","mouth","checkpoint","checkpoint_sha256")})
PY
```

| 形式 | 観測 → 行動 | 口の扱い |
|---|---|---|
| legacy | 61 → 14 | 機体の番号 9 を飛ばす。右脚の先頭は行動 9、機体 10 |
| mouth-v1 | 65 → 15 | 口を含む。既定の `mouth=robot` では口の目標はランタイムが決める |

同梱版は legacy です。幅だけで互換とは判定できません。[学習側の配置](../../../../vendor/microduck_rl/src/mjlab_microduck/layout.py) と [robotd 側の配置](../../../../vendor/microduck/duck-control/src/obs.rs) で軸順、基準角、重力の向き、指令、前回行動を照合します。再帰型なら追加の隠れ状態と初期化も確認します。次元の切り詰めやゼロ埋めで合わせないでください。

## A3. CPU と BAM で推論単体を確認する

```bash
"$ws" run --rm --no-deps -T -v "$run:/trial:ro" dev \
  ./scripts/run-microduck "artifacts/${run##*/}/bam" \
  --policy /trial/walk.onnx --twist 0.1 0 0 --steps 200 2>&1 | tee "$run/bam.log"
"$ws" run --rm --no-deps -T dev python3 -m sim.microduck.check_recording \
  "/workspace/artifacts/${run##*/}/bam" --steps 200
```

`/microduck/policy_step` の `policy_sha256`、`command_body_twist`、`policy_action`、`motor_targets_rad` を確認します。推論結果と遅延適用後の目標を分けて見られます。ここでは [Python ランタイム](../../../../../sdk/robot/microduck/runtime.py) が 20 ms ごとに推論し、BAM と MuJoCo を進めます。次の robotd SIL は着座から始まり、別の機体モデルと制御処理を使います。両者の移動量は直接の優劣判定には使いません。

## A4. robotd に差し替えて着座から歩行まで記録する

`run-dev robotd` に `--policy` はありません。[SIL の起動コード](../../../../../sdk/sim/microduck/robotd.py) が読む設定ファイルを、今回のコンテナだけ読み取り専用で差し替えます。別の Microduck セッションを終了してから実行します。

```bash
(cd "$run" && sha256sum -c SHA256SUMS)
"$ws" run --rm --no-deps --pull never -T \
  -v "$run:/trial:ro" -v "$run/robotd.toml:/workspace/config/robotd.toml:ro" \
  robotd python3 -m tools.robotd_session --vx 0.2 --steps 800 \
  2>&1 | tee "$run/sil.log"
grep 'policy network loaded' "$run/sil.log" | grep -F /trial/walk.onnx
bag=$(awk '/Recording artifacts\/robotd-sil-/{print $NF}' "$run/sil.log")
echo "$bag" | tee "$run/bag-path.txt"
```

最初は `--vx 0` で立位保持をチェックし、別の試験フォルダーで前進を測ります。上の 0.2 m/s は SIL の比較条件です。最初の約 7 秒はゼロ、その後は状態 5 件ごとに再送されます。800 件は 50 Hz なら約 16 秒です。ログでファイル名、family、layout、mouth を確認し、MCAP の `policy` が walk に移ったことも確認します。モデルのロードだけでは歩行経路を通った証拠になりません。

## A5. 記録を検査して比較する

```bash
"$ws" run --rm --no-deps -T dev python3 -m tools.check_robotd \
  "/workspace/$bag" --steps 800 --forward
"$ws" run --rm --no-deps -T dev python3 -m tools.measure_robotd \
  "/workspace/$bag" --joint left_knee | tee "$run/metrics.json"
```

静止試験と実機記録では `--forward` を外します。[check_robotd](../../../../../sdk/tools/check_robotd.py) の前進判定は、真値が指定件数そろい、全区間の真値 x 変位が 5 cm 以上、最後に転倒しておらず、最終適用速度が正であることを見ます。途中の転倒や振動、追従精度は別に確認します。

[measure_robotd](../../../../../sdk/tools/measure_robotd.py) は全区間を集計します。下表は同梱モデルを A2〜A5 の経路で計測した一回の例です。自作モデルの合格基準ではありません。

| 指標 | 実測例 | 読み方 |
|---|---:|---|
| 状態通知 | 800 件 | homing 101、sit 100、rise 50、walk 549。walk と前進指令中は別区間 |
| 通知間隔の中央値 / p99 | 20.002 / 20.949 ms | 機体時刻 `t_ns` の差。推論単体の時間でもネットワーク遅延でもない |
| 真値 x / 推定 x | 0.884 / 1.001 m | 推定が約 0.118 m 大きい。丸め前の値で比較 |
| 左膝の目標と実測の差の RMS | 0.358 rad | 起立を含む同一通知内の差。応答遅れを補正した誤差ではない |
| 左膝の最大絶対電流 | 82.4 mA | SIL は負荷の近似。実機の定格や許容値には使えない |
| 転倒状態の通知 | 0 件 | `fallen_samples` は転倒状態だった件数。転倒した回数とは異なる |

### 記録から前進量の差を読む

![図3　同じ試行のオドメトリと MuJoCo の真値。横軸は状態通知の経過時間です。](figures/a-trace.svg)

着色範囲は前進指令が適用され始めた時点以降です。2 系列を取得順で対応させ、各系列の初期位置を引いています。前半の姿勢変化も含む全区間の移動量と、歩行中の速度は分けて評価します。

[MCAP Navigator](https://127.0.0.1:8081/) で `bag-path.txt` に記録したフォルダーを開きます。時系列では次の順に見ます。

1. `/microduck/robot_state` の JSON で `policy == "walk"` かつ `move.applied[0] > 0` の連続区間を切り出し、`move.requested` と比べます。記録の最初の 7 秒を機械的に削ると起動時間の差が残ります。
2. 同じ区間の `/microduck/sim/ground_truth` と `/microduck/base_pose` の x、y、z を比較します。前進平均速度は区間変位を区間秒数で割ります。真値は別取得なので ROS 時刻で近い標本を対応させます。
3. `joints[3]`、`targets[3]`、`currents_ma[3]` と `imu.gyro` を重ねます。指令開始、目標変化、実測の遅れ、電流増加の順序を確認します。欠測はゼロと区別します。
4. 同じ初期姿勢、指令、件数で基準版と候補版を複数回ずつ試し、中央値、最悪値、失敗した試行も残します。成功した試行だけを比較しないでください。

## A6. 実機で読み取り、モデル変更、復旧を分ける

機体の OS と robotctl が [固定版の CLI](../../../../vendor/microduck/docs/robot/cheatsheet.md) に対応するか、実機で `robotctl policy --help` と `robotctl policy list` を確認します。現在の walk の出所、カスタム設定、戻すファイル、サービスの状態を控えます。以下は実機用の手順例で、今回の動作確認は SIL までです。

1. まず純正のまま [SSH ソケット転送と robotd-live](04-robotd.md#実機の読み取り) を試します。ホスト端末 1 で次を実行します。

```bash
target=user@robot-host
mkdir -p -m 700 "$XDG_RUNTIME_DIR/microduck"
ssh -N -o ExitOnForwardFailure=yes -o StreamLocalBindUnlink=yes \
  -L "$XDG_RUNTIME_DIR/microduck/robotd.sock:/run/robotd.sock" "$target"
```

2. ホスト端末 2 で記録します。起動直後に接続できることを確認し、Ctrl+C で記録を閉じます。機体の真値は取得できません。床上の実測距離や外部トラッカーを別に記録します。

```bash
./dev-env/scripts/run-dev robotd-live "$XDG_RUNTIME_DIR/microduck/robotd.sock"
```

3. 試験用 ONNX を転送します。以下の `run` は A2 の出力です。両端のハッシュを比較し、不一致ならロードしません。SDK の `microduck deploy` はアプリ用なので、ONNX は別に転送します。

```bash
target=user@robot-host
sha256sum "$run/walk.onnx"
scp "$run/walk.onnx" "$target:walk-v1.onnx"
ssh "$target" 'sha256sum "$HOME/walk-v1.onnx"'
```

4. 機体を支持し、駆動を停止して、電源を切れる状態にします。歩行中のロードは姿勢変更と再始動を伴う場合があります。機体上で次を実行します。

```bash
robotctl policy list
sudo robotctl policy load walk "$HOME/walk-v1.onnx"
robotctl policy list
```

5. 記録を再開し、機体の通常の操作系で支持下の姿勢保持、静止、短い直進、停止を別々に試します。異常振動、転倒、過電流、通信欠落時は試験を止めます。`robotd-live` は状態購読専用です。アプリを終了しても機体が停止するとは限りません。実機の MCAP は `dev-env/artifacts/robotd-hardware-*/` にあります。A5 の `bag` に `artifacts/robotd-hardware-…` を設定して集計します。
6. 元が純正なら、停止状態で機体上の `sudo robotctl policy reset walk` と `robotctl policy list` で復旧を確認します。元が独自モデルなら保存済みの旧ファイルを再ロードします。接続中のソケットが切れた場合は転送と記録を再開し、復旧後の基準データも別に残します。

## 試験結果の残し方

試行ごとに次の項目をまとめると、モデル変更と制御実装変更を切り分けられます。

- **構成**　試行 ID、基準版か候補版か、robotd / 自作、SIL / 実機、物理モデル、LWRCL 方式、コード版、イメージ ID、校正の版。
- **入力**　モデル SHA-256、タスク、観測レイアウト、起動姿勢、指令時系列、試行時間、実機なら床面・電源条件。
- **結果**　MCAP とログ、歩行区間、前進・横ずれ、転倒と停止の理由、通知間隔、推論時間、期限超過、欠測、関節別の目標差、電流、温度。未計測の項目には「未計測」と記載。
- **次の判断**　モデルだけ変更、制御コードだけ変更、試験条件の見直し、旧構成に復旧のいずれかを記録。一度に複数の条件を変えないようにします。

### 比較表のひな型

同じコマンド、初期姿勢、物理モデルで取得した記録を横に並べます。試行番号を付け、失敗した試行も別の行として残します。

| 記録項目 | 基準版 | 候補版 |
|---|---|---|
| 試行 ID ／ モデルのハッシュ | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 指令値と適用区間（秒） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 真値の前進量 ／ 横ずれ（m） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| オドメトリと真値の差（m） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 通知間隔の p99 ／ 最大（ms） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 転倒・停止の有無と時刻 | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| MCAP の保存先 | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |

**判断例**　推定距離だけが伸びた場合は、まず真値との差と足の滑りを調べます。前進量が増えても電流や振動が増した場合は、同じ関節と同じ歩行区間で再比較します。

関連資料　[robotd の通信と機体 I/O](03-robotd-internals.md) ／ [アプリの作成と転送](06-microduck-app.md) ／ [Native SDK と QEMU](11-lwrcl-yocto.md) ／ [純正機の内部構成](02-microduck-internals.md)

