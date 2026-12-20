# 13　立位から全身 PPO で速度追従を学ぶ

`duck project new` から、15 関節の目標角を 50 Hz で出す方策を作ります。MuJoCo と Isaac Lab は独立して起動します。実機用 ONNX 推論コードとの照合まで PC で行えます。

| やりたいこと | 選ぶ教材 |
|---|---|
| 座った状態から立ち上がる動作も学ぶ | [10　joints](10-direct-joints.md) の 39 入力 PPO |
| 立位から既存の歩行データを使わずに学ぶ | 本章の locomotion で initial.onnx を置かない |
| 立位から歩行を再現し、報酬を変えて再学習する | 本章の locomotion で initial.onnx を置く |
| 純正 robotd への導入を試す | [08　純正モデルの学習](08-stock.md) |
| 速度指令を出す C++ APP を配布する | [04　アプリ作成](04-application.md) |

## 1　転移なしで前進を学習する

[環境の準備](01-drive.md) を終えた PC の端末で実行します。以降は同じシェルを使います。学習済みの重みを使わないため、`initial.onnx` と `prior.npy` は置きません。

```bash
cd /robo-dev-env
T=workspace/microduck/training
R=workspace/microduck/results
duck project new first_mj --training --example locomotion --algorithm ppo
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

この課題は立位からの前進に絞っています。速度指令は 0.10 m/s に固定して学習します。左右移動や旋回の追従には次節の転移学習を使ってください。

### 何を自分で設計し、何を PPO で学ぶか

- `model.py` の RhythmActor は左右の脚を半周期ずらす構造を持ちます。周期は MuJoCo が 22 tick、Isaac が 20 tick です。1 tick は 20 ms です。周期・脚の連動範囲・足首の姿勢補正の初期ゲインを人が設定しています。学習開始時は振幅と追加の関節補正がゼロで、自発的に足を踏み出しません。
- `train.py` の train_rhythm では最初の 4 段階で試行の長さを 100、150、200、250 tick と延ばします。1 試行ごとに動作を選ぶネットを PPO で更新します。`reward.py` の stride_score は 1 周期の前進距離と半周期離れた左右の足首の高低差を組み合わせます。前進を重視するときは forward の係数、足踏みを重視するときは steps の係数を調整します。
- 最後の段階では 15 関節の目標角を毎 tick 出すネットも、実測角・角速度・重力方向・直前の出力を使って PPO で更新します。学習時のみ観測に小さなノイズを加えます。
- validate_walk では探索を止め、15 秒間の歩行を確認します。前傾補正の倍率を最大 16 通り比較し、元の倍率で合格すれば維持します。失敗時は歩行を維持できた候補から、交代中の前進量と最大横ずれで選びます。全候補が失敗した場合は元の倍率を保存し、passed が 0 になります。

`$R/training/first_mj/progress.jsonl` の最終行で lean_factor と validation を確認できます。再生時には `$R/sessions/first_mj/joints-日時/manifest.json` の evaluation.walking を見ます。判定には立位、0.10 m 超の前進、3 フレーム以上続く足首の高低差の交代が 4 回以上、交代中の前進が 0.10 m 超という条件があります。SIM の足首の高低差を使った判定であり、足裏の接地力は測っていません。

### 転移なしの測定例

上記の条件で学習し、保存した walk.npz を単体で 15 秒間再生しました。方位保持は使用していません。最初の 1 秒を除いた世界 X 方向の変位を前進量として記録します。横ずれは終了時の世界 Y 座標です。

| エンジン | 前進量 | 交代中の前進量 | 足首の交代 | 平均前進速度 | 横ずれ | 前傾補正倍率 |
|---|---:|---:|---:|---:|---:|---:|
| MuJoCo | 0.294 m | 0.288 m | 57 回 | 0.021 m/s | +0.027 m | 1.00 |
| Isaac Lab | 0.882 m | 0.868 m | 67 回 | 0.063 m/s | −0.486 m | 1.35 |

未学習の zero では両方とも交代は 0 回で、MuJoCo では転倒しました。学習後は両方とも歩行判定を満たしましたが、指令速度には届いていません。Isaac で 15 秒の試験に合格した前傾補正は 16 通りのうち 1 通りだけで、直進性にも課題があります。単一シード・平地の測定です。

### 転移なしの推論を照合する

`rhythm-v1` では入力の予約領域のうち 54、55 番（0 始まり）に周期運動の sin と cos を入れます。従来の mouth-v1 専用ランタイムには読み込ませず、同じリポジトリの policy.py を使います。照合方法は第 4 節と同じです。

```bash
M="$R/training/first_mj"
python3 sdk/robot/microduck/nodes/policy.py "$M/joint_policy.onnx" \
  --shadow --compare "$M/trajectory.csv" < "$M/samples.jsonl"
