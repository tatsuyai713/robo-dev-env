# NAME　学習用プロジェクト（Microduck）

このフォルダは、Microduck を動かすモデルをシミュレーターで学習するためのものです。どんなモデルを、どう学習させるかは、このフォルダのファイルに自分で書きます。モデルは PyTorch で書きます。C++ を書く必要はありません。SDK が用意するのは、学習用 SIM との接続、学習したモデルの保存（ONNX）、機体で動く C のコードへの変換、C++ アプリへの組み込みです。

モデルが出すのは、duck_bridge に送る指令（前後と左右の速度、旋回の速度、頭、口）です。関節を直接動かすモデルではありません。関節は、純正の歩行ポリシーが robotd の中で動かします。モデルが読む値も、duck_bridge のトピック（`microduck/odom` など）から `io.yaml` で選びます。

場所: `FOLDER`

## 用語

| 用語 | 意味 |
|---|---|
| 観測 | モデルの入力 `x`。`envs.observe()` で読む（`io.yaml` の `model.inputs` の順） |
| 行動 | モデルの出力 `y`。`envs.act(y)` でダックに送る（`model.outputs` の順） |
| 方策 | 観測から行動を決める規則。ここでは `model.py` の `Model` のこと。学習で重みが決まる |
| 報酬 | 1 ステップごとの「よさ」の点数。`train.py` の `reward()` に自分で書く。合計が大きい重みほど良い |
| 試行（エピソード） | ダックを開始位置に立たせ（`envs.reset`）、時間切れか転ぶまで歩かせる 1 回分 |
| CEM（交差エントロピー法） | このひな形の学習方法（`search()`）。重みを少しずつ変えた候補を同時に試し、報酬の合計が上位の候補を残すことを繰り返す。勾配は使わない |
| PPO | 強化学習の手法の 1 つ。このプロジェクトでは使わない。目標点へ歩く PPO のプロジェクトは `duck project new 名前 --training --algorithm ppo` で別に作る |

## 手順

1. `io.yaml` を編集する。使う信号の行の `# ` を外し、`model.inputs` と `model.outputs` にモデルの入出力を書く。
2. `duck project generate NAME` を実行する。`model.py` と `train.py` ができる。
3. それぞれの `USER CODE BEGIN` から `USER CODE END` までの間に、`model.py` はモデルを、`train.py` は課題と報酬を書く。SDK が使うクラスと関数（`Model`、`forward`、`train`、`evaluate`）の定義と、入出力を変数に受け渡す行は自動生成されているので、書くのは中身だけ。
   あとで `io.yaml` の `model` を変えたら、もう一度 `duck project generate NAME` を実行する。入出力の変数の行が作り直され、自分のコードは残るので、新しい変数に合わせて区画 `compute` を直す。
4. `duck train NAME` で学習する。結果は `workspace/microduck/results/training/NAME/` に入る。学習したモデルは `model.onnx` として保存される。
5. `duck project new APP --from NAME`（または `duck project export NAME APP`）で、学習したモデルを組み込んだ C++ アプリを作る。このとき `model.onnx` が C のコード（`model.c`）に自動で変換される。`duck sim APP --x 1.0 --y 0.5 --live` で robotd SIM の上で動かす（`--x`、`--y` は入力に `target` を使うモデルだけ）。

### train.py で最初に書く場所（上から順に）

1. 区画 `definitions` の `tasks()`。試行の条件（開始位置 `x`、`y`、`yaw`。目標点を使うなら `goal_x`、`goal_y` も）を、長さ `count` の配列の dict で返す。関数の説明に、目標点を足す例がある。
2. 区画 `definitions` の `reward()`。1 ステップの報酬を書く。書くまでは `duck train` が「train.py の reward() に報酬を書いてください」で止まる。関数の説明に、前へ歩く例と目標点に近づく例がある。
3. 目標点をモデルの入力にするとき: `io.yaml` の `inputs` で `target` の行の `# ` を外し、`model.inputs` に `target.x, target.y` を足して `duck project generate NAME` を実行する。続けて、`episodes()` の中の `# envs.set('target', ...)` の行の先頭の `# ` を外す（学習用 SIM は目標点を作らないので、ここで与える）。
4. 区画 `evaluate`（任意）。成功率などを dict で返す。`training.json` の `pass` で合否を決めるときは必要。
5. `model.py` の区画 `layers` と `compute` にモデルを書く（例は区画のコメントにある）。

