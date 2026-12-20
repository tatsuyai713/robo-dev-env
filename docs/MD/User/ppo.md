# PPO で目標追従を学習して SIM で評価する

PPO は仮想機体の試行から制御方策を学ぶ強化学習手法です。この章は PC だけで完了します。[開発環境](../../../dev-env/README.md) を起動し、開発コンテナの端末で `/robo-dev-env` を開いてください。機種と学習環境を一つ選び、該当するブロックを上から順に実行します。実験名は未使用のものにしてください。

| 工程 | 確認すること |
|---|---|
| project new、train | `workspace/s1` または `workspace/microduck` の `results/training/実験名/` に学習結果がある |
| verify --sim | 生成したプログラムが参照入力に対して期待する値を返す |
| evaluate、play | 目標への到達や停止を確認する。参照入力の一致だけでは走行性能は分からない |
| review | 実験の条件と結果を確認する |

## MuJoCo だけで学習・検証する

開発環境のターミナルで実行します。S1 は `dev-env/scripts/setup-s1-sim` で SIM イメージを準備します。Microduck は [MuJoCo の準備](Microduck/02-mujoco.md)（最初に一度 `duck stock setup`）と純正の歩行モデル velstand が必要です。初回の Duck PPO は RSL-RL の wheel を取得し、SHA-256 を検査して学習プロセス専用に読み込みます。どちらも Isaac の起動は不要です。

### S1

```bash
s1 project new navmj --training --algorithm ppo
s1 train navmj --engine mujoco --device cpu --parallel 32 --iterations 16
s1 evaluate navmj --engine mujoco
s1 play navmj --engine mujoco
s1 verify navmj --sim
s1 review navmj
```

S1 の PPO プロジェクトの既定（training.json）は MuJoCo、CPU（装置 auto）、32 台、50 反復です。`s1 train navmj` だけでも MuJoCo で学習し、数十秒で終わります。Isaac の使用条件の同意は要りません。上の例の `--iterations 16` は動作確認用の短い学習です。報酬は学習プロジェクトの `reward.py`、課題（目標の置き方と終了条件）は `task.py` にあります（プロジェクトの README.md）。`s1 evaluate` は成功数と判定を日本語で要約します。全数値は `--json` か、表示される `summary.json` で見ます。

プロジェクト作成から生成 C++ アプリの MuJoCo 試験までを一括で実行する例です。通常・外乱の両条件で到達率が 90% 以上の場合にアプリを生成します。

```bash
s1 workflow navbatch --engine mujoco --device cpu --parallel 32 --iterations 16 --min-success 0.9
```

- `--engine` を省くと MuJoCo で学習します（`s1 train` と同じ）。NVIDIA の使用条件に同意して `ACCEPT_EULA=Y s1 workflow navisaac --engine isaac` と実行すると、学習・評価・生成アプリの SIM 実行に一貫して Isaac を使います。`duck workflow` も同じです。
- `--dry-run` で工程を表示します。`--until train|evaluate|export|sim` で終了工程を選びます。既定は sim です。実機への転送は含みません。`duck workflow` の工程は違い、`--until train|verify|evaluate|review`（既定は review）です（[Microduck の duck workflow](Microduck/02-mujoco.md#duck-workflow-で学習から評価までを一度に行う)）。
- 同じ引数に `--resume` を付けると、学習条件と成果物のハッシュを照合して完了済みの学習結果を再利用します。重みの追加学習には対応していません。
- `s1 results navmj --compare navbatch --json` は、シナリオ、シード、試行数、制御周期、判定条件などが一致する独立評価を比較します。

### Microduck

```bash
duck project new walkmj --training --algorithm ppo
duck train walkmj --iterations 4
duck build walkmj --sim
duck verify walkmj --sim
duck evaluate walkmj --x 0.6 --y 0 --seconds 12
duck play walkmj --no-live
duck review walkmj --json
```

Microduck の PPO プロジェクトの既定（training.json）は MuJoCo、64 並列、50 反復、装置 auto です。`--engine` を付けなくても MuJoCo で学習し、Isaac の使用条件の同意は要りません。上の例の `--iterations 4` は動作確認用の短い学習です（CPU で 1 反復およそ 4 秒）。本番の学習は別の名前で `duck train 名前`（50 反復）とします。同じ名前で学習し直すときは `duck project delete walkmj --results` で学習結果を消します。`verify --sim` は CTest で生成アプリの参照値試験を実行します。`evaluate` は robotd と生成した C++ アプリを MuJoCo に接続し、転倒の有無、到達時間、目標からの最終距離、範囲内の保持を記録します。学習時の成功（3.2 秒後に 0.25 m 以内）と `evaluate` の合格（0.25 m 以内に 1 秒とどまる）は条件が違います（[判定の違い](Microduck/02-mujoco.md#6成功の判定コマンドごとの違い)）。ライブ表示は [Microduck の手順](Microduck/03-isaac.md) にあります。

## Isaac で学習・評価する

[環境の準備と NVIDIA 利用条件](../Technical/Environment/06-learning.md) を確認し、同意した場合に限り、実行するシェルで `export ACCEPT_EULA=Y` を指定します。Isaac を使うときは `--engine isaac` を付けます。S1 では、装置 auto の Isaac は CPU で計算します（上限の 4096 台まで CPU のほうが速いと測定済み）。GPU で計算するには `--device gpu` を付け、メモリに合わせて並列数を調整します。Microduck では、装置 auto の Isaac は CUDA が使えれば GPU で計算します（「Isaac Lab では CUDA を利用」と表示。[Microduck の 03](Microduck/03-isaac.md)）。

```bash
s1 project new navigation --training --algorithm ppo
s1 train navigation --engine isaac --parallel 4096
s1 play navigation --engine isaac
s1 evaluate navigation --engine isaac
s1 build navigation
s1 verify navigation --sim
s1 review navigation
```

S1 の `play` と `evaluate` は、コマンドの `--engine`、明示した `sim.engine`、学習時のエンジンの順に選択します。学習が planar で指定がなければ MuJoCo を使用します。

`s1 evaluate navigation --engine isaac` は保存した ONNX を Isaac イメージ内の ONNX 参照実装で実行し、PhysX 上で標準・外乱の両条件を評価します。`--json` を付けると標準出力には評価結果だけが入り、Isaac の起動ログは標準エラーに出ます。

`play` は生成アプリを SIM で実行し、MCAP を保存します。S1 のライブ表示には `--live` を付けます。`build` は S1 向け ARM アプリを生成します。デスクトップの常駐 SIM に登録する場合は次のように操作します。

```bash
s1 deploy navigation --sim
s1 project start navigation-app --sim
s1 project stop navigation-app --sim
s1 project remove navigation-app --sim
```

Microduck は [Isaac の準備と USD の生成](Microduck/03-isaac.md) を済ませます。学習時に Isaac Lab の並列シーン上で関節を駆動します。生成アプリも同じ PhysX の歩行制御で再生・評価できます。

```bash
duck project new walkgpu --training --algorithm ppo
duck train walkgpu --engine isaac
duck verify walkgpu --sim
duck evaluate walkgpu --engine isaac --x 0.6 --y 0 --seconds 12
duck review walkgpu
```

## SIM の次に進む

実機を使う場合は、先に [S1 の登録と配布](RoboMaster-S1/07-deploy.md) または [Microduck の接続と管理](Microduck/06-deploy.md) で対象、停止方法、常駐アプリを確認します。上の SIM 用コマンドの `--sim` を外すと実機を対象とする操作があります。

[モデル・評価指標の仕様](../Technical/Isaac-PPO.md) ｜ [ユーザーガイド](README.md)
