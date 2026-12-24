# NAME　学習用プロジェクト（RoboMaster S1）

このフォルダは、S1 を動かすモデルをシミュレーターで学習するためのものです。どんなモデルを、どう学習させるかは、このフォルダのファイルに自分で書きます。モデルは PyTorch で書きます。C++ を書く必要はありません。SDK が用意するのは、シミュレーターとの接続、学習したモデルの保存（ONNX）、ロボットで動く C のコードへの変換、C++ アプリへの組み込みです。

場所: `FOLDER`

## 手順

1. `io.yaml` を編集する。使う信号の行の `# ` を外し、`model.inputs` と `model.outputs` にモデルの入出力を書く。
2. `s1 project generate NAME` を実行する。`model.py` と `train.py` ができる。
3. それぞれの `USER CODE BEGIN` から `USER CODE END` までの間に、`model.py` はモデルを、`train.py` は課題と報酬を書く。SDK が使うクラスと関数（`Model`、`forward`、`train`、`evaluate`）の定義と、入出力を変数に受け渡す行は自動生成されているので、書くのは中身だけ。
   あとで `io.yaml` の `model` を変えたら、もう一度 `s1 project generate NAME` を実行する。入出力の変数の行が作り直され、自分のコードは残るので、新しい変数に合わせて区画 `compute` を直す。
4. `s1 train NAME` で学習する。結果は `workspace/s1/results/training/NAME/` に入る。学習したモデルは `model.onnx` として保存される。
5. `s1 project new APP --from NAME` で、学習したモデルを組み込んだ C++ アプリを作る。このとき `model.onnx` が C のコード（`model.c`）に自動で変換される。`s1 sim APP --live` で SIM 上で動かす。

完成したサンプルから始めるときは、`s1 project new 名前 --training --example goal`（交差エントロピー法）か `s1 project new 名前 --training --algorithm ppo`（PPO）で作ります。どちらも、ファイルごとの役割と報酬を書く場所を、そのフォルダの README.md に書いてあります。

## 自動生成の部分と、自分で書く部分

STM32CubeMX と同じ決まりです。生成されるファイルには、次の 2 行で挟まれた区画があります。

```python
# USER CODE BEGIN 区画名
（ここが自分のコード）
# USER CODE END 区画名
```

- 自分のコードは、この区画の中にだけ書く。
- `s1 project generate NAME` を実行すると、区画の中はそのまま残り、区画の外は `io.yaml` から作り直される。区画の外に書いたものは消える。
- `USER CODE BEGIN` と `USER CODE END` の行は、消したり名前を変えたりしない。区画が見つからないファイルは、元の内容を `ファイル名.bak` に残して作り直される。
- 作成済みの名前で `s1 project new NAME --training` をもう一度実行しても、同じように自動生成の部分だけが作り直される。`io.yaml` と区画の中は残る。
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
| `training.json` | 自分 | `engine`（`planar`、`mujoco`、`isaac`。PPO は `isaac`、`mujoco`）、`seed`、`physics_generations`（PPO は `iterations`）、`parallel`（並列数。同時に進める車体の数、1〜4096、平面は 1048576 まで）、`device`（`auto`、`cpu`、`gpu`）。任意で `pass`（合格基準。下の説明） |
| `project.json` | SDK | 種類の記録。編集しない |

## io.yaml の書き方

```yaml
robot: s1
inputs:
  pose: /odom          # 行頭の「# 」を外すと選択。字下げは空白 2 個
  target: /rl/goal
outputs:
  velocity: /rl/cmd_vel
model:
  inputs: [pose.pose.pose.position.x, pose.pose.pose.position.y, pose.pose.pose.orientation.yaw, target.x, target.y]
  outputs: [velocity.linear.x, velocity.linear.y]
  timeout_ms: {pose: 200}
```

