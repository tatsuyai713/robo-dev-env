# 13　立位から全身 PPO で速度追従を学ぶ

自作の関節 PPO を純正 robotd で検証する手順は [第 15 章](15-stock-compatibility.md) にあります。

起立のみ、歩行のみ、起立から歩行までをそれぞれ作る場合は [14　3 種類の関節 PPO](14-motion.md) に進んでください。

`duck project new` から、15 関節の目標角を 50 Hz で出す方策を作ります。MuJoCo と Isaac Lab は独立して起動します。実機用 ONNX 推論コードとの照合まで PC で行えます。

| やりたいこと | 選ぶ教材 |
|---|---|
| 座った状態から立ち上がる動作も学ぶ | [10　joints](10-direct-joints.md) の 39 入力 PPO |
| 立位から既存の歩行データを使わずに学ぶ | 本章の locomotion で initial.onnx を置かない |
| 自分で学習した 61 入力・14 出力の歩行モデルを使って再学習する | 本章の第 5 節（発展） |
| 純正 robotd への導入を試す | [08　純正モデルの学習](08-stock.md) |
| 速度指令を出す C++ APP を配布する | [04　アプリ作成](04-application.md) |

## 1　転移なしで前進を学習する

[環境の準備](01-drive.md) を終えた PC の端末で実行します。以降は同じシェルを使います。学習済みの重みを使わないため、`initial.onnx` と `prior.npy` は置きません。

```bash
cd /robo-dev-env
T=workspace/microduck/training
R=workspace/microduck/results
duck project new first_mj --training --example locomotion --algorithm ppo
ls "$T/first_mj"
```

ここで `$T/first_mj` の `model.py`、`reward.py`、`train.py` を開き、下の「何を自分で設計し、何を PPO で学ぶか」と第 3 節を参照して自分の課題を作ります。まずテンプレートの報酬で学習しておくと、変更後の結果と比べられます。

```bash
duck train first_mj --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim first_mj --stage zero --seconds 8
duck sim first_mj --stage walk --seconds 15 --speed .10
```

Isaac Lab では [03 の準備](03-isaac.md) を済ませ、利用条件に同意した場合だけ以下を実行します。前のコマンドの終了を待ってください。

```bash
export ACCEPT_EULA=Y
duck project new first_ix --training --example locomotion --algorithm ppo
duck train first_ix --engine isaac --device cpu --parallel 16 --iterations 5 --seed 50
duck sim first_ix --stage zero --seconds 8
duck sim first_ix --stage walk --seconds 15 --speed .10
```

この課題は立位からの前進に絞っています。速度指令は 0.10 m/s に固定して学習します。左右移動や旋回の指令にも応答するよう学習する例は、第 5 節で扱います。

### 何を自分で設計し、何を PPO で学ぶか

- `model.py` の RhythmActor は左右の脚を半周期ずらす構造を持ちます。周期は MuJoCo が 22 tick、Isaac が 20 tick です。1 tick は 20 ms です。周期・脚の連動範囲・足首の姿勢補正の初期ゲインを人が設定しています。学習開始時は振幅と追加の関節補正がゼロで、自発的に足を踏み出しません。
- `train.py` の train_rhythm では最初の 4 段階で試行の長さを 100、150、200、250 tick と延ばします。1 試行ごとに動作を選ぶネットを PPO で更新します。`reward.py` の stride_score は 1 周期の前進距離と半周期離れた左右の足首の高低差を組み合わせます。前進を重視するときは forward の係数、足踏みを重視するときは steps の係数を調整します。
- 最後の段階では 15 関節の目標角を毎 tick 出すネットも、実測角・角速度・重力方向・直前の出力を使って PPO で更新します。学習時のみ観測に小さなノイズを加えます。
- validate_walk では探索を止め、15 秒間の歩行を確認します。前傾補正の倍率を最大 16 通り比較し、元の倍率で合格すれば維持します。失敗時は歩行を維持できた候補から、交代中の前進量と最大横ずれで選びます。全候補が失敗した場合は元の倍率を保存し、passed が 0 になります。

`$R/training/first_mj/progress.jsonl` の最終行で lean_factor と validation を確認できます。再生時には `$R/sessions/first_mj/joints-日時/manifest.json` の evaluation.walking を見ます。判定には立位、0.10 m 超の前進、3 フレーム以上続く足首の高低差の交代が 4 回以上、交代中の前進が 0.10 m 超という条件があります。SIM の足首の高低差を使った判定であり、足裏の接地力は測っていません。

### 転移なしの測定例

上記の条件で学習し、機体側と同じ Policy.step と ONNX で 15 秒間再生しました。再生経路と確認手順は [第 14 章](14-motion.md) を参照してください。方位保持は使用していません。最初の 1 秒を除いた世界 X 方向の変位を前進量として記録します。横ずれは終了時の世界 Y 座標です。

| エンジン | 前進量 | 交代中の前進量 | 足首の交代 | 平均前進速度 | 横ずれ | 前傾補正倍率 |
|---|---:|---:|---:|---:|---:|---:|
| MuJoCo | 0.296 m | 0.289 m | 59 回 | 0.021 m/s | +0.007 m | 1.00 |
| Isaac Lab | 0.934 m | 0.915 m | 69 回 | 0.067 m/s | −0.337 m | 1.00 |

未学習の zero では両方とも交代は 0 回で、MuJoCo では転倒しました。学習後は両方とも歩行判定を満たしましたが、指令速度には届いていません。Isaac で 15 秒の試験に合格した前傾補正は 16 通りのうち 1 通りだけで、直進性にも課題があります。単一シード・平地の測定です。

### 転移なしの推論を照合する

純正 mouth-v1 の観測と再帰状態を受け取り、ONNX 内で周期運動の sin と cos を作ります。旧 rhythm-v1 の変換は第 15 章にあります。