完成した例を見たいときは、別の名前で `duck project new 名前 --training --example goal` を作り、その `train.py` と `model.py` を読む。

## 自動生成の部分と、自分で書く部分

生成されるファイルは、自動生成の部分と自分で書く部分に分かれています。自分で書く部分は、次の 2 行で挟まれた区画です。

```python
# USER CODE BEGIN 区画名
（ここが自分のコード）
# USER CODE END 区画名
```

- 自分のコードは、この区画の中にだけ書く。
- `duck project generate NAME` を実行すると、区画の中はそのまま残り、区画の外は `io.yaml` から作り直される。区画の外に書いたものは消える。
- `USER CODE BEGIN` と `USER CODE END` の行は、消したり名前を変えたりしない。区画が見つからないファイルは、元の内容を `ファイル名.bak` に残して作り直される。
- 作成済みの名前で `duck project new NAME --training` をもう一度実行しても、同じように自動生成の部分だけが作り直される。`io.yaml` と区画の中は残る。
- 区画の一覧

| ファイル | 区画 | 書くもの |
|---|---|---|
| `model.py` | `definitions` | import、定数、補助の関数 |
| `model.py` | `layers` | `Model.__init__()` の中身。層（学習する重み）を作る |
| `model.py` | `compute` | `Model.forward(x)` の中身。入力の変数から、出力の変数に値を入れる |
| `train.py` | `definitions` | import、課題、報酬、重みの探し方などの関数 |
| `train.py` | `train` | `train(run)` の中身。学習した `Model` を返す |
| `train.py` | `evaluate` | `evaluate(model, run)` の中身。成績の dict を返す（記録しないなら `None`） |

## ファイル

| ファイル | 書く人 | 内容 |
|---|---|---|
| `io.yaml` | 自分 | 使う信号と、モデルの入出力 |
| `model.py` | 生成＋自分 | モデル（PyTorch）。区画 `definitions`、`layers`、`compute` が自分のコード |
| `train.py` | 生成＋自分 | 課題、報酬、重みの探し方。区画 `definitions`、`train`、`evaluate` が自分のコード |
| `training.json` | 自分 | `engine`（`mujoco`、`surrogate`、`isaac`）、`seed`、`parallel`（並列数。同時に歩かせるダックの数、1〜8192）、`device`（`auto`、`cpu`、`gpu`）。任意で `pass`（合格基準。下の説明）と `randomize`（ばらつき） |
| `project.json` | SDK | 種類の記録。編集しない |

学習の世代数は train.py の区画 `train` で決める。ひな形は surrogate で 20 世代、選んだ物理シミュレーターで 3 世代。`--engine surrogate` の場合は最初の探索だけを行う。

## io.yaml の書き方

```yaml
robot: microduck
inputs:
  odom: /microduck/odom       # 行頭の「# 」を外すと選択。字下げは空白 2 個
  target: /microduck/goal
outputs:
  velocity: /microduck/cmd_vel
timers:
  control: 100                # モデルを呼ぶ間隔。train.py の DT（0.1 s）と同じにする
model:
  inputs: [odom.pose.pose.position.x, odom.pose.pose.position.y, odom.pose.pose.orientation.yaw, target.x, target.y]
  outputs: [velocity.linear.x, velocity.angular.z]
  timeout_ms: {default: 500}
```

- `inputs` と `outputs` には、一覧にある信号名だけを書ける。右側のトピック名は変えられるが、`/sim` は付けない。
- `model.inputs` と `model.outputs` は「信号名.ROS メッセージのフィールド」。ここに書いた順が、`Model.forward()` の `x` と戻り値の並びになる。
- 配列は最後に `.番号` を付ける（例 `head.data.2` は頭のヨー、`joints.position.7` は頭のヨーの関節角。番号は 0 から）。四元数 `orientation` の後ろに `.yaw` と書くと、SDK がヨー角 rad を計算して渡す（入力だけ）。
- `timeout_ms` は、アプリで入力が古いときに推論をやめる時間 ms。ひな形は `{default: 500}` で、どの入力も 500 ms より古いか未受信なら推論せず、速度 0 を 1 回送って送信をやめる。信号ごとにも書ける（例 `{default: 500, odom: 300}`）。書かなくても 500 ms で止まる。500 ms は 10 Hz の目標の 5 周期、50 Hz の odom の 25 回ぶんで、生きている入力が届かなくなることはなく、止まった入力には 1 秒以内に気づく。
- `timers` の最初の行の周期が、アプリがモデルを呼ぶ間隔。train.py の `DT` と同じにする。学習には使わない。呼ぶきっかけは、既定では `model.inputs` にある最初の `odom` か `pose` の受信（周期より短い間隔では呼ばないよう間引く）。その入力が周期の 1.5 倍より長く届かない間はタイマーが周期ごとに呼ぶ。タイマーだけで呼ぶには `model:` に `trigger: timer` を書く。

