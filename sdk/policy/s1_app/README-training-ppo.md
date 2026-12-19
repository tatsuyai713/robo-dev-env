# NAME　PPO の学習用プロジェクト（RoboMaster S1）

`s1 project new NAME --training --algorithm ppo` で作った、目標点へ向かうモデルを PPO（強化学習）で学習する完成サンプルです。そのまま学習できます。自分で変えるのは、主に **報酬（reward.py）** と **課題（task.py）** です。

場所: `FOLDER`

PPO は、仮想機体を何度も動かし（試行）、1 ステップごとの点数（報酬）の合計が大きくなる向きに、モデルの重みを少しずつ直す学習方法です。学習の処理そのもの（試行の実行、重みの更新）は SDK が行います。`--algorithm sac`（別の強化学習）や `--algorithm bc`（`demonstrations.npz` の教師データの動きをまねる学習。報酬は使わない）で作った場合も、ファイルの構成は同じです（`project.json` の `algorithm` に記録）。

## どのファイルに何を書くか

| ファイル | 中身 | 変えてよいか |
|---|---|---|
| `reward.py` | 報酬 `reward()`。1 ステップごとに、目標までの距離が縮んだ量などから点数を返す | **ここに報酬を書く** |
| `task.py` | 目標点の出し方 `targets()`、試行を終える条件 `terminated()`、試行の長さ `HORIZON` | 変えてよい |
| `model.py` | モデル（PyTorch）。区画 `definitions` の `HIDDEN`（隠れ層の幅）、`SPEED`（速度の上限 m/s）、`TOLERANCE`（止まる距離 m）、`SCALE` | この 4 つの値だけ。区画 `layers` と `compute` を変えると `s1 train` が止まる（SDK が学習中に同じ計算をするため） |
| `train.py` | `train()` が SDK の PPO（`ppo_isaac.py`。MuJoCo でも同じファイル）を呼ぶだけ | 変えない |
| `io.yaml` | モデルの入出力。入力は自分の位置 x、y、向き yaw と目標点 x、y、出力は前後・左右の速度 | 変えない（PPO は目標追従の入出力だけに対応） |
| `training.json` | 学習の設定。`engine`（mujoco か isaac）、`parallel`（同時に動かす車体の数）、`iterations`（反復の回数）、`device`、`seed` | 変えてよい。コマンドの `--engine` などが優先 |
| `project.json` | 種類の記録（`algorithm`、`model`） | 変えない |

## 作業の順番

1. まずそのまま学習します。既定は MuJoCo、CPU、32 台、50 反復で、数十秒で終わります。NVIDIA の利用条件への同意は要りません。

   ```bash
   s1 train NAME
   ```

2. 結果を確かめます。`s1 train` の最後に表示される `evaluation` の `successes`（目標に着いた回数）が `episodes`（試行の数）に近いほど良い結果です。`s1 evaluate` は学習とは別の条件（標準と、摩擦や遅れを変えた条件）で試し、成功数と判定を日本語で表示します。`workspace/s1/results/training/NAME/metrics.jsonl` の `mean_reward`（1 ステップの平均の報酬）が反復とともに増えていれば、学習が進んでいます。

   ```bash
   s1 evaluate NAME --engine mujoco
   ```

3. 学習したモデルを C++ アプリにして、SIM で動かします。

   ```bash
   s1 project new NAME-app --from NAME
   s1 sim NAME-app --live
   ```

4. 報酬や課題を変えて試すときは、同じ名前では学習し直せない（結果を上書きしない）ので、新しい名前でプロジェクトを作り、`reward.py` と `task.py` を編集してから学習します。

   ```bash
   s1 project new NAME2 --training --algorithm ppo
   （workspace/s1/training/NAME2/reward.py を編集）
   s1 train NAME2
   ```

## 報酬を書く（reward.py）

`reward(previous, distance, reached, speed, dt)` が、車体ごとの報酬を返します。引数は全部の車体ぶんの torch のテンソルです（`previous` は前の距離 m、`distance` は動いた後の距離 m、`reached` は着いた車体が True）。サンプルは「近づいた距離 ÷ 全速で 1 ステップ進む距離」に、着いたら 2 を足します。

- 主な目的（近づく）を先に書き、してほしくないことの減点は 1 桁小さい係数から足します。大きすぎると、動かないことが得になります。
- numpy ではなく torch の演算だけで書きます（CPU と GPU の両方で同じ関数を使うため）。
- 報酬の合計が増えても、`successes` が増えないときは、報酬が目的とずれています。

## Isaac Lab で学習する（任意）

NVIDIA Isaac Sim の利用条件を読み、同意する場合だけ、コマンドの前に `ACCEPT_EULA=Y` を付けます。NVIDIA GPU が必要です。

```bash
ACCEPT_EULA=Y s1 train NAME2 --engine isaac --parallel 4096
```

## 詳しい資料

- `docs/MD/User/ppo.md`（PPO の実習）
- `docs/MD/Technical/Isaac-PPO.md`（モデルと評価指標の仕様）
