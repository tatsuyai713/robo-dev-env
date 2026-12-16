# 08　robotd を使った歩行モデルの評価

学習した歩行モデルどうしの違いを測るために、純正の制御プログラム robotd と機体の設定は固定しておきます。モデルを交換しても、センサーの読出し、起立、関節目標の出力、転倒時の処理は robotd が受け持ちます。

## 制御と計測のアーキテクチャ

![図1　緑が機体を動かす経路、青が計測経路。下の矢印は SIL でだけ取得できる真値です。](figures/a-loop.svg)

この図では、robotd が直前の機体状態から次の目標角を計算し、計測側はその結果を購読します。シミュレーションでは、robotd が推定した移動量と、MuJoCo が持っている実際の移動量を別々に記録できるので、推定がどれだけずれているかを調べられます。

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

コマンドは、ホストのリポジトリ直下で Bash から実行します。[初回セットアップ](10-microduck.md) を済ませたら、Docker と保存容量を確かめてください。学習には NVIDIA GPU が必要ですが、既存の ONNX を評価するだけなら CPU で進められます。設定、モデル、ログは、試験ごとに同じフォルダにまとめて保管します。本文中の `vendor/` へのリンクは、`./dev-env/scripts/prepare-assets microduck` でソースを取得した後に開けるようになります。

## A1. 学習するか、手元の重みを使う

ONNX が既に手元にある場合は、A2 へ進んでください。既存の mjlab チェックポイントがある場合は、下のエクスポートから始めます。ここでは、ゼロ速度で立位を保つ歩行を想定し、歩行と復帰を学ぶ `Mjlab-VelStand-Flat-MicroDuck` を例にします。これは Compose 既定の `Mjlab-Velocity-Flat-MicroDuck` とは別のタスクなので、[タスク登録](../../../../dev-env/vendor/microduck_rl/src/mjlab_microduck/tasks/__init__.py) と実際の学習設定を合わせてください。

```bash
ws=./dev-env/scripts/workspace
task=Mjlab-VelStand-Flat-MicroDuck
mkdir -p workspace/microduck/results/walk
./dev-env/scripts/prepare-assets microduck
"$ws" build microduck-train
"$ws" run --rm -T -e WANDB_MODE=offline microduck-train \
  uv run --locked train "$task" --env.scene.num-envs 64 --agent.max-iterations 5
```

この 5 反復で、環境の初期化、報酬の計算、更新、保存までがひととおり動くことを確かめます。損失や観測に NaN が出る、GPU メモリが足りない、起動したタスク名が違う、といった問題はここで直しておきます。本学習では、並列環境数を GPU に合わせて決めます。下の 128 は出発点の例です。反復の上限はタスク設定に従います。

```bash
"$ws" run --rm -T -e WANDB_MODE=offline microduck-train \
  uv run --locked train "$task" --env.scene.num-envs 128
find workspace/microduck/results/walk -name 'model_*.pt' -print
```

チェックポイントは、同じ指令を与えたときの速度追従、転倒、静止時の揺れも見て選びます。観測の正規化は、学習コードの [export.py](../../../../dev-env/vendor/microduck_rl/src/mjlab_microduck/export.py) が ONNX グラフに組み込みます。そのため、推論時にもう一度正規化すると入力が変わってしまいます。ファイルは、信頼できる学習元のものだけを使ってください。

```bash
# 実際のファイル名と学習タスクに合わせる
ckpt=workspace/microduck/results/walk/logs_example/model_3000.pt
task=Mjlab-VelStand-Flat-MicroDuck
mkdir -p dev-env/artifacts/policies
./dev-env/scripts/workspace run --rm -T microduck-train \
  uv run --locked scripts/export.py "$task" \
  --checkpoint-file "/robo-dev-env/dev-env/${ckpt#dev-env/}" \
  --onnx-file /robo-dev-env/dev-env/artifacts/policies/walk-v1.onnx
```

保存先を使い回すときは、モデル名を変えます。学習時のコード、タスク、乱数シード、環境数、反復、報酬設定と、チェックポイントと ONNX 両方の SHA-256 を残しておきます。Isaac Lab の立位モデルや別の SB3 モデルは、観測と行動の定義が違うので、そのまま walk には入れられません。

## A2. 1 回の試験にモデルと設定を固定する

最初は同梱モデルで一巡し、そのあと `model` を自作ファイルに変えて A2〜A5 を繰り返します。試験ごとに新しいフォルダを作るので、同梱の ONNX と [robotd.toml](../../../../dev-env/config/robotd.toml) は変更されません。以下のコマンドは、同じシェルで続けて実行します。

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

できた設定では、`walk` だけが `/trial/walk.onnx` に変わり、`stand = "none"` や起立用の `sitstand` などは同梱のままになっています。自作モデルは、速度ゼロで姿勢を保てなければなりません。うまくいかないときは、起立直後だけの失敗と歩行中の失敗を分けて見てください。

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

