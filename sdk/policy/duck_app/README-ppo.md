# NAME　PPO で目標点まで歩く学習（Microduck）

`duck project new NAME --training --algorithm ppo`（`sac`、`bc` も同じ形）で作った学習用プロジェクトです。前方の目標点まで歩くモデルを、強化学習で学習します。ファイルはそのまま学習できる状態です。

モデルが出すのは、duck_bridge に送る指令（前後の速度、旋回の速度、頭のヨー、口の開き）です。関節は、純正の歩行ポリシーが robotd の中で動かします。

場所: `FOLDER`

## 用語

| 用語 | 意味 |
|---|---|
| 観測 | モデルの入力。自分の位置 x、y、向きと、目標点の x、y の 5 個（`io.yaml` の `model.inputs`） |
| 行動 | モデルの出力。前後の速度、旋回の速度、頭のヨー、口の開きの 4 個（`model.outputs`） |
| 方策 | 観測から行動を決める規則。ここでは `model.py` の `Model`。学習するのはこのモデルの重み |
| 報酬 | 1 ステップ（0.1 秒）ごとの「よさ」の点数。`reward.py` に書く |
| 試行（エピソード） | 目標点を 1 つ決めて、32 ステップ（3.2 秒）歩かせる 1 回分 |
| PPO | 強化学習の手法の 1 つ。試行を繰り返し、報酬の合計が増える向きに重みを少しずつ直す。1 反復（iteration）で全部のダックに 1 回ずつ試行させ、その結果で重みを直す |
| SAC、BC | `--algorithm sac` は別の強化学習の手法、`--algorithm bc` は教師データ `demonstrations.npz`（float32 の `x[N,5]`、`y[N,4]`）の動きをまねる学習 |
| CEM | 交差エントロピー法。このプロジェクトでは使わない（`--example goal` のサンプルの学習方法） |

## ファイル

| ファイル | 内容 | 自分で編集するか |
|---|---|---|
| `task.py` | 課題。目標点の出し方（`goals()`。前方 0.4〜0.8 m、左右 ±0.25 m）、成功と終了の条件（`outcome()`）、試行の長さ `STEPS` | ここを変えると課題が変わる |
| `reward.py` | 報酬（`reward()`）。近づいた距離、成功の加点、転倒の減点 | ここを変えると学び方が変わる |
| `model.py` | モデル（PyTorch）。`--model compact` は隠れ層 8、`--model wide` は 128 → 128 | 慣れてから |
| `train.py` | `train()` と `evaluate()` から SDK の PPO（`duck_ppo`）を呼ぶだけ | ふつうは変えない |
| `io.yaml` | 使う信号とモデルの入出力の並び | 変えない（task.py と reward.py が前提にしている） |
| `training.json` | `engine`（既定 `mujoco`）、`device`、`parallel`（既定 64）、`seed`、`iterations`（反復の回数。既定 50） | 必要なら |
| `project.json` | 種類の記録（`algorithm`、`model`） | 編集しない |

## 手順

自分で変えるなら、`task.py` → `reward.py` の順に読み、変えたら学習して成績を比べます。

1. 学習する（初回だけ、先に `duck stock setup` で学習イメージを作ります。初回の PPO は RSL-RL の wheel を取得して SHA-256 を照合します）。

   ```bash
   duck train NAME
   ```

   既定は MuJoCo、64 匹、50 反復です。CPU では 1 反復およそ 4 秒です。まず動くか確かめるだけなら `duck train NAME --iterations 4` で短く学習できます（ただし結果はこの名前で保存されます。やり直すときは `duck project delete NAME --results`）。

   Isaac Lab（NVIDIA GPU が必要）で学習するのは任意です。NVIDIA の使用条件を読んで同意した場合だけ、準備（docs/MD/User/Microduck/03-isaac.md）をしてから `ACCEPT_EULA=Y duck train NAME --engine isaac` を実行します。

2. 学習時の成績を見る。

   ```bash
   duck review NAME
   ```

   成功は「3.2 秒後に転倒せず、目標から 0.25 m 以内」です。止まる動作は確かめていません。

3. C++ アプリを作り、robotd SIM で確かめる。

   ```bash
   duck verify NAME --sim
   duck evaluate NAME --x 0.6 --y 0 --seconds 12
   duck play NAME --x 0.6 --y 0
   ```

   `verify --sim` は C++ の推論が学習時の PyTorch と一致するかを照合します。`evaluate` の合格は「目標から 0.25 m 以内に 1 秒とどまる」です（判定の違いは docs/MD/User/Microduck/02-mujoco.md の「成功の判定」）。アプリは `NAME-app` の名前で作られます。

## 学習をやり直す・比べる

- 同じ名前では学習結果を上書きしません。同じ名前で学習し直すときは `duck project delete NAME --results` で学習結果を消します（確認あり）。
- 結果を残して比べたいときは、別の名前でプロジェクトを作り、`task.py` と `reward.py` をコピーして学習します。

## 詳しい説明

- PPO の流れ（S1 と Microduck）: docs/MD/User/ppo.md
- モデルと評価指標の仕様: docs/MD/Technical/Isaac-PPO.md