- `inputs` と `outputs` には、一覧にある信号名だけを書ける。右側のトピック名は変えられるが、`/sim` は付けない。
- `model.inputs` と `model.outputs` は「信号名.ROS メッセージのフィールド」。ここに書いた順が、`Model.forward()` の `x` と戻り値の並びになる。
- 配列は最後に `.番号` を付ける（例 `wheel_rates.data.0`。番号は 0 から）。四元数 `orientation` の後ろに `.yaw` と書くと、SDK がヨー角 rad を計算して渡す（入力だけ）。
- `timeout_ms` に書いた入力は、その時間より古いとアプリが推論をやめて、出力に 0 を送る。`default` はほかのすべての入力に効く。新しく作るひな形は `timeout_ms: {default: 200}`（SIM の試験は、`/odom` が止まってから 300 ms 以内に出力が 0 になることを確かめるため。目標 `target` も周期的に送り直す）。`timeout_ms` を書かなかった入力は、最後に届いた値を使い続ける。

## model.py の書き方

モデルは PyTorch の `torch.nn.Module` です。クラスと `forward()` の定義、入力を変数に取り出す行、出力をまとめて返す行は、`io.yaml` から自動生成される。入出力の変数名はファイルの先頭に一覧がある（例 `pose.pose.pose.orientation.yaw` は `pose_yaw`、`cmd_vel.angular.z` は `cmd_vel_z`）。

```python
import torch                                    # 自動生成
# USER CODE BEGIN definitions
MAX_RATE = 0.35                                 # 自分の定数
# USER CODE END definitions

class Model(torch.nn.Module):                   # 自動生成
    def __init__(self):
        super().__init__()
        # USER CODE BEGIN layers
        self.hidden = torch.nn.Linear(2, 4)     # 自分の層
        self.out = torch.nn.Linear(4, 1)
        # USER CODE END layers

    def forward(self, x):                       # 自動生成。x は形 (N, 入力数)
        pose_yaw = x[:, 0]                      # 自動生成。model.inputs の順。それぞれ形 (N,)
        imu_z = x[:, 1]
        cmd_vel_z = torch.zeros_like(x[:, 0])   # 自動生成。出力の変数
        # USER CODE BEGIN compute
        feature = torch.stack([pose_yaw, imu_z], dim=1)                        # 自分の計算
        cmd_vel_z = MAX_RATE*torch.tanh(self.out(torch.tanh(self.hidden(feature))))[:, 0]
        # USER CODE END compute
        return torch.stack([cmd_vel_z], dim=1)  # 自動生成。model.outputs の順。形 (N, 出力数)
```

- 前処理（正規化など）、ネットワーク、後処理（速度への換算、上限）をすべて区画 `compute` に書く。層の数や形は自由。ここに書いた計算が、そのままロボットで動く。
- N は同時に計算する車体の数（学習中は並列数、ロボットでは 1）。入力の変数と出力の変数は、形 `(N,)` のテンソル。層に渡すときは `torch.stack([...], dim=1)` で形 `(N, 個数)` にまとめ、層の出力からは `[:, 番号]` で取り出す。
- C++ は書かない。学習が終わると SDK が `Model` を `model.onnx`（ONNX。モデルの計算と重みを 1 つにまとめた標準形式のファイル）に書き出す。`s1 project new APP --from NAME` のとき、OSS の onnx2c がそれを C のコード `model.c` に変換する。ロボットに追加のライブラリは要らない（`model.c` が使うのは C の数学関数だけ）。
- 変換した C のコードは、学習時に保存した入力 64 組で PyTorch と出力を比べ、差が 1e-4 を超えるとアプリを作らずに、違った入力と出力を表示する。学習の直後にも同じ検査をする。

### model.py に書けないもの