同梱版は legacy です。ただし、入出力の幅が合うというだけでは、互換とは判定できません。[学習側の配置](../../../../dev-env/vendor/microduck_rl/src/mjlab_microduck/layout.py) と [robotd 側の配置](../../../../dev-env/vendor/microduck/duck-control/src/obs.rs) を見比べて、軸順、基準角、重力の向き、指令、前回行動を照合します。再帰型のモデルなら、追加の隠れ状態とその初期化も調べます。次元を切り詰めたり、ゼロで埋めたりして合わせないでください。

## A3. CPU と BAM で推論単体を確認する

```bash
"$ws" run --rm --no-deps -T -v "$run:/trial:ro" dev \
  ./scripts/run-microduck "artifacts/${run##*/}/bam" \
  --policy /trial/walk.onnx --twist 0.1 0 0 --steps 200 2>&1 | tee "$run/bam.log"
"$ws" run --rm --no-deps -T dev python3 -m sim.microduck.check_recording \
  "/robo-dev-env/dev-env/artifacts/${run##*/}/bam" --steps 200
```

`/microduck/policy_step` の `policy_sha256`、`command_body_twist`、`policy_action`、`motor_targets_rad` を見ます。推論結果と、遅延を適用したあとの目標を分けて見られます。ここでは [Python ランタイム](../../../../sdk/robot/microduck/runtime.py) が 20 ms ごとに推論し、BAM と MuJoCo を進めています。一方、次の robotd SIL は着座から始まり、別の機体モデルと制御処理を使います。そのため、両者の移動量は、優劣を直接決める材料には使いません。

## A4. robotd に差し替えて着座から歩行まで記録する

`run-dev robotd` に `--policy` はありません。その代わりに、[SIL の起動コード](../../../../sdk/sim/microduck/robotd.py) が読む設定ファイルを、起動するコンテナに限って読み取り専用で差し替えます。別の Microduck セッションが動いている場合は、終了してから実行してください。

```bash
(cd "$run" && sha256sum -c SHA256SUMS)
"$ws" run --rm --no-deps --pull never -T \
  -v "$run:/trial:ro" -v "$run/robotd.toml:/robo-dev-env/dev-env/config/robotd.toml:ro" \
  robotd python3 -m tools.robotd_session --vx 0.2 --steps 800 \
  2>&1 | tee "$run/sil.log"
grep 'policy network loaded' "$run/sil.log" | grep -F /trial/walk.onnx
bag=$(awk '/Recording artifacts\/robotd-sil-/{print $NF}' "$run/sil.log")
echo "$bag" | tee "$run/bag-path.txt"
```

最初は `--vx 0` で立位を保てるかを調べ、前進は別の試験フォルダで測ります。上の 0.2 m/s は SIL での比較条件です。速度指令は最初の約 7 秒はゼロで、その後は状態 5 件ごとに再送されます。800 件は、50 Hz なら約 16 秒に当たります。ログでは、ファイル名、family、layout、mouth を確かめます。あわせて、MCAP の `policy` が walk に移ったことも見てください。モデルがロードされただけでは、歩行経路を通った証拠になりません。

## A5. 記録を検査して比較する

```bash
"$ws" run --rm --no-deps -T dev python3 -m tools.check_robotd \
  "/robo-dev-env/dev-env/$bag" --steps 800 --forward
"$ws" run --rm --no-deps -T dev python3 -m tools.measure_robotd \
  "/robo-dev-env/dev-env/$bag" --joint left_knee | tee "$run/metrics.json"
```

静止試験と実機記録では、`--forward` を外します。[check_robotd](../../../../sdk/tools/check_robotd.py) の前進判定が見るのは、真値が指定件数そろっていること、全区間の真値 x 変位が 5 cm 以上あること、最後に転倒していないこと、最終適用速度が正であることです。途中の転倒や振動、追従精度は、これとは別に調べます。

[measure_robotd](../../../../sdk/tools/measure_robotd.py) は全区間を集計します。下の表は、同梱モデルを A2〜A5 の経路で計測した一回の例で、自作モデルの合格基準ではありません。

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

着色した範囲は、前進指令が適用され始めた時点から後です。2 系列は取得順で対応させ、それぞれの初期位置を引いてあります。前半の姿勢変化も含む全区間の移動量と、歩行中の速度は、分けて評価してください。