```bash
M="$R/training/first_mj"
python3 sdk/robot/microduck/nodes/policy.py "$M/joint_policy.onnx" \
  --shadow --compare "$M/trajectory.csv" < "$M/samples.jsonl"
```

## 2　同じ ONNX を別の物理エンジンで実行する

両エンジンの準備と学習が済んだら、前節で自分が学習したモデルを再学習せずに比較します。Isaac の利用条件に同意し、`ACCEPT_EULA=Y` を設定した端末で順に実行します。ここでは両方で使える平地を使います。Isaac Lab 専用のシーンについては [11　世界の作り方](11-worlds.md) を参照してください。

```bash
duck sim first_mj --engine isaac --stage walk --seconds 15 --speed .10
duck sim first_ix --engine mujoco --stage walk --seconds 15 --speed .10
```

`manifest.json` の `policy_sha256` が同じ試行を比較します。足首の上下交代が続いても、接触や関節応答の違いで進行方向が変わることがあります。直進時には `max_cross_track_m` で横ずれの最大値も確認します。`--hold-heading` を付けると、共通の推論コードで IMU の初期方位を保つように旋回指令を補正します。補助の有無を区別して記録してください。前進だけを学習した方策では旋回補正が期待どおりに働くとは限りません。

## 3　自分でモデルと報酬を変更する

学習済みの結果と比較するため、新しいプロジェクトを作ります。

```bash
duck project new my_stride --training --example locomotion --algorithm ppo
```

`$T/my_stride` の以下のファイルを編集します。

| ファイル | 変更する箇所と効果 |
|---|---|
| model.py | 学習中の観測を組み立てます。SIM 再生と機体側の推論では同じ `nodes/policy.py` の `Policy.step` が観測を作ります。RhythmActor で左右の脚の連動と、観測に応じた補正を定義します。 |
| reward.py | score が機体ごと・時刻ごとの報酬を返します。速度誤差、姿勢、左右の足首の交代、関節目標の変化量を使います。転倒後は報酬がゼロです。 |
| train.py | train_rhythm が最初に周期運動の振幅、最後に各関節の補正を学びます。保存名は順に rise、balance、steps、stride、walk です。update で GAE、確率比のクリップ、価値関数とエントロピーを使います。 |
| training.json、world.json | 並列数、反復数、乱数シード、物体配置を変えます。 |

例えば横滑りを減らすには、reward.py の `error` の分母を `[.05, .04, .25]` から `[.05, .02, .25]` にすると、横方向の同じ誤差に対する二乗項が 4 倍になります。旋回の偏りも調べる場合は第 3 成分を小さくします。速度報酬が小さくなりすぎると静止する場合もあるため、同じシードと指令で足の交代回数も比較します。

変更を保存したら、比較元と同じ条件で学習します。

```bash
duck train my_stride --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim my_stride --stage walk --seconds 15 --speed .10
```

## 4　実機用の推論コードと照合する

入力はジャイロ 3、機体座標の重力方向 3、HOME からの相対関節角 15、関節速度 15、直前の出力 15、速度指令 3、予約 10、口の目標 1 の計 65 要素です。出力 15 要素を HOME に足して rad 単位の目標角を求めます。機体の真の並進速度と胴体位置は入力に使いません。

PC の Python で numpy と onnxruntime を使用します。`--shadow` は標準入力の記録を読むだけで、通信ノードを起動しません。学習終了時の評価記録を照合するには以下を実行します。

```bash
M="$R/training/first_mj"
python3 sdk/robot/microduck/nodes/policy.py "$M/joint_policy.onnx" \
  --shadow --compare "$M/trajectory.csv" < "$M/samples.jsonl"
```

全時刻・全関節の絶対誤差が 0.00001 rad 以下なら、フレーム数と最大誤差が表示されます。再生結果を調べる場合は CSV と JSONL の両方を同じ `$R/sessions/first_mj/joints-日時/` から読みます。最終段階には `joint_policy.onnx`、他の段階には `zero.onnx` などの対応するファイルを使います。`--hold-heading` を付けて再生した場合は、照合にも同じオプションを付けます。

保存済みの `duck_nodes record` の JSONL を使う場合は `--compare` とその引数を省きます。ready のセンサー標本を読み、指令がない場合は停止指令、home がない場合はモデルに保存した基準角を使います。これはオフライン推論です。実機での歩行やサーボの安全性を保証する試験ではありません。[12　実機に移す前の制限](12-joint-transfer.md) も確認してください。

## 5　発展　自分の 14 軸モデルを 15 軸に拡張する

自分で学習した互換性のあるモデルを持っている場合だけ進めます。第 1 節の 65 入力・15 出力の `joint_policy.onnx` は、この例の転移元には使えません。

転移元は 61 入力・14 出力で、`control.walk_policy` と同じ関節順・観測順の ONNX が必要です。入力の正規化（Sub、Div）、中間層（512、256、128 ユニットの Gemm と Elu）、出力層（Gemm）の順です。下の `MY_POLICY` に自分のファイルを指定してください。

```bash
MY_POLICY=/path/to/my_14_joint_policy.onnx
duck project new my_transfer --training --example locomotion --algorithm ppo
cp "$MY_POLICY" "$T/my_transfer/initial.onnx" &&
  duck train my_transfer --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim my_transfer --stage walk --seconds 15 --speed .05 --lateral .01 --yaw-rate .10
```

`TransferActor.initialize` が口の観測と出力を追加し、`train_locomotion` が停止、前進、後退、横移動、旋回の順に速度指令の範囲を広げます。出力するモデルは 1 個の `joint_policy.onnx` です。結果の `initialization` が `transfer` になっていることを確認してください。