- **テンソルの値による `if`**。ONNX への書き出しは `forward()` を 1 回実行して、通った計算だけを記録する。`if distance > 0.05:` と書くと、その 1 回で通った側だけがロボットで動く。値による分岐は `torch.where(条件, 真のとき, 偽のとき)` で書く。
- **ONNX にない演算、onnx2c が対応していない演算**。動作を確認してあるのは、`torch.nn.Linear`、`tanh`、`relu`、`sigmoid`、`elu`、`leaky_relu`、`softplus`、`softmax`、`sin`、`cos`、`atan2`、`sqrt`、`abs`、`exp`、`pow`、`clamp`、`minimum`、`where`、四則演算、比較、`stack`、`cat`、`reshape`、添字による取り出し。`torch.hypot` は書き出せないので `torch.sqrt(dx*dx + dy*dy)` と書く。使えない演算があると、学習の最後（書き出し）か、その直後の変換の検査でエラーになる。
- **前回の値を覚えるモデル**（RNN、LSTM など）。`forward()` は入力だけから出力が決まる計算にする。覚えたい値は入力に加える。
- **`numpy` や `math` での計算**。テンソルを `float()` や numpy に直すと、その値は定数として記録される。計算は `torch` の関数で書く（`math.pi` のような定数は使える）。

## train.py の書き方

`s1 train NAME` は `train(run)` を呼び、返された `Model`（学習済みの重みが入ったもの）を `model.onnx` に書き出して保存します。その前に `evaluate(model, run)` を呼び、その戻り値（JSON にできる dict。`None` なら記録なし）を `manifest.json` に記録します。`training.json` に `"pass": {"min": {"successes": 60}, "max": {"contacts": 0}}` のような合格基準（`evaluate()` が返す dict のキーと、その下限 `min` または上限 `max`）を書くと、満たさないときは `s1 train` がその項目を表示してエラーで終わります。その学習結果は `NAME.failed-日時` に移るので、中身を確かめてから同じ名前で学習し直せます。この 2 つの関数の定義は自動生成で、中身を区画 `train` と `evaluate` に、そこから使う関数（課題、報酬、重みの探し方）を区画 `definitions` に書きます。

学習は、複数の車体を同時に進めて行います。`run.envs()` が返す `envs` は、並列数（`training.json` の `parallel`、または `s1 train NAME --parallel N`）ぶんの車体をまとめて扱う環境で、値はどれも車体ごとに 1 行の numpy の配列です。

| 使えるもの | 内容 |
|---|---|
| `run.envs()` | `training.json` の engine の車体を、並列数ぶん同時に進める環境 |
| `run.envs('planar')` | 軽い平面シミュレーターの環境。物理シミュレーターの前の下準備に向く |
| `run.envs(engine, count)` | 車体の数を指定する（例 `run.envs('planar', 32)`）。Isaac では並列数まで |
| `run.parallel` | 並列数 |
| `run.device` | `'gpu'` か `'cpu'`。実際に計算に使う装置。`training.json` の `device`、または `s1 train NAME --device cpu` で選ぶ。`gpu` を選んでも、GPU が使えない環境では `'cpu'` になる |
| `run.torch_device` | モデルを置く `torch.device`。`Model().to(run.torch_device)` のように使う。`run.device` が `'gpu'` なら GPU |
| `run.seed`、`run.engine`、`run.physics_generations` | 学習の設定 |
| `run.log(key=value, ...)` | `metrics.jsonl` に 1 行記録 |
| `envs.count` | 車体の数 |
| `envs.reset(x, y, yaw)` | 試行の開始位置 m と向き rad。数値 1 個か、長さ `envs.count` の配列 |
| `envs.set('target', x=..., y=...)` | 学習用 SIM が作らない入力を与える。数値 1 個か、長さ `envs.count` の配列 |
| `envs.observe()` | モデルの入力 `x`。形 `(envs.count, 入力数)`（numpy の float32。列は `model.inputs` の順） |
| `run.envs('mujoco', world='ball')` | 赤い球が 1 個ある世界（`s1 sim --world ball` と同じ）の環境。モデルの入力が `camera_yuy2.data.*` のとき、`envs.observe()` は MuJoCo で描画したカメラ画像（形 `(envs.count, 460800)`）。`world` は `ball`、`ball-court`、`ball-dark`、`ball-panels` |
| `envs.ball(x, y)` | `world` を指定した環境で、球を床の上の `x`、`y` m（±1.9 m 以内）に置く。`envs.reset()` のあとに呼ぶ。位置は `envs.ball_x`、`envs.ball_y` で読める |
| `envs.marker()` | 球がカメラにどう写っているか。形 `(envs.count, 4)`。列は `ball` の `action`（0 で写っている、1 で写っていない）、`position.x`、`position.y`（中心 px。画像は 640×360）、`scale`（直径 px）。写っている画素が 12 個未満なら `action` が 1 で残りは 0。球を検出するモデル（出力が `ball.*`）の正解に使う |
| `envs.act(y)` | モデルの出力 `y`（形 `(envs.count, 出力数)`。列は `model.outputs` の順）を機体に与える |
| `envs.step(dt)` | 全部の車体を `dt` 秒進める |
| `envs.stop()` | 停止指令 |
| `envs.x`、`envs.y`、`envs.yaw` | 車体の位置 m と向き rad（長さ `envs.count` の配列）。報酬の計算に使える |
| `envs.gimbal_yaw`、`envs.gimbal_pitch` | ジンバルのヨー角（左が正）とピッチ角（下が正）rad。長さ `envs.count` の配列 |
| `envs.led` | 最後に指令した LED の色。形 `(envs.count, 3)`。赤・緑・青の順で 0〜1 |
| `envs.contact` | このステップで壁に当たった車体が `True` の配列 |

