# S1・Microduck の PPO 学習と SIM 検証

両機種とも `project new --training --algorithm ppo` で目標追従プロジェクトを作成します。学習エンジンは `train --engine mujoco` または `train --engine isaac` で選びます。学習名は機種内で一意にし、アプリを自動生成する場合は英小文字で始まる英小文字・数字・ハイフン・アンダースコアの 45 文字以内にします。

## 共通 CLI と学習アルゴリズム

[共通 CLI](Robot-SDK.md) では `robot s1` または `robot duck` に操作を続けます。学習方式はプロジェクト作成時、または workflow の `--algorithm` で選びます。

| 方式 | 学習データ | 反復数の意味 |
| --- | --- | --- |
| PPO | 並列環境のロールアウト、RSL-RL | データ収集と方策更新の回数 |
| SAC | GPU または CPU 上のリプレイバッファ、2 本の Q 関数、温度係数の自動調整 | 既定で 32 ステップずつの収集と更新 |
| BC | demonstrations.npz の観測と教師出力 | 教師データ全体の学習回数 |
| CEM | 目標追従サンプルでの候補評価 | workflow の `--algorithm cem` で選択。設定は機種別 |

共通学習 API は run.seed を Python、NumPy、PyTorch に設定します。モデル初期化と環境の乱数は呼び出し側でも指定します。BC の観測幅と出力幅はモデルに合わせます。SAC は run.target_entropy（既定は行動次元数の負値）で目標エントロピーを設定できます。Python で run.sac_checkpoint に保存先を指定すると各反復後に保存し、run.sac_resume に読み込み元を指定すると学習器とリプレイバッファを復元します。iterations は通算の反復数です。物理環境はリセットされます。

```bash
robot s1 workflow sacgoal --algorithm sac --engine mujoco --parallel 16 --iterations 8
robot duck workflow sacwalk --algorithm sac --engine mujoco --model wide --parallel 16 --iterations 4 --until verify
robot s1 experiments --algorithm sac
robot duck experiments --html walk-report.html
```

experiments は保存済み ONNX の SHA-256 を照合し、学習条件と評価値を一覧にします。HTML はブラウザー内で絞り込める静的なスナップショットです。保存先には未使用のファイル名を指定します。

### 環境の拡張

`sdk/sim/learning/rl_core.py` の TrainingEnv は num_envs、device、reset、step を持つベクトル環境です。reset は観測辞書と補足情報を返します。step は行動のバッチを受け、観測辞書、報酬、終了、打ち切り、補足情報を返します。観測辞書の policy は環境数を第 1 軸に持つテンソルです。報酬は浮動小数点、終了と打ち切りは bool で、いずれも形状は環境数の 1 次元です。

- S1 は機体座標に変換した目標の 2 成分を学習に使います。task.py の targets、terminated、HORIZON が学習時の目標、到達判定、制限時間を定義します。reward.py の reward は距離の変化と到達に応じた値を返します。
- Duck は位置・向き・目標の 5 成分を使います。task.py の goals、outcome、STEPS が目標、成功・終了、試行長を定義します。reward.py で前進、転倒、成功を採点します。終了済みの機体には指令ゼロを送り、次の一括リセットまで報酬をゼロにします。
- 両機種の task.py の START_FRACTION は目標分布の初期幅です。1.0 で固定、0.5 では半分の幅から反復ごとに全幅まで広げます。set_progress が 0〜1 の進行度を受け取り、次の目標生成に適用します。評価は SDK の固定条件で行います。物理条件の範囲は training.json の randomize で設定します。
- 独自のオンライン学習では train.py の機種別 train 呼び出しの前に `run.learner = my_learner` を設定します。関数は `my_learner(run, env, actor, *, actions, steps, reset_each)` の形式で actor の重みを更新します。観測前処理と物理操作は機種別アダプターが担当します。

### 教師モデルから小型モデルへ

以下は学習済みの同じ機種の教師を使います。demonstrate は合成した姿勢と目標を教師 ONNX に入力し、既定 4096 件を生成します。BC は約 10% を検証用に分けます。実機の軌跡を再現するデータではありません。

```bash
robot s1 project new student --training --algorithm bc --model compact
robot s1 demonstrate sacgoal student --samples 4096
robot s1 train student --engine mujoco --device cpu --parallel 32 --iterations 24
robot s1 verify student --sim
robot duck workflow student --algorithm bc --teacher sacwalk --engine mujoco --parallel 64 --iterations 24 --x 0.6 --seconds 12
```

手持ちの教師データを使う場合はプロジェクト内に demonstrations.npz を置きます。x は形状 (N, 5)、y は S1 が (N, 2)、Duck が (N, 4) の有限な float32 配列です。列順は io.yaml のモデル入出力順で、N は 2 以上です。教師に使うモデルの到達と停止の評価を先に確認してください。

## モデルの選び方

`--model compact` が既定です。隠れ層の数と幅を変えて比較するには、別の学習名で `--model wide` を指定します。機種ごとに入出力と速度制限は共通です。Microduck の wide は目標方向を使う旋回制御も含むため、層の幅だけを比べる実験には両方の旋回制御をそろえてください。

| 機種 | compact の隠れ層・パラメーター数 | wide の隠れ層・パラメーター数 |
| --- | --- | --- |
| S1 | 64・256 | 128 → 64・8,576 |
| Microduck | 8・60 | 128 → 128・17,412 |

```bash
s1 workflow navwide --model wide --engine mujoco --device cpu --parallel 32 --iterations 16
s1 review navwide
duck project new walkwide --training --algorithm ppo --model wide
duck train walkwide --engine mujoco --device cpu --parallel 64 --iterations 4
duck verify walkwide --sim
duck evaluate walkwide --engine mujoco --x 0.6 --y 0 --seconds 12
duck review walkwide
```