## model.py の書き方

モデルは PyTorch の `torch.nn.Module` です。クラスと `forward()` の定義、入力を変数に取り出す行、出力をまとめて返す行は、`io.yaml` から自動生成される。入出力の変数名はファイルの先頭に一覧がある（例 `odom.pose.pose.orientation.yaw` は `odom_yaw`、`velocity.linear.x` は `velocity_x`）。

- 前処理（正規化など）、ネットワーク、後処理（速度への換算、上限）をすべて区画 `compute` に書く。層の数や形は自由。ここに書いた計算が、そのまま機体で動く。
- N は同時に計算するダックの数（学習中は並列数、機体では 1）。入力の変数と出力の変数は、形 `(N,)` のテンソル。層に渡すときは `torch.stack([...], dim=1)` で形 `(N, 個数)` にまとめ、層の出力からは `[:, 番号]` で取り出す。
- C++ は書かない。学習が終わると SDK が `Model` を `model.onnx`（ONNX。モデルの計算と重みを 1 つにまとめた標準形式のファイル）に書き出す。`duck project new APP --from NAME` のとき、OSS の onnx2c がそれを C のコード `model.c` に変換する。機体に追加のライブラリは要らない（`model.c` が使うのは C の数学関数だけ）。
- 変換した C のコードは、学習時に保存した入力で PyTorch と出力を比べ、差が 1e-4 を超えるとアプリを作らずに、違った入力と出力を表示する。

### model.py に書けないもの

- **テンソルの値による `if`**。ONNX への書き出しは `forward()` を 1 回実行して、通った計算だけを記録する。値による分岐は `torch.where(条件, 真のとき, 偽のとき)` で書く。
- **ONNX にない演算、onnx2c が対応していない演算**。`torch.hypot` は書き出せないので `torch.sqrt(dx*dx + dy*dy)` と書く。使えない演算があると、学習の最後（書き出し）か、アプリを作るときの変換の検査でエラーになる。
- **前回の値を覚えるモデル**（RNN、LSTM など）。`forward()` は入力だけから出力が決まる計算にする。覚えたい値は入力に加える。
- **`numpy` や `math` での計算**。テンソルを `float()` や numpy に直すと、その値は定数として記録される。計算は `torch` の関数で書く（`math.pi` のような定数は使える）。

## train.py の書き方

`duck train NAME` は `train(run)` を呼び、返された `Model`（学習済みの重みが入ったもの）を `model.onnx` に書き出して保存します。その前に `evaluate(model, run)` を呼び、その戻り値（JSON にできる dict。`None` なら記録なし）を `manifest.json` の `evaluation` に記録します。`training.json` に `"pass": {"min": {"success_rate": 0.9}}` のような合格基準（`evaluate()` が返す dict のキーと、その下限 `min` または上限 `max`）を書くと、満たさないときは `duck train` がその項目を表示してエラーで終わります。その学習結果は `NAME.failed-日時` に移り、そこからはアプリを作れません（`--from` が断ります）。中身を確かめてから、同じ名前で学習し直せます。この 2 つの関数の定義は自動生成で、中身を区画 `train` と `evaluate` に、そこから使う関数（課題、報酬、重みの探し方）を区画 `definitions` に書きます。

学習は、複数のダックを同時に歩かせて行います。`run.envs()` が返す `envs` は、並列数（`training.json` の `parallel`、または `duck train NAME --parallel N`）ぶんのダックをまとめて扱う環境で、値はどれもダックごとに 1 行の numpy の配列です。