```

## 2　同梱モデルから転移して速度追従を学ぶ

```bash
duck project new legs_mj --training --example locomotion --algorithm ppo
```

次のコピーを行います。ファイルがなければ `./dev-env/scripts/prepare-assets microduck` で用意します。両条件を比較するときは別名のプロジェクトで同じ設定を使います。

```bash
cp dev-env/vendor/microduck-policies/velstand.onnx "$T/legs_mj/initial.onnx"
```

- 転移ありでは同梱の 61 入力・14 出力ネットの正規化と重みを読み、口の観測と出力を追加します。隠れ層は 512、256、128 ユニットです。全層を PPO で更新します。推論時には 1 個の ONNX だけを使います。
- どちらも CEM と旧 25 係数モデルを使用しません。`prior.npy` は置かないでください。

### 転移学習して再生する

```bash
duck train legs_mj --engine mujoco --device cpu --parallel 6 --iterations 3 --seed 50
duck sim legs_mj --stage zero --seconds 8
duck sim legs_mj --stage walk --seconds 8 --speed .10
duck sim legs_mj --stage walk --seconds 8 --speed .10 --hold-heading
```

`zero` は足首補正も転移元も使わない未学習状態です。転移元と PPO 更新後の差を測る基準には使えません。`walk` は最終チェックポイントです。各段階を 3 回ずつ更新する小さな試験で、歩行の成功は評価結果で判断します。

Isaac Lab では [03 の準備](03-isaac.md) を済ませ、利用条件に同意した場合だけ以下を実行します。負荷を抑えるため、前のコマンドの終了を待ちます。

```bash
duck project new legs_ix --training --example locomotion --algorithm ppo
cp dev-env/vendor/microduck-policies/velstand.onnx "$T/legs_ix/initial.onnx"
export ACCEPT_EULA=Y
duck train legs_ix --engine isaac --device cpu --parallel 6 --iterations 3 --seed 50
duck sim legs_ix --stage walk --seconds 8 --speed .10
duck sim legs_ix --stage walk --seconds 8 --speed .10 --hold-heading
```

保存した重みを別の物理エンジンで再生すると、接触や関節応答の違いによる影響を測れます。両方で使える平地の例です。Isaac Lab 専用のシーン設定は [11　世界の作り方](11-worlds.md) を参照してください。

```bash
duck sim legs_mj --engine isaac --seconds 8 --speed .10
duck sim legs_ix --engine mujoco --seconds 8 --speed .10
duck sim legs_ix --engine mujoco --seconds 8 --speed .05 --lateral .01 --yaw-rate .10
```

前後は ±0.10 m/s、左右は ±0.05 m/s、旋回は ±0.30 rad/s が指令範囲です。低速指令で足踏みが始まらない場合があります。`--hold-heading` は初期方位との差の 4 倍を旋回指令の範囲に制限して方策に渡す、再生時の補助制御です。非ゼロの旋回指令とは併用できません。ONNX 自体にはこの外側の制御は含まれません。

## 3　自分でモデルと報酬を変更する

`$T/legs_mj` の以下のファイルを編集します。学習済みの名前は再利用せず、比較用に新しいプロジェクトを作って変更してください。

| ファイル | 変更する箇所と効果 |
|---|---|
| model.py | Policy.step が観測を組み立てます。RhythmActor が転移なし、TransferActor が転移ありです。後者は低速域対策として前後指令を内部で 2 倍にし、エンジンごとに旋回補正の初期値を与えます。報酬と評価では元の速度を使います。 |
| reward.py | score が機体ごと・時刻ごとの報酬を返します。速度誤差、姿勢、左右の足首の交代、関節目標の変化量を使います。転倒後は報酬がゼロです。 |
| train.py | train_locomotion が停止、前進、後退、横移動、旋回の順に指令分布を広げます。保存名は順に rise、balance、steps、stride、walk です。update で GAE、確率比のクリップ、価値関数とエントロピーを使います。 |
| training.json、world.json | 並列数、反復数、乱数シード、物体配置を変えます。 |

例えば横滑りを減らすには、reward.py の `error` の分母を `[.05, .04, .25]` から `[.05, .02, .25]` にすると、横方向の同じ誤差に対する二乗項が 4 倍になります。旋回の偏りも調べる場合は第 3 成分を小さくします。速度報酬が小さくなりすぎると静止する場合もあるため、同じシードと指令で足の交代回数も比較します。

## 4　実機用の推論コードと照合する

入力はジャイロ 3、機体座標の重力方向 3、HOME からの相対関節角 15、関節速度 15、直前の出力 15、速度指令 3、予約 10、口の目標 1 の計 65 要素です。出力 15 要素を HOME に足して rad 単位の目標角を求めます。機体の真の並進速度と胴体位置は入力に使いません。

PC の Python で numpy と onnxruntime を使用します。`--shadow` は標準入力の記録を読むだけで、通信ノードを起動しません。学習終了時の評価記録を照合するには以下を実行します。

```bash
M="$R/training/legs_mj"
python3 sdk/robot/microduck/nodes/policy.py "$M/joint_policy.onnx" \
  --shadow --compare "$M/trajectory.csv" < "$M/samples.jsonl"
