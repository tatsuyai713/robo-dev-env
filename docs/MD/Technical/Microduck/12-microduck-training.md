# 12　io.yaml の学習用プロジェクトを学習する仕組み（duck train）

この文書では、`duck project new 名前 --training` で作った学習用プロジェクトを `duck train 名前` で学習するときに、PC のどこで何が動き、結果がどう検査されて公開されるかを説明します。歩行モデルそのものを学習する `duck stock train` は別の仕組みで、[08](08-microduck-robotd-workflow.md) にあります。操作の手順は [User 02](../../User/Microduck/02-mujoco.md) と [User 03](../../User/Microduck/03-isaac.md)、PPO の実習は [共通実習　PPO](../../User/ppo.md) にあります。

## 全体の流れ

```mermaid
flowchart TB
  CLI["duck train 名前 ・ duck_project.py"] --> Check["設定と io.yaml の検査"]
  Check --> Lock["artifacts/.duck-train.lock を取る"]
  Lock --> Stage["results/training/.名前-XXXX/output に書く"]
  Stage --> Run["学習コンテナ ・ duck_learning.py"]
  Run --> Export["model.onnx、reference.npz、model.pt、manifest.json"]
  Export --> Convert["PC で onnx2c と C の照合"]
  Convert --> Judge["training.json の pass"]
  Judge -->|"合格、または pass なし"| Final["results/training/名前 に移す"]
  Judge -->|"不合格"| Failed["results/training/名前.failed-日時 に移す"]
  Run -->|"失敗、Ctrl+C"| Drop["途中のフォルダを消す"]
  Convert -->|"不一致"| Drop
```

実装は [duck_project.py](../../../../sdk/tools/duck_project.py) の `train()`、`train_command()`、`training_output()`、学習コンテナの中の [duck_learning.py](../../../../sdk/sim/learning/microduck/duck_learning.py)、変換と照合の [duck_app_io.py](../../../../sdk/policy/duck_app_io.py) と [onnx_c.py](../../../../sdk/policy/onnx_c.py) にあります。

## 学習を始める前の検査

| 検査 | 内容 |
|---|---|
| 種類 | project.json が `training` であること。アプリなら止まる |
| ファイル | `model.py`、`train.py`、`io.yaml` があり、io.yaml の `model:` が学習に使える形であること（`duck project generate` の済んだ状態） |
| 設定 | training.json、`duck config` の `train.*`、コマンドの指定の順に重ね、engine（`mujoco`、`surrogate`、`isaac`）、seed（0 以上）、parallel（1〜8192）、device（`auto`、`cpu`、`gpu`）を確かめる。training.json に書けるのはこの 4 つと `pass`、`randomize` だけ |
| 目標追従のサンプル（`--algorithm ppo/sac/bc`） | engine が `isaac` か `mujoco`、`iterations` が 1 以上の整数。`bc` はプロジェクトに `demonstrations.npz` が必要 |
| 結果の名前 | `results/training/名前` がすでにあれば止まる。上書きはしない（`duck project delete 名前 --results` で消してから学習し直す） |
| Isaac | `ACCEPT_EULA=Y`、`dev-env/vendor/microduck-policies/velstand.onnx`、`dev-env/artifacts/isaac/microduck/microduck.usd` |
| MuJoCo、surrogate | 学習イメージ `robot-dev-microduck:cuda12.9` と学習用の Python 環境 `dev-env/artifacts/microduck-training-env`（どちらも `duck stock setup` が作る） |
| GPU（MuJoCo、surrogate） | device が `cpu` でなく、Docker が NVIDIA GPU を渡せるときだけ `--gpus all` を付ける。`gpu` を指定しても渡せなければ、そう表示して CPU で学習する |

## ロックと途中のフォルダ

`duck train` は `dev-env/artifacts/.duck-train.lock` を `flock` で排他的に取ります。ほかの `duck train` が持っていれば「ほかの duck train が実行中です。終わるのを待っています…」と表示し、空くまで待ちます。`duck project delete` で学習用プロジェクトを消すときも同じロックを確かめ、学習中なら止まります。