| 使えるもの | 内容 |
|---|---|
| `run.envs()` | `training.json` の engine のダックを、並列数ぶん同時に進める環境 |
| `run.envs('surrogate')`、`run.envs('mujoco')`、`run.envs('isaac')` | 学習用 SIM を指定する。surrogate は robotd SIM の速度応答に合わせた軽い近似モデル（物理ではない）、mujoco と isaac は 2 足の物理と純正の歩行ポリシー。物理エンジンは `--engine` で選んだものを使う |
| `run.envs(engine, count)` | ダックの数を指定する（例 `run.envs('surrogate', 768)`） |
| `run.envs(randomize=...)`、`run.randomize(...)` | ばらつきを指定する（`training.json` の `randomize` と同じ書き方） |
| `run.parallel` | 並列数 |
| `run.device` | `'gpu'` か `'cpu'`。実際に計算に使う装置。`training.json` の `device`、または `duck train NAME --device cpu` で選ぶ。`gpu` を選んでも、GPU が使えない環境では `'cpu'` になる |
| `run.torch_device` | GPU で計算するときの `torch.device`。大きなモデルを `Model().to(run.torch_device)` のように置くとき |
| `run.seed`、`run.engine` | 学習の設定 |
| `run.log(key=value, ...)` | `metrics.jsonl` に 1 行記録 |
| `envs.count` | ダックの数 |
| `envs.reset(x, y, yaw)` | 立った姿勢で試行を始める位置 m と向き rad。数値 1 個か、長さ `envs.count` の配列 |
| `envs.set('target', x=..., y=...)` | 学習用 SIM が作らない入力を与える。数値 1 個か、長さ `envs.count` の配列 |
| `envs.observe()` | モデルの入力 `x`。形 `(envs.count, 入力数)`（numpy の float32。列は `model.inputs` の順） |
| `envs.act(y)` | モデルの出力 `y`（形 `(envs.count, 出力数)`。列は `model.outputs` の順）を送る。学習用 SIM は robotd と duck_bridge のプロセスを使わず、その指令の処理（0.3 秒以上送らないと止まる見張りなど）を中で再現する |
| `envs.step(dt)` | 全部のダックを `dt` 秒進める（robotd の 20 ms 周期の整数倍） |
| `envs.stop()` | 停止（速度 0） |
| `envs.x`、`envs.y`、`envs.yaw` | 真の位置 m と向き rad（長さ `envs.count` の配列）。報酬の計算に使える |
| `envs.vx`、`envs.wz` | 前後の速度 m/s とヨー角速度 rad/s |
| `envs.fallen` | 転んだダックが `True` の配列（surrogate では転ばない） |
| `envs.head_yaw`、`envs.mouth` | 頭のヨー角 rad（関節の実際の角度）と、送った口の開き 0〜1 |

ダックを 1 匹だけ動かす `run.env()` もある（`run.envs(engine, 1)` と同じ。値は長さ 1 の配列）。

モデルは形 `(ダックの数, 入力数)` の入力をそのまま受け取れるので、モデルの呼び出し 1 回で全部のダックの出力が得られる。小さなモデルは CPU に置くと速い（入力と出力は numpy なので、SIM が GPU でも GPU との往復がない）。ひな形の `infer()` がその形になっている。

学習用 SIM の選び方

- surrogate は全部のダックを配列でまとめて計算するので速く、最初の探索に向く。転倒は起こらない。
- mujoco は GPU があれば mujoco_warp で全部のダックをまとめて計算し、CPU ではスレッドに分けて計算する。転倒も起こるので、仕上げと評価に使う。`device` が `auto` のときは、NVIDIA GPU が使えて MuJoCo の並列数が 128 以上、または surrogate の並列数が 8192 以上のとき GPU を使う（8192 匹未満の surrogate は、そのときも CPU で計算する）。
- isaac は Isaac Lab の PhysX で 15 関節を動かす。NVIDIA GPU が必要で、`auto` は CUDA が利用可能なら GPU で物理計算する。USD の準備と利用条件は docs/MD/User/Microduck/03-isaac.md を参照。`run.envs()` は学習と評価で同じシーンを使うので、台数を切り替えるときは `envs.reset()` から始める。

## 報酬の決め方

報酬は `train.py` の `reward()`（または `episodes()` の中）に書きます。ダックごとの値を、長さ `envs.count` の配列で返します。ひな形の `search()`（交差エントロピー法）は報酬の合計が高い重みを残すだけなので、モデルは報酬に書いたことしか学びません。