モデルは形 `(車体の数, 入力数)` の入力をそのまま受け取れるので、モデルの呼び出し 1 回で全部の車体の出力が得られる。`envs` の値は numpy の配列なので、モデルを GPU に置いたときは、入力を `torch.from_numpy(x).to(device)` でモデルと同じ装置に移し、出力を `.cpu().numpy()` で戻す（ひな形の `infer()` がその形になっている）。

平面は NumPy 配列や PyTorch テンソルで一括計算し、MuJoCo は CPU の別プロセスで物理計算する。Isaac は 1 つのシーンに複数の車体を置く。通常の目標点サンプルの `auto` は Isaac と MuJoCo では CPU、平面では 16384 台以上かつ CUDA を利用可能な場合に GPU を選ぶ。Isaac の起動には NVIDIA GPU が必要。

車体を 1 台だけ動かす `run.env()` もある（`env.reset(x, y, yaw)`、`env.set()`、`env.observe()`、`env.act(y)`、`env.step(dt)`、`env.stop()`、`env.sim.x`、`env.sim.y`、`env.sim.yaw`、`env.sim.contact`。値は 1 台ぶん）。

## 報酬の決め方

報酬は `train.py` の `reward()`（または `episodes()` の中）に書きます。車体ごとの値を、長さ `envs.count` の配列で返します。ひな形の `search()`（交差エントロピー法）は報酬の合計が高い重みを残すだけなので、モデルは報酬に書いたことしか学びません。

1. 先に「成功」の条件を数値で決め、`evaluate()` に書く。学習の良し悪しは、報酬の合計ではなく成功数で判断する。
2. 報酬には `envs.x`、`envs.y`、`envs.yaw`、`envs.contact`、`envs.observe()`、モデルの出力、経過時間を使える（モデルの入力に限らない）。どれも配列なので、条件分けは `np.where` で書く。
3. 毎ステップ、目的までの遠さを引く（例 `-np.abs(誤差)*DT`）。成功したときだけ加点する報酬は、学習の初めに差が付かず進まない。`DT` を掛けると、`DT` を変えても合計の大きさが変わらない。
4. してほしくないこと（振動、大きな指令など）は、主目的より 1 桁小さい係数の減点から足す。大きすぎると、動かない重みが選ばれる。
5. 接触などで試行を打ち切るときは、打ち切りが得にならないよう、残り時間ぶんより大きい減点を入れる（毎ステップの報酬が負だと、早く終わるほど合計が高くなるため）。
6. `tasks()` の条件の範囲を、使う場面を覆う広さにする。範囲の外の動きは保証されない。
7. 学習後は、`metrics.jsonl` に記録した成績（ひな形の `search()` なら `best_validation`）が上がっているか、`manifest.json` の `evaluation` の成功数、`s1 sim` での実際の動きを見る。報酬は上がるのに成功数が増えないときは、報酬が目的とずれている。`--seed` を変えても結果が揃うか確かめる。