[MCAP Navigator](https://127.0.0.1:8081/) で、`bag-path.txt` に記録したフォルダを開きます。時系列は次の順に見ていきます。

1. `/microduck/robot_state` の JSON から、`policy == "walk"` かつ `move.applied[0] > 0` が続く区間を切り出し、`move.requested` と比べます。記録の最初の 7 秒を機械的に削る方法では、起動時間の差が残ってしまいます。
2. 同じ区間で、`/sim/microduck/ground_truth` と `/sim/microduck/base_pose` の x、y、z を比べます。前進の平均速度は、区間の変位を区間の秒数で割って求めます。真値は別に取得しているので、ROS 時刻が近い標本どうしを対応させます。
3. `joints[3]`、`targets[3]`、`currents_ma[3]` と `imu.gyro` を重ねて表示します。指令の開始、目標の変化、実測の遅れ、電流の増加がどの順で起きるかを見ます。欠測はゼロと区別してください。
4. 同じ初期姿勢、指令、件数で、基準版と候補版を複数回ずつ試し、中央値、最悪値、失敗した試行も残します。成功した試行だけを比べないでください。

## A6. 実機で読み取り、モデル変更、復旧を分ける

機体の OS と robotctl が [固定版の CLI](../../../../dev-env/vendor/microduck/docs/robot/cheatsheet.md) に対応しているかを、実機で `robotctl policy --help` と `robotctl policy list` を実行して確かめます。あわせて、現在の walk の出所、カスタム設定、戻すファイル、サービスの状態を控えておきます。以下は実機用の手順の例です。この手順のうち、動作を確認済みなのは SIL までです。

1. 最初は純正のまま、[SSH ソケット転送と robotd-live](04-robotd.md#実機の読み取り) を試します。ホスト端末 1 で次を実行します。

```bash
target=user@robot-host
mkdir -p -m 700 "$XDG_RUNTIME_DIR/microduck"
ssh -N -o ExitOnForwardFailure=yes -o StreamLocalBindUnlink=yes \
  -L "$XDG_RUNTIME_DIR/microduck/robotd.sock:/run/robotd.sock" "$target"
```

2. ホスト端末 2 で記録します。起動直後に接続できていることを確かめたら、Ctrl+C で記録を閉じます。実機では真値を取得できないので、床の上で実測した距離や外部トラッカーの値を別に記録しておきます。

```bash
./dev-env/scripts/run-dev robotd-live "$XDG_RUNTIME_DIR/microduck/robotd.sock"
```

3. 試験用の ONNX を転送します。下の `run` は A2 の出力です。両端のハッシュを比べ、一致しなければロードしません。SDK の `microduck deploy` はアプリ用なので、ONNX はこのように別に転送します。

```bash
target=user@robot-host
sha256sum "$run/walk.onnx"
scp "$run/walk.onnx" "$target:walk-v1.onnx"
ssh "$target" 'sha256sum "$HOME/walk-v1.onnx"'
```

4. 機体を支持し、駆動を停止して、電源を切れる状態にします。歩行中にロードすると、姿勢の変更と再始動を伴う場合があります。この状態にしてから、機体上で次を実行します。

```bash
robotctl policy list
sudo robotctl policy load walk "$HOME/walk-v1.onnx"
robotctl policy list
```

5. 記録を再開し、機体の通常の操作系を使って、支持した状態での姿勢保持、静止、短い直進、停止を別々に試します。異常な振動、転倒、過電流、通信の欠落が起きたら、試験を止めます。`robotd-live` は状態を購読するだけなので、アプリを終了しても機体が停止するとは限りません。実機の MCAP は `workspace/microduck/results/recordings/robotd-hardware-*/` にあります。集計するときは、A5 の `bag` に `workspace/microduck/results/recordings/robotd-hardware-…` を設定します。
6. 元が純正の場合は、停止状態で、機体上の `sudo robotctl policy reset walk` を実行し、`robotctl policy list` で元に戻ったことを確かめます。元が独自モデルの場合は、保存しておいた元のファイルを再ロードします。接続中のソケットが切れた場合は、転送と記録を再開します。復旧後の基準データも、別に残しておきます。

## 試験結果の残し方

試行ごとに次の項目をまとめておくと、挙動の違いがモデルの変更によるものか、制御実装の変更によるものかを切り分けられます。

- 構成として、試行 ID、基準版か候補版か、robotd か自作か、SIL か実機か、物理モデル、LWRCL 方式、コード版、イメージ ID、校正の版を書きます。
- 入力として、モデルの SHA-256、タスク、観測レイアウト、起動姿勢、指令の時系列、試行時間を書きます。実機の場合は、床面と電源の条件も加えます。
- MCAP とログ、歩行区間、前進と横ずれ、転倒と停止の理由、通知間隔、推論時間、期限超過、欠測、関節別の目標差、電流、温度を残します。計測していない項目には「未計測」と書きます。
- 次の判断として、モデルだけを変える、制御コードだけを変える、試験条件を見直す、変更前の構成に戻す、のどれにするかを記録します。一度に複数の条件を変えないようにします。

### 比較表のひな型

同じコマンド、初期姿勢、物理モデルで取った記録を横に並べます。試行番号を付け、失敗した試行も別の行として残します。

| 記録項目 | 基準版 | 候補版 |
|---|---|---|
| 試行 ID ／ モデルのハッシュ | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 指令値と適用区間（秒） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 真値の前進量 ／ 横ずれ（m） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| オドメトリと真値の差（m） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 通知間隔の p99 ／ 最大（ms） | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| 転倒・停止の有無と時刻 | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |
| MCAP の保存先 | ＿＿＿＿＿＿ | ＿＿＿＿＿＿ |

たとえば、推定距離だけが伸びた場合は、まず真値との差と足の滑りを調べます。前進量が増えても電流や振動が増えた場合は、同じ関節、同じ歩行区間でもう一度比べます。

関連資料　[robotd の通信と機体 I/O](03-robotd-internals.md) ／ [アプリの作成と転送](06-microduck-app.md) ／ [Native SDK と QEMU](11-lwrcl-yocto.md) ／ [純正機の内部構成](02-microduck-internals.md)