ロックを取ったあと、`results/training/` の中に `.名前-` で始まる一時フォルダを作り、学習コンテナはその中の `output/` に書きます。すべての検査に合格したときだけ、`output/` を `results/training/名前` に名前を変えて移します。同じファイルシステムの中の名前の変更なので、途中まで書いた結果が `results/training/名前` に見えることはありません。学習の失敗、Ctrl+C（コンテナに `docker stop -t 5`）、C の照合の失敗のときは、一時フォルダごと消えます。コンテナの中の duck_learning.py も、例外のときは自分の `output/` を消します。

## 学習コンテナ

| engine | 起動するもの | 中で動くもの |
|---|---|---|
| `mujoco`、`surrogate` | `docker run --rm --name robot-dev-duck-train-名前-PID`。PC のユーザーの UID と GID、`--shm-size 1g`、`HOME=/tmp`。`dev-env`、`sdk`、`workspace` をマウント | 学習用環境の Python で `duck_learning.py`。mujoco_warp と CUDA のキャッシュは `dev-env/artifacts/microduck-training-cache/` に残す |
| `isaac` | `./dev-env/scripts/workspace run --rm` で compose の `isaac` サービス。`sdk`、velstand、プロジェクトは読み取り専用、結果の親フォルダを `/result` にマウント | `isaaclab.sh -p isaac_train.py`。Kit をヘッドレスで起動してから `duck_learning.main()` を呼ぶ。Kit が root で動くので、結果のファイルの所有者を結果フォルダの持ち主に戻す |

duck_learning.py は次の順に進みます。

1. `io.yaml`、`model.py`、`train.py`（目標追従のサンプルは `task.py`、`reward.py`。プロジェクトになければ [examples/ppo](../../../../sdk/policy/duck_app/examples/ppo) のもの）の SHA-256 を記録する。
2. io.yaml の `model:` と model.py の `Model` の入出力が合っているかを確かめる（目標追従のサンプルは goal の例と同じ入出力であることも）。
3. training.json の `randomize` を読み、計算に使う装置を決める（`auto` の決め方は [User 02](../../User/Microduck/02-mujoco.md)）。
4. `train.py` の `train(run)` を呼び、学習したモデルを受け取る。`evaluate(model, run)` があれば呼んで成績を受け取る。
5. モデルを書き出す（次節）。学習に使ったファイルを結果に写し、1 の SHA-256 と比べる。学習中に書き換えられていれば失敗にする。
6. 設定、装置、GPU 名、時間、engine ごとの env-steps/s、評価、各ファイルの SHA-256 を `manifest.json` に書く。

`run.envs()` が返す学習用 SIM（MuJoCo、surrogate、Isaac Lab）の中身と、純正の歩行ポリシー velstand を 50 Hz で動かす仕組みは [User 02](../../User/Microduck/02-mujoco.md) と [強化学習の環境](../Environment/06-learning.md) にあります。

## ONNX への書き出しと C の照合

```mermaid
flowchart TD
  Net["Model ・ PyTorch"] -->|"torch.onnx.export ・ opset 17"| Onnx["model.onnx"]
  Net -->|"64 組の入力"| Ref["reference.npz"]
  Onnx -->|"onnx2c"| C["model.c と model.hpp"]
  C -->|"gcc と g++ でビルドして実行"| Out["C の出力"]
  Ref --> Cmp["最大差 1e-4 以下"]
  Out --> Cmp
  Cmp -->|"アプリを作るとき 16 組"| Self["model_reference.hpp ・ --self-test"]
```

- **書き出し（コンテナの中）。** 入力の数を n として、−2〜2 の一様乱数 64 組（最初の 1 組は 0）をモデルに通し、出力が形 (1, 出力の数) で有限であることを確かめます。`torch.onnx.export`（opset 17、`dynamo=False`）で `model.onnx` を書き、入力と出力を `reference.npz`、重みを `model.pt` に保存します。ONNX にない演算を使うと、ここで止まります。
- **照合（PC）。** コンテナが終わったあと、`duck train` が `duck_app_io.convert()` を呼びます。manifest.json の SHA-256 と結果のファイルを比べ、[onnx2c](../../../../dev-env/vendor/onnx2c)（環境変数 `ONNX2C` にも PATH にもなければ、`dev-env/scripts/build-onnx2c` がビルド）で `model.onnx` を C に変換します。その C を `model.hpp` と一緒に PC の gcc と g++（`-O1`）でビルドし、`reference.npz` の 64 組をすべて通して、PyTorch の出力との差の最大が 1e-4 以下で有限であることを確かめます。合わなければ、ずれた入力と両方の出力を表示して止まり、結果は公開しません。テンソルの値で分岐の回数が変わる `forward()` は ONNX に書き出すと形が固定されるので、ここで見つかります（分岐は `torch.where` で書きます）。
- **アプリを作るとき。** `duck project new アプリ --from 名前` も同じ `convert()` をやり直し、64 組のうち最初の 16 組を `model_reference.hpp` に入れます。SIM 用のビルドの ctest と、機体への配布の前の `--self-test` が、この 16 組で C のモデルを確かめます。