入出力の設定から学習、アプリでの実行までを通した例は `docs/MD/User/RoboMaster-S1/02-project.md` の手順 4〜7、報酬を自分で書く例（停止課題 mystop）は `docs/MD/Technical/RoboMaster-S1/13-training.md` にある。

## 制約

- 学習用 SIM が値を作る入力は `pose`（位置、向き、速度）、`imu`（向き、ヨー角速度、前後左右の加速度）、`joints`（`position.4` と `position.5` がジンバルのヨー角とピッチ角 rad、`velocity.4` と `velocity.5` がその角速度。車輪の 0〜3 番は使えない）。ほかの入力をモデルに使うときは、毎試行 `envs.set()` で値を与える。カメラ画像（`camera_yuy2.data.*`）は、`run.envs('mujoco', world='ball')` の環境で `envs.ball(x, y)` を呼ぶと `envs.observe()` で得られる。planar と Isaac の環境では使えない。同じ環境では、入力 `ball`（`ball.action`、`ball.position.x`、`ball.position.y`、`ball.scale`）も学習用 SIM が `envs.marker()` の値で作る。出力が `ball.*` のモデル（球の検出）は車体を動かさないので、`envs.act()` は使わず、`envs.marker()` との差を損失にして学習する。
- 車体を動かせる出力は `velocity`、`cmd_vel`（どちらも `linear.x`、`linear.y`、`angular.z`）と `wheel_rates`（`data.0`〜`data.3`、左前・右前・左後・右後の rad/s）。車体を動かす出力は、このうち 1 つの信号にまとめる。
- 車体のほかに、`gimbal`（`yaw_speed`、`pitch_speed`。rad/s、ヨーは左、ピッチは下が正）と `led_color`（`r`、`g`、`b`。0〜1）を出力に使える。ジンバルは実機と同じく、合成した速さは 180 度/s まで、ヨーは ±250 度、ピッチは上 35 度から下 20 度までで止まり、指令が 0.3 秒届かないと止まる。LED は、0〜1 の外の値を含む指令を無視する。ジンバルと LED を使うモデルは `run.envs()` で学習する（`run.env()` は対応していない）。
- 部屋は 4 m 四方で、機体の中心が動けるのは各軸 ±1.75 m。座標は前が +x、左が +y、反時計回りが正。
- `engine` が `isaac` のときも、同じ `train.py` がそのまま動く。車体は重力のない剛体 1 個の簡略モデルで、前後・左右の速度、旋回（`angular.z`）、`wheel_rates` を使える。壁との接触は `sim.contact` で分かる。車体の中心が ±1.75 m を越えると、壁の位置に戻されて止まり、指令が消える（平面、MuJoCo と同じ部屋）。実行には NVIDIA GPU と使用条件への同意（`ACCEPT_EULA=Y s1 train NAME --engine isaac`）が要る。
- `s1 train`（MuJoCo）は専用のコンテナで動く。そこで使えるのは PyTorch、numpy、Python 標準ライブラリ。
- 同じ名前では学習し直せない（結果を上書きしない）。やり直すときは新しい名前でプロジェクトを作り、ファイルをコピーする。学習が途中で失敗した場合（ONNX への書き出しや C への変換の失敗を含む）は、結果が残らないので、直してから同じ名前でもう一度実行できる。
- `io.yaml` の `model` を変えたら、`s1 project generate NAME` を実行する。入出力の変数の行は作り直されるが、区画の中の自分のコードは書き換えられないので、区画 `compute` を新しい変数に合わせて自分で直す。
- `velocity`（`/rl/cmd_vel`）は試験側が受け取るための出力で、アプリが送っても車輪は直接動かない。`s1 sim APP` の目標到達試験（`pose` と `target` を入力、`velocity` を出力に使うモデルが対象）では、試験側がこの値で仮想機体を動かす。実機や常駐の SIM で車体を動かすモデルは、出力に `cmd_vel` を使う。

## 確認のしかた

```bash
s1 project generate NAME   # io.yaml の検査と、x、y の並びの表示
s1 train NAME
s1 project info NAME       # 設定と、学習後は manifest.json
```
