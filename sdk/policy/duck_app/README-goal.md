# NAME　目標点まで歩くサンプル（Microduck、交差エントロピー法）

`duck project new NAME --training --example goal` で作った、完成済みの学習用プロジェクトです。床の目標点まで歩いて止まり、歩いている間は頭を目標へ向け、着いたら口を開けるモデルを学習します。ファイルはそのまま学習できる状態です。

モデルが出すのは、duck_bridge に送る指令（前後の速度、旋回の速度、頭のヨー、口の開き）です。関節は、純正の歩行ポリシーが robotd の中で動かします。

場所: `FOLDER`

## 用語

| 用語 | 意味 |
|---|---|
| 観測 | モデルの入力 `x`。ここでは自分の位置 x、y、向きと、目標点の x、y の 5 個 |
| 行動 | モデルの出力 `y`。前後の速度、旋回の速度、頭のヨー、口の開きの 4 個 |
| 方策 | 観測から行動を決める規則。ここでは `model.py` の `Model` |
| 報酬 | 1 ステップごとの「よさ」の点数。`train.py` の `episodes()` の中で計算する |
| 試行（エピソード） | ダックを開始位置に立たせ、着くか時間切れか転ぶまで歩かせる 1 回分 |
| CEM（交差エントロピー法） | このサンプルの学習方法（`search()`）。重みを少しずつ変えた候補を同時に試し、報酬の合計が上位の候補を残すことを繰り返す。勾配は使わない |
| PPO | 強化学習の手法の 1 つ。このサンプルでは使わない。PPO のサンプルは `duck project new 名前 --training --algorithm ppo` で別に作る |

## ファイル

| ファイル | 内容 | 自分で編集するか |
|---|---|---|
| `io.yaml` | 使う信号（odom、target、velocity、head、mouth）と、モデルの入出力の並び | 最初はそのまま |
| `model.py` | モデル（PyTorch）。目標の方角と近さを特徴にして、隠れ層 8 の小さなネットワークで指令を出す。重みは 60 個 | 慣れてから |
| `train.py` | 課題（`tasks()`）、報酬（`episodes()` の中）、学習方法（`search()`、CEM）、評価（`evaluate()`） | まずここを読む |
| `training.json` | 学習の設定。`engine`（`mujoco`）、`device`、`parallel`（同時に歩かせるダックの数）、`seed`、`randomize`（ばらつき） | 必要なら |
| `project.json` | 種類の記録 | 編集しない |

自分で書く場所は、各ファイルの `USER CODE BEGIN` から `USER CODE END` までの区画です。区画の外は `duck project generate NAME` のたびに `io.yaml` から作り直されます。

## 手順

1. そのまま学習する（初回だけ、先に `duck stock setup` で学習イメージを作ります）。

   ```bash
   duck train NAME
   ```

   学習は 2 段階です。最初に軽い surrogate（robotd SIM の速度応答に合わせた近似モデル）で 25 世代、続けて MuJoCo の物理で 4 世代探します。MuJoCo の段階は 1 世代に 1 分以上かかることがあります。その間も 30 秒ごとに「…学習中」の行が出ます。結果は `workspace/microduck/results/training/NAME/` に入ります。

2. 成績を確かめる。

   ```bash
   duck project info NAME
   ```

   `evaluation` の `success_rate`（成功率）を見ます。成功は「試行の終わりに目標から 0.25 m 以内で止まっている」ことです（判定の違いは docs/MD/User/Microduck/02-mujoco.md の「成功の判定」）。

3. 学習結果から C++ アプリを作り、robotd SIM で動かす。

   ```bash
   duck project new NAMEapp --from NAME
   duck sim NAMEapp --x 1.0 --y 0.5 --live
   ```

4. 変えてみる（任意）。`train.py` の `tasks()` で目標の範囲を、`episodes()` の中の報酬の式を変えて、別の名前で学習して比べます。同じ名前で学習し直すときは、先に `duck project delete NAME --results` で学習結果を消します。

## 学習の段数を変える

`train.py` の区画 `train` で決めています。`search(...)` の `generations` が世代数です（surrogate 25、MuJoCo 4）。`duck train NAME --engine surrogate` は最初の探索だけを行います（速いが物理ではないので、必ず MuJoCo か robotd SIM で確かめます）。

このサンプルは `--iterations` を使いません（`--iterations` は PPO・SAC・BC のプロジェクト用です）。

## 詳しい説明

- 課題と報酬の考え方、測定値: docs/MD/User/Microduck/02-mujoco.md
- アプリを作って SIM で動かす: docs/MD/User/Microduck/04-application.md
