# 03　Isaac Sim での学習（Microduck）

Isaac のイメージは、[01 のセットアップ](01-drive.md) で作成済みです。02 の MuJoCo で学習を終えている場合は、この章を飛ばして [04](04-application.md) に進めます。

この章には NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されるかどうかを見てください。次のコマンドは、イメージを作り直す場合にだけ実行します。

```bash
./dev-env/scripts/isaac build
```

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## io.yaml のプロジェクトで PhysX を使う

[02 の目標点サンプル](02-mujoco.md) を Isaac Lab で学習します。作成済みの USD がある場合は最初のコマンドを省けます。学習結果の名前は毎回変えてください。

```bash
ACCEPT_EULA=Y ./dev-env/scripts/isaac import-microduck
duck project new physxgoal --training --example goal
ACCEPT_EULA=Y duck train physxgoal --engine isaac --parallel 64 --device auto
cat workspace/microduck/results/training/physxgoal/manifest.json
```

このサンプルは交差エントロピー法で、速度と頭の向きを決める上位モデルを学習します。軽量な surrogate で探索した後に、PhysX で調整と評価を行います。`--parallel` は 8 の倍数にします。`auto` は CUDA が利用可能な場合に PhysX に GPU を使い、少数の surrogate は CPU で計算します。`--device cpu` でも Isaac の起動には NVIDIA GPU が必要です。

- `run.envs()` は USD を複製した並列シーンを使います。物理は 200 Hz、純正 velstand の歩行推論と指令平滑化は 50 Hz、サンプルの上位モデルは 10 Hz です。初期化時は 1 秒間、静止指令で姿勢を整えます。
- シーンは学習と評価で共有します。初回に `parallel`、初回の台数、評価用の 64 のうち最大の台数を確保します。異なる台数に切り替えるときは毎回 `envs.reset()` から始めてください。MuJoCo 学習は別の実験名で起動します。
- `manifest.json` の `throughput.isaac` で物理に使った装置とステップ数を確認できます。`evaluation` の到達率と転倒数は通常条件と乱れありの条件を分けて読みます。PhysX のサーボモデルと真の位置から作るオドメトリには実機との差があります。
- 学習後は [04](04-application.md) で ONNX から C++ アプリを生成し、[05](05-sil.md) の robotd SIM（MuJoCo）で動作を確かめます。io.yaml のアプリ自体の実行には `duck sim APP --engine mujoco` を使います。

## PPO で目標追従を学習する

```bash
duck project new duckppo --training --algorithm ppo
ACCEPT_EULA=Y duck train duckppo --engine isaac --parallel 64 --iterations 50
duck review duckppo
```

既定は Isaac の 64 並列、50 反復です。目標追従モデルの上位指令を RSL-RL で学習し、歩行は純正 velstand が担当します。1 回の収集は 0.1 秒 × 32 ステップです。評価は前方 0.4〜0.8 m、左右 ±0.25 m の目標に対し、転倒せず終了時に距離が 0.25 m 以内なら成功です。この判定だけでは停止や位置の保持を確認できません。反復数はタスクの成績に応じて調整してください。

別の学習名で `--engine mujoco` も指定できます。初回はコンテナ内で RSL-RL 3.0.1 の wheel を取得して SHA-256 を照合します。

## 学習名から SIM で検証する

以下のコマンドは `physxgoal-app` という推論アプリを自動生成します。学習名は 45 文字までです。すでに同名のアプリがある場合は、学習名と ONNX の SHA-256 を照合し、一致しなければ停止します。

```bash
duck build physxgoal --sim
duck verify physxgoal --sim
duck evaluate physxgoal --engine mujoco
duck play physxgoal --engine mujoco --x 0.8 --y 0
duck review physxgoal
duck review physxgoal --json
```

- `verify --sim` は PC 用にビルドし、CTest で C++ アプリの `--self-test` を実行します。学習時の PyTorch の参照出力と C の推論結果を照合します。機体内の静止推論には対応していません。
- `evaluate` は robotd SIM の MuJoCo で目標追従を 1 回試します。`play` は同じ試験をライブ表示します。画面が不要なら `--no-live` を指定します。既定の目標は前方 0.8 m、上限は起立動作を含めて 30 秒です。`--x`、`--y`、`--seconds` で変更できます。
- 合格条件は、転倒せず目標から 0.25 m 以内に 1 秒間とどまることです。距離は MuJoCo の真値で判定します。学習時の複数条件の成功率と、単一目標でのアプリ試験は区別して確認してください。
- `review` は学習時評価と `workspace/microduck/results/evaluation/physxgoal/` に保存した検証記録を表示します。MCAP は [07](07-review.md) の手順で再生できます。アプリに独自の名前を付ける場合は [04](04-application.md) の手順を使います。

SIM の常駐アプリを管理する場合は `duck deploy physxgoal --sim` で登録し、`duck project start physxgoal-app --sim` で起動してから `duck project status physxgoal-app --sim` で確認します。試験後は `duck project remove physxgoal-app --sim` で登録を削除できます。**deploy で `--sim` を省略すると実機への配布と起動になります。**

---

[次へ　04　学習結果から C++ アプリを作り、SIM で動かす](04-application.md)