```

全時刻・全関節の絶対誤差が 0.00001 rad 以下なら、フレーム数と最大誤差が表示されます。再生結果を調べる場合は CSV と JSONL の両方を同じ `$R/sessions/legs_mj/joints-日時/` から読みます。出力した ONNX は walk 用です。別の段階とは一致しません。

保存済みの `duck_nodes record` の JSONL を使う場合は `--compare` とその引数を省きます。ready のセンサー標本を読み、指令がない場合は停止指令、home がない場合はモデルに保存した基準角を使います。これはオフライン推論です。実機での歩行やサーボの安全性を保証する試験ではありません。[12　実機に移す前の制限](12-joint-transfer.md) も確認してください。

## 5　転移学習したモデルの平地での測定例

前進指令 0.10 m/s、8 秒、転移あり、各段階 3 反復、6 台、seed 50 の各 1 試行です。前進量は最初の 1 秒を除いた世界 X 方向の変位、終了時の横ずれは世界 Y 座標の絶対値です。

| 学習 → 再生 | 方策単独の前進量 | 終了時の横ずれ | 方位保持時の前進量 | 終了時の横ずれ | 方位保持時の最大横ずれ |
|---|---:|---:|---:|---:|---:|
| MuJoCo → MuJoCo | 0.830 m | 0.063 m | 0.814 m | 0.040 m | 0.055 m |
| Isaac → Isaac | 0.805 m | 0.377 m | 0.791 m | 0.065 m | 0.134 m |
| MuJoCo → Isaac | 0.287 m | 0.737 m | 0.721 m | 0.037 m | 0.101 m |
| Isaac → MuJoCo | 0.686 m | 0.311 m | 0.814 m | 0.151 m | 0.160 m |

全試行で立位を保ち、足首の上下交代中に前進しました。足首の高低差は接地力の測定ではありません。歩行判定だけでは曲がって進む場合を見落とすため、manifest.json の max_cross_track_m、平均速度 mean_twist、3 軸の速度誤差 twist_rmse と trajectory.csv も確認します。これらの値は単一シードでの記録です。
