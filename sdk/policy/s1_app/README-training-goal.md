# NAME　目標追従のサンプル（交差エントロピー法、RoboMaster S1）

`s1 project new NAME --training --example goal` で作った、目標点へ向かうモデルの完成サンプルです。そのまま学習できます。学習の方法は、強化学習の PPO ではなく、**交差エントロピー法**（重みを少しずつ変えた候補を試し、成績の良い候補を残す方法。勾配は使いません）です。学習の方法、課題、報酬はすべて `train.py` に書いてあり、自分で変えられます。PPO のサンプルは `s1 project new 名前 --training --algorithm ppo` で作れます。

場所: `FOLDER`

## どのファイルに何を書くか

| ファイル | 中身 | 変えてよいか |
|---|---|---|
| `train.py` | 区画 `definitions` に課題 `tasks()`、1 回の試行と **報酬** `episodes()`、重みの探し方 `search()`、評価 `trials()`。区画 `train` に学習の手順、区画 `evaluate` に成績の記録 | USER CODE の区画の中を変えてよい |
| `model.py` | モデル（PyTorch）。区画 `definitions` に `HIDDEN`（隠れ層の幅）、`SPEED`、`TOLERANCE`、`SCALE`、区画 `layers` に層、区画 `compute` に計算 | USER CODE の区画の中を変えてよい（`compute` の計算がそのままロボットで動く） |
| `io.yaml` | 信号の選択とモデルの入出力（`model:`） | 変えたら `s1 project generate NAME` |
| `training.json` | 学習の設定。`engine`（mujoco、isaac、planar）、`physics_generations`（物理シミュレーターで仕上げる世代数）、`parallel`、`device`、`seed` | 変えてよい。コマンドの `--engine` などが優先 |
| `project.json` | 種類の記録 | 変えない |

## 報酬を書く場所

報酬は `train.py` の `episodes()` の中の次の 2 行です。1 ステップごとに、近づいた割合を足し、時間がかかるほど少し引き、壁に当たったら −2、着いたら +1 です。

```python
        step = (previous - distance)/start - dt*(distance/start + 0.05)/DURATION
        score += active*(step + np.where(hit, -2.0, np.where(reached, 1.0, 0.)))
```

`episodes()` が返す `score`（報酬の合計）が大きい重みほど、`search()` で残ります。値はどれも車体ごとの numpy の配列なので、条件分けは `np.where` で書きます。

## 作業の順番

1. まずそのまま学習します。既定は MuJoCo、16 台です。平面シミュレーターで 20 世代探したあと、MuJoCo で `physics_generations`（3）世代仕上げます。

   ```bash
   s1 train NAME
   ```

2. 結果を確かめます。最後に表示される `evaluation` の `successes`（64 回の試行のうち目標に着いた回数）と `stress_successes`（滑りや遅れのある機体での回数）を見ます。`workspace/s1/results/training/NAME/metrics.jsonl` には世代ごとに `batch_return`（その世代の候補の平均の成績）と `best_validation`（固定の検証課題で一番よかった成績）が記録されます。`best_validation` が世代とともに上がっていれば、学習が進んでいます。

3. 学習したモデルを C++ アプリにして、SIM で動かします。

   ```bash
   s1 project new NAME-app --from NAME
   s1 sim NAME-app --live
   ```

4. 報酬やモデルを変えて試すときは、同じ名前では学習し直せない（結果を上書きしない）ので、新しい名前で作って `train.py` や `model.py` を編集してから学習します。

   ```bash
   s1 project new NAME2 --training --example goal
   （workspace/s1/training/NAME2/train.py を編集）
   s1 train NAME2
   ```

## 決まりと注意

- 生成されるファイルの `# USER CODE BEGIN 区画名` から `# USER CODE END 区画名` までの間が自分のコードです。`s1 project generate NAME` を実行しても区画の中は残り、区画の外は `io.yaml` から作り直されます。
- `model.py` の区画 `compute` では、ONNX と onnx2c が扱える演算だけを使い、値による `if` の代わりに `torch.where` を使います（ファイルの先頭の説明を参照）。
- 部屋は 4 m 四方で、車体の中心は各軸 ±1.75 m の壁で止まります。壁に当たったステップだけ `envs.contact` が True になります（MuJoCo、Isaac、平面のどれも同じ）。
- Isaac Lab で学習するには、NVIDIA Isaac Sim の利用条件に同意したうえで `ACCEPT_EULA=Y s1 train NAME2 --engine isaac` とします。初期設定（`device: auto`）では、この課題は CPU で計算します（測った範囲で CPU のほうが速いため。GPU で計算するには `--device gpu`）。
- `train.py` で使える `run` と `envs` の一覧は、`train.py` の先頭の説明にあります。自分の課題を一から書く手順は `docs/MD/Technical/RoboMaster-S1/13-training.md` にあります。