`project.json` の `model` は作成時の選択です。実際に学習に使う層は `model.py` の USER CODE 区画で編集できます。異なる構成を比較するときはエンジン、並列数、反復数、シードと判定条件をそろえます。参照値試験に合格したモデルでも、閉ループで止まれるかは別に評価します。

## 実行環境と検証範囲

[両機種の PPO 実習](../User/ppo.md) に作成から再生までの操作をまとめています。

| 対象 | S1 | Microduck |
|---|---|---|
| 学習 | MuJoCo または Isaac Lab | MuJoCo または Isaac Lab |
| 生成アプリの再生 | MuJoCo または Isaac | robotd と MuJoCo |
| `verify --sim` | 参照入力の照合 | 参照入力の照合 |
| 実機への配布 | Wi-Fi、Android ARMv7 | SSH、Yocto AArch64 |

## 学習・推論の構成

| 段階 | S1 | Microduck |
| --- | --- | --- |
| PPO の既定 | Isaac、256 並列、50 反復 | Isaac、64 並列、50 反復 |
| 上位制御 | 50 ms ごとに機体座標の並進速度を計算 | 100 ms ごとに歩行の上位指令を計算 |
| Isaac | DirectRLEnv の剛体にローラー方向の駆動力を適用 | InteractiveScene に関節付き機体を複製し、純正歩行モデルで駆動 |
| MuJoCo | 並列の車体を CPU で積分 | CPU の並列物理環境で関節を駆動 |
| 学習後の評価 | 16 秒以内に半径 5 cm に入った最初の時刻を記録 | 3.2 秒後に転倒せず半径 25 cm 以内なら成功 |

Isaac Sim 5.1、Isaac Lab 2.3.1、RSL-RL 3.0.1、TensorDict 0.8.3 の組み合わせを Isaac イメージで使います。S1 の MuJoCo イメージは PyTorch 2.9.1、RSL-RL 3.0.1、TensorDict 0.10.0 を使います。PPO は両機種とも 1 反復あたり 32 ステップ分の観測、行動、報酬を収集します。Isaac の GPU 学習は環境をまとめてテンソル演算し、物理状態を GPU 上で扱います。CPU 物理と GPU 推論を組み合わせる場合には装置間転送が発生します。

S1 は位置、ヨー角、目標座標の 5 入力から機体座標の相対目標を計算し、actor の 2 出力を速度に変換します。目標近傍では速度をゼロにします。学習環境は `sdk/sim/learning/s1/ppo_env.py` と `ppo_mujoco.py`、共通の PPO 更新は `ppo_isaac.py` にあります。Isaac での C++ 再生は並進に PhysX、車輪と旋回に MuJoCo を使う構成です。実機の接触・滑りの再現精度は別途測定が必要です。

Microduck は `sdk/sim/learning/microduck/duck_ppo.py` が目標生成、報酬と更新を担当します。`isaac_bodies.py` が PhysX と歩行制御を接続します。目標追従の学習対象は上位指令です。歩行の関節制御には velstand を使います。

wide は機体から見た目標の横方向成分を距離で割った値を y とし、ネットワークの旋回出力 u を補正量として使います。旋回指令は `TURN × tanh(2.0 × y + 0.25 × u)` です。u は −1〜1 なので、目標方向の偏りが大きいときに補正だけで旋回が逆向きになることを防ぎます。停止範囲内では前進と旋回をゼロにします。

### プロジェクトから生成アプリまで

1. `workspace/機種/training/学習名/` に入出力定義 `io.yaml`、モデル `model.py`、学習処理 `train.py`、課題 `task.py`、報酬 `reward.py`、設定 `training.json` を置きます。機種は `s1` または `microduck` です。反復数は `iterations`、乱数は `seed`、環境数は `parallel` で指定します。
2. `results/training/学習名/` に PyTorch、ONNX、参照入出力と学習条件を保存します。学習結果に応じた出力制限は [設定の pass](../User/config.md) で指定します。
3. 学習名からのアプリ生成では `app/学習名-app/` を使用します。同名の既存アプリは学習元と ONNX の SHA-256 を照合します。ONNX から onnx2c で C の推論処理を生成し、[C++ の観測・指令 API](Environment/17-policy-api.md) と組み合わせます。新しいモデルはプロジェクト内に定義し、入出力の順序、対応する演算、参照出力との一致を確認します。目標追従の評価器には機種固有の入出力が必要です。
4. S1 の `evaluate` は保存した ONNX を読み、通常条件と観測ノイズ・指令遅延・摩擦・質量・駆動力を変えた外乱条件で独立に試験します。PPO の transfer は既定で学習並列数と 64 の小さい方を各条件の試行数とし、シード 20261214 を使います。
5. `s1 review` は MuJoCo の軌跡から同じ入力を生成 C に与えて ONNX との最大絶対差を表示します。Isaac の学習後評価と条件が一致する場合は通常条件の到達率と時間も比較します。C の出力照合と、C++ アプリを閉ループで動かす SIL は別の試験です。Duck の `review` はモデルと対応する試験結果や記録を表示します。

[PPO・SAC・BC の測定条件と試験結果](../Research/learning.md)

## 機体内での検証範囲

S1 の USB 接続は setup と restore に使います。deploy は Wi-Fi で生成アプリを配布し、推論は機体側で行います。`verify` は同じモデルから作る一時検証用プログラムで、参照入力と 200 件のオドメトリを使って機体内の推論を測ります。速度指令は発行しません。配布済みバイナリ自体の動作試験は別途必要です。`verify --sim` は PC 上の参照入力試験に限定されます。Microduck の verify は SIM 専用です。