1. 先に「成功」の条件を数値で決め、`evaluate()` に書く。学習の良し悪しは、報酬の合計ではなく成功率で判断する。
2. 報酬には `envs.x`、`envs.y`、`envs.yaw`、`envs.fallen`、`envs.observe()`、モデルの出力、経過時間を使える（モデルの入力に限らない）。どれも配列なので、条件分けは `np.where` で書く。
3. 毎ステップ、目的までの遠さを引く（例 `-np.abs(誤差)*DT`）。成功したときだけ加点する報酬は、学習の初めに差が付かず進まない。
4. してほしくないこと（振動、大きな指令など）は、主目的より 1 桁小さい係数の減点から足す。
5. 転倒で試行を打ち切るときは、打ち切りが得にならないよう、残り時間ぶんより大きい減点を入れる。
6. `tasks()` の条件の範囲を、使う場面を覆う広さにする。範囲の外の動きは保証されない。
7. 純正の歩行ポリシーは、前進の指令がおよそ 0.17 m/s 未満だと歩き出さず、その場で回ることも後ろへ歩くこともできない。遅い指令で目標に寄せるモデルは手前で止まったままになるので、前進の指令は 0 か 0.20 m/s 以上にする（サンプルの `WAKE`）。
8. 学習後は、`metrics.jsonl` の推移、`manifest.json` の `evaluation`、`duck sim` での実際の動きを見る。`--seed` を変えても結果が揃うか確かめる。

入出力の設定から学習、アプリでの実行までを通した例は、`docs/MD/User/Microduck/02-mujoco.md` と `04-application.md` にある。

## 制約

- 学習用 SIM が値を作る入力は `odom`、`pose`、`imu`、`joints`、`applied`。ほかの入力（目標点 `target` など）をモデルに使うときは、毎試行 `envs.set()` で値を与える。`ground_truth` は SIM の評価用で、機体にはないのでモデルの入力に使えない。
- 学習用 SIM を動かせる出力は `velocity`（`linear.x`、`linear.y`、`angular.z`）、`head`（`data.0`〜`data.3`。首のピッチ、頭のピッチ、ヨー、ロール rad）、`mouth`（`data`。0 閉〜1 開）。`velocity` は必ず 1 つは使う。速度は robotd を使わない SIM では前後 ±0.4 m/s、左右 ±0.3 m/s、旋回 ±1.0 rad/s に制限される（超えても学習は止まらない）。
- `engine` は `mujoco`、`surrogate`、`isaac`。surrogate だけで学習したモデルも、必ず MuJoCo か robotd SIM（`duck sim`）で確かめる。
- `duck train` は専用のコンテナ（`robot-dev-microduck:cuda12.9`）で動く。そこで使えるのは PyTorch、numpy、Python 標準ライブラリ。このイメージは `./dev-env/scripts/run-dev setup` では作られないので、最初の MuJoCo・surrogate の学習の前に一度 `duck stock setup` を実行する（イメージと学習用の Python 環境を作る）。ないときは「学習イメージ … がありません。先に duck stock setup を実行してください」、Docker そのものに接続できないときは「Docker デーモンに接続できません（…）」と表示される。
- 同じ名前では、学習結果を上書きしない。同じ名前で学習し直すときは、先に `duck project delete NAME --results` で学習結果を消す（確認あり）。結果を残して比べたいときは、新しい名前でプロジェクトを作ってファイルをコピーする。学習が途中で失敗した場合（ONNX への書き出しの失敗を含む）は、結果が残らないので、直してから同じ名前でもう一度実行できる。
- train.py や model.py の誤りで止まったときは、自分のコードの Traceback のあとに「train.py の N 行目（自分のコード）でエラーになりました: …」と表示される。直してから、もう一度 `duck train NAME` を実行する。Ctrl+C で止めると「中断しました」と表示し、学習のコンテナも止まる。
- `io.yaml` の `model` を変えたら、`duck project generate NAME` を実行する。入出力の変数の行は作り直されるが、区画の中の自分のコードは書き換えられないので、区画 `compute` を新しい変数に合わせて自分で直す。

## 確認のしかた

```bash
duck project generate NAME   # io.yaml の検査と、x、y の並びの表示
duck train NAME
duck project info NAME       # 設定と、学習後は manifest.json の主な値
```