## 合格基準（pass）

training.json に `pass` があると、`evaluate()` の成績と比べます。`{"min": {"success_rate": 0.9}}` のように、`min` は下限、`max` は上限です。成績に数値の項目がないときも不合格です。不合格の結果は `results/training/名前.failed-日時` に移し、理由を表示して終わります。この名前の結果からはアプリを作れません。`pass` がなければ、成績にかかわらず公開します。

## 目標追従のサンプル（duck_ppo.py）

`--algorithm ppo|sac|bc` で作るプロジェクトの `train.py` は、[duck_ppo.py](../../../../sdk/sim/learning/microduck/duck_ppo.py) の `train()` と `evaluate()` を呼ぶだけです。

```mermaid
flowchart TD
  Task["task.py ・ goals、outcome"] --> Env["GoalEnv ・ 0.1 秒ごと"]
  Reward["reward.py ・ reward"] --> Env
  Env <-->|"指令と観測"| Envs["run.envs ・ 学習用 SIM と velstand"]
  Env --> Core["rl_core.train_policy"]
  Core -->|"ppo"| PPO["RSL-RL 3.0.1 の PPO"]
  Core -->|"sac"| SAC["learn_sac"]
  Core -->|"bc"| BC["learn_bc ・ demonstrations.npz"]
  PPO --> Model["model.py の Model"]
  SAC --> Model
  BC --> Model
```

| 項目 | 内容 |
|---|---|
| 1 回の試行 | `task.py` の `STEPS`（サンプルは 32）× 0.1 秒。アプリの推論と同じ 10 Hz |
| 目標と判定 | `task.goals()` が目標を決め、`envs.set('target', …)` で入力に渡す。`task.outcome()` が成功と終了を返す。転倒は常に失敗 |
| 終わった機体 | 次のリセットまで速度 0 の指令を送り、判定を保つ |
| 報酬 | `reward.py` の `reward(envs, previous, distance, success, terminated, truncated)`。機体ごとに 1 つの値 |
| PPO | RSL-RL の `ActorCritic` の actor を model.py の `Model` に置き換えて学習する。critic は 64、64 の tanh。1 反復に 32 ステップを集め、4 エポック、4 ミニバッチで更新し、反復ごとにリセットする。反復数は training.json の `iterations` か `--iterations` |
| RSL-RL | PPO の engine は `mujoco` か `isaac`（surrogate は不可）。MuJoCo の学習コンテナでは、`rsl_rl_lib-3.0.1` の wheel を初回に取得し、SHA-256 を照合してから `dev-env/artifacts/microduck-training-cache/` に置き、`PYTHONPATH` で読み込む（`duck_project.py` の `prepare_ppo`）。Isaac のイメージには `rsl-rl-lib==3.0.1` がビルド時に入っている（`dev-env/containers/Isaac.Dockerfile`）ので、この wheel は取得も受け渡しもしない |
| 停止の判定 | `Model` に `stop` があれば、その値は学習しない（ひな形のしきい値のまま） |
| 評価 | プロジェクトの task.py と reward.py ではなく、SDK の [examples/ppo](../../../../sdk/policy/duck_app/examples/ppo) のものを使う共通の試験（`protocol: sdk_holdout`）。台数は parallel と 64 の小さいほう、ばらつきなし、seed は `EVAL_SEED`。成功率、成功数、転倒数、平均距離、半径などを返す |

評価が共通なので、報酬や課題を変えたプロジェクトどうしでも成績を比べられます。この評価は 3.2 秒後の距離だけで判定するので、停止や位置の保持は確かめません（[User 02 の判定の違い](../../User/Microduck/02-mujoco.md#6成功の判定コマンドごとの違い)）。学習したモデルは、アプリにしてから `duck sim` や `duck evaluate` で robotd SIM の上で確かめます。
