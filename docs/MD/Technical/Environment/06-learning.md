# 06　強化学習

## MuJoCo

- [Microduck の学習](../../User/Microduck/02-mujoco.md)
- [RoboMaster S1 の学習](../../User/RoboMaster-S1/03-mujoco.md)

訓練結果から推論ノードを作るときは、[機種別の信号定義](../../User/signals.md) で入出力を選択します。

## Isaac Sim 5.1.0 / Isaac Lab 2.3.1

Microduck の USD 変換、ライブ観測、直立 PPO については、[Microduck の Isaac Sim 手順](../Microduck/10-microduck.md#isaac-sim--isaac-lab)を見てください。

実行には、NVIDIA GPU、対応するドライバー、NVIDIA Container Toolkit と、Asset 配信への通信が必要です。始める前に、Isaac Sim の [要件](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html) と [ライセンス](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-omniverse-license-agreement/) を読んでおいてください。イメージは upstream の [Isaac Lab Dockerfile](https://github.com/isaac-sim/IsaacLab/blob/v2.3.1/docker/Dockerfile.base) をベースにしていて、Isaac Lab 本体を明示的にインストールし、ビルドの途中で AppLauncher を読み込めるかを検証します。

```bash
./scripts/isaac build
ACCEPT_EULA=Y ./scripts/isaac import-microduck
ACCEPT_EULA=Y ./scripts/isaac train-microduck --num_envs 32 --max_iterations 2 --seed 42
```

checkpoint と TensorBoard イベントは `artifacts/isaac/rsl_rl/` に出力されます。GPU 上の observation と action は Isaac Lab の中で処理します。学習のサマリーは、次のようにして MCAP に書き出せます。

```bash
RUN="rsl_rl/microduck_isaac_balance/REPLACE_WITH_RUN_DIRECTORY" # 実際のディレクトリに置き換える
ACCEPT_EULA=Y ./scripts/isaac export-metrics "$RUN"
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint /usr/bin/python3 /sdk/sim/learning/metrics_to_mcap.py \
  "artifacts/isaac/$RUN/metrics.jsonl" artifacts/isaac-metrics-01
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info artifacts/isaac-metrics-01
```

MCAP の `/learning/isaac/scalar` には、tag、学習 step、値、wall time が保存されます。カメラや各環境の全時系列まで集めたい場合は、対象タスクのセンサー出力を ROS 2 adapter に追加してください。Isaac Sim を GUI で操作する場合は、NVIDIA の [コンテナストリーミング手順](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_container.html) に従ってください。

## RoboMaster S1 の学習（`s1 train`）

S1 の学習は `sdk/sim/learning/s1/s1_learning.py` が受け持ちます。利用者が書いた `train.py` の `train()` と `evaluate()` を呼び、`--engine` で選んだシミュレーターの車体を並列数ぶん渡します。手順は [S1 の学習](../../User/RoboMaster-S1/02-project.md) と [Isaac での学習](../../User/RoboMaster-S1/04-isaac.md) にあります。

| engine | 動く場所 | 車体の計算 |
|---|---|---|
| planar | s1-sim コンテナ | `batch.PlanarBodies`。全台を numpy（または PyTorch のテンソル）で 1 回の配列計算として進めます |
| mujoco | s1-sim コンテナ | `batch.Workers`。車体 1 台ごとに MuJoCo のプロセスを立て、並列に進めます。常に CPU です |
| isaac | isaac コンテナ | `batch.IsaacBodies`。並列数ぶん（最低 64 台）の車体を 1 つの PhysX シーンに置き、まとめて進めます |

### 計算に使う装置

`train.device`（`sdk/tools/robot_config.py` の `OPTIONS` が既定値の唯一の定義です）は `auto`、`cpu`、`gpu` のどれかです。選んだ装置と理由は、`s1 train` が「計算に使う装置: …（…）」と表示し、`manifest.json` の `device`（実際に使った装置）と `requested_device`（指定）に記録します。

- `gpu` を指定しても、PyTorch から CUDA を使えない環境では、表示を出して CPU に切り替えます。Isaac の Kit（PhysX）も、`isaac_train.kit_device` が同じ判定で装置を決めてから起動します。
- `auto` は、エンジンと並列数から速いほうを選びます。NVIDIA RTX A2000 Laptop GPU（8 GB）と Intel Core i7-14700K で、planar、MuJoCo、Isaac のそれぞれを 16 / 256 / 4096 台で測った範囲では、MuJoCo の 256 台（差は 5 % ほどで、回によって逆転）を除き CPU のほうがはっきり速かったので、いまは常に CPU を選びます（`s1_learning.choose_device`）。数値は [04 の測った時間](../../User/RoboMaster-S1/04-isaac.md#測った時間) にあります。
- s1-sim イメージの PyTorch は、既定では CPU 版です。`S1_SIM_TORCH=cu128` を付けて `./scripts/workspace build s1-sim` を実行すると CUDA 12.8 版になります。コンテナへの GPU の受け渡しは、`./scripts/workspace` が NVIDIA GPU（`/dev/nvidiactl`、または WSL2 の `/dev/dxg` と `/usr/lib/wsl/lib/libcuda.so.1`）を見つけたときに行います。CUDA 版のイメージは約 14.8 GB で、CPU 版（約 4.7 GB）より約 10 GB 大きくなります。

`run.envs(engine, count, tensors=True)` は、観測と報酬を `run.torch_device` 上の PyTorch のテンソルで返します（既定の `tensors=False` は numpy の配列で、以前と同じ結果になります）。テンソルのまま計算すると GPU との転送は減りますが、この車体とモデルの大きさでは、測った範囲で速くはなりませんでした。

### ばらつき（randomization）

training.json の `randomize`、または `train.py` の中の `run.randomize(...)` で、観測のノイズ（`observation_noise`）、指令の遅れ（`action_delay`、制御周期の数）、タイヤの滑りやすさ（`friction`）、車体の重さ（`mass`）、駆動力（`drive_force`）を、環境ごとに乱数で変えられます。指定しないときは何も変えず、以前と同じ学習結果（重みまで同じ）になります。

- planar は、ばらつきを指定したときだけ、Isaac と同じ駆動モデル（応答 100 ms、1 輪あたり最大 4 N）で 0.025 秒ずつ進めます。
- MuJoCo は、`Physics.randomize` が滑りの係数、駆動力の上限、車体の質量と慣性を変えます。
- Isaac は、駆動の計算に倍率を掛けます。

### Isaac の車体の扱い

- 壁（±1.75 m）を越えた車体は、制御周期ごとに壁の位置へ戻して速度と指令を 0 にし、触れた壁ごとに 1 回だけ `contact` を返します。
- `dt` は PhysX の 1 ステップ（0.05 秒）の倍数でなければなりません。端数は丸めずにエラーにします。
- 車体は 5 m 間隔の正方形の格子に並べます。

## Microduck の学習（`duck train`）

io.yaml から作った Microduck の学習用プロジェクト（`duck project new 名前 --training`）は、`sdk/sim/learning/microduck/duck_learning.py` が受け持ちます。利用者の API（`train(run)`、`evaluate(model, run)`、`run.envs()`、`envs.observe()`、`envs.act()`、`envs.step()`）は S1 と同じ形です。手順は [Microduck の 02](../../User/Microduck/02-mujoco.md) にあります。S1 のファイル（`sdk/sim/learning/s1/`）は変えていません。ONNX への書き出しは `s1_learning.export_onnx` と同じ処理を写しています。

`duck train` はホストの Docker で `robot-dev-microduck:cuda12.9` のコンテナを起動し、その中の Python 環境で学習します。Docker に NVIDIA のランタイムがあり、device が `cpu` でないときは `--gpus all` を付けます。同時に動く学習は 1 つで、2 つ目は `.duck-train.lock` で待ちます。学習後に model.onnx を onnx2c で変換できるかを PC 側で確かめ、training.json の `pass` を満たさない結果は `.failed-日時` に移します。

| ファイル | 役割 |
|---|---|
| `duck_learning.py` | `Run`、`Envs`、ばらつき、装置の選択、ONNX への書き出し、manifest.json |
| `control.py` | robotd の 50 Hz の制御周期と同じ指令の経路。duck_bridge の制限（vx ±0.4、vy ±0.3、wz ±1.0）、指数平滑（係数 0.2）、300 ms の指令切れ |
| `physics.py` | `mujoco` engine。上流の scene_backlash.xml（5 ms の物理、制御 1 周期に 4 ステップ）と純正の velstand.onnx。GPU では mujoco_warp と PyTorch、CPU では MuJoCo の C ライブラリとスレッドプール |
| `surrogate.py`、`surrogate.json` | `surrogate` engine。robotd SIM に合わせた近似モデル（物理ではない） |
| `measure.py`、`fit.py` | robotd SIM の速度応答の測定と、surrogate の当てはめ |
| `bench.py` | engine ごとの env-steps/s の測定 |

`physics.py` は、次の点で robotd SIM と意図して違います。ダックは立った姿勢から始めます（robotd SIM は座った姿勢から sitstand で立ち上がります）。床との接触だけを計算します（GPU の接触の領域を小さく保つため）。odom は真の位置です。転んだダックは `envs.fallen` に出して、そのまま寝かせておきます。mujoco_warp は 1 匹あたり接触 24、拘束 128 の領域で動かします。既定の確保量では、8 GB の GPU でメモリが足りなくなりました。

### robotd SIM で測った応答

`measure.py` で、上流の MuJoCo の機体サーバーと無改造の `robotd --sim` を起動し、robotd のソケットに duck_bridge と同じ `robot.move` を送って、機体の真値を 50 Hz で記録しました。速度指令を 6 秒保ち、3 秒止める操作を 42 通り行いました。

| 項目 | 測った値 |
|---|---|
| 前進の不感帯 | 0.15 m/s 以下では歩き出さない。0.16 m/s で 6 秒に 0.019 m、0.17 m/s で 0.349 m、0.20 m/s で 0.568 m 進む（当てはめた閾値 0.165 m/s） |
| 後退、その場の旋回 | −0.1〜−0.3 m/s、±0.2〜±1.0 rad/s のどれも、6 秒で 0.002 m、0.03 rad 以下しか動かない。旋回は前進と同時のときだけ効く（0.2 m/s と 1.0 rad/s で 2.0 rad） |
| 横歩き | 0.1〜0.25 m/s と −0.2、−0.3 m/s では動かない。0.3 m/s では 6 秒で 0.43 m 動く |
| 直進の横ずれ | 前進中に左へ曲がる（6 秒で 0.15〜0.28 rad） |
| odom | 原点は SIM の原点、向きは IMU の向きと同じ。歩くと移動量を約 1.1 倍に読む（odom (0.892, 0.419) に対して真値 (0.804, 0.393)） |
| 座った状態 | robotd SIM は座った姿勢で始まり、機体の高さは約 0.07 m。立つと約 0.12 m |

surrogate は、これらを点の位置と向きのモデルに当てはめたものです（`python3 sdk/sim/learning/microduck/fit.py 測定.json --write`）。当てはめた後、42 通りの操作を surrogate で再生した誤差は、10 秒間の位置の RMS 誤差が平均 0.054 m、終了時の位置の誤差が最大 0.404 m、終了時の向きの誤差が平均 0.073 rad でした。左旋回と右旋回は別の係数にしています。左右で同じ係数にすると、向きの誤差が大きくなりました。

### 計算に使う装置と速さ

`train.device` の `auto` は、PyTorch から CUDA を使えるとき、`mujoco` で並列数 64 以上、`surrogate` で 4096 以上なら GPU を選びます（`duck_learning.choose_device`）。閾値は `bench.py` で測った次の値から決めました。NVIDIA RTX A2000 Laptop GPU（8 GB、別の作業と共有）と 28 スレッドの CPU で、1 env-step はダック 1 匹を robotd の 1 周期（20 ms）進めることです。

| engine | 装置 | 16 匹 | 64 匹 | 256 匹 | 1024 匹 | 2048 匹 |
|---|---|---|---|---|---|---|
| mujoco | GPU | 2,945 | 9,463 | 26,195 | 47,592 | 52,392 |
| mujoco | CPU | 5,377 | 5,107 | 6,149 | — | — |

| engine | 装置 | 64 匹 | 256 匹 | 768 匹 | 4096 匹 | 16384 匹 | 65536 匹 |
|---|---|---|---|---|---|---|---|
| surrogate | GPU | 14.9 万 | 58.8 万 | 178 万 | 918 万 | 3,340 万 | 9,700 万 |
| surrogate | CPU | 44.2 万 | 165 万 | 131 万 | 494 万 | 1,130 万 | 2,350 万 |

mujoco の GPU は、最初に 7.6 秒（64 匹、カーネルのコンパイルを含む）の準備がかかります。PyTorch のメモリの最大は 22 MiB 以下で、mujoco_warp の領域は含みません。mujoco の 8 seed の学習中に `nvidia-smi` を 5 秒ごとに 685 回記録したところ、学習のプロセスが使う GPU のメモリは 126〜258 MiB、GPU 全体の使用量は 4,595〜4,862 MiB（8,192 MiB 中。学習前は約 4,596 MiB）、使用率は中央値 90 %、最大 95 % でした（seed の間の準備の時間を含む平均は 70.6 %。GPU は画面の転送などと共有）。

`--example goal` のサンプル（surrogate で 768 匹、続けて MuJoCo で 384 匹）の学習は次のとおりです。

| 学習 | 学習時間 | env-steps/s | 成功率（64 試行） | 転倒 | 乱れありの成功率 |
|---|---|---|---|---|---|
| surrogate、CPU、seed 1〜8 | 53.6〜73.0 s | 118 万〜126 万 | 0.922〜1.0（平均 0.980） | 0 | 0.844〜0.9375 |
| surrogate、GPU、seed 1 | 141.2 s | 51.9 万 | 1.0 | 0 | 0.9375 |
| mujoco、GPU、seed 43 | 390.5 s | 21.6 万 | 0.9375 | 0 | 0.922 |
| mujoco、GPU、seed 1〜8 | 339.8〜440.2 s（平均 392.3 s） | 20.4 万〜22.8 万 | 0.922〜1.0（平均 0.965） | 0 | 0.781〜0.953（平均 0.910） |

成功率は、学習に使った engine で、固定の 64 個の目標（0.6〜1.8 m 先、全方位）に対して測りました。surrogate の seed 3〜5 は、qemu の代わりの環境を動かしていた間に学習したので、時間が長めです。

### ばらつき（randomization）

training.json の `randomize`、または `run.randomize(...)`、`run.envs(randomize=...)` で、`observation_noise`、`command_delay`（`envs.act()` の回数）、`response_gain`、`deadband`、`push`、`odometry_scale` を、ダックごとに乱数で変えられます。指定しないときは何も変えません。`odometry_scale` は、robotd SIM の odom が移動量を約 1.1 倍に読むことに合わせて加えました。

### 以前の CEM との比較

以前の形式の学習（`sdk/sim/microduck/train-goal`）は、前方 16〜30 cm の目標に向かう 2 入力 2 出力の固定のネットワークを、交差エントロピー法（8 候補、5 世代、170 ステップ）で探します。`duck train cemref --engine mujoco --seed 42` は 6.2 秒で終わり、評価の 4 試行はどれも 5 cm 以内に 1.8〜2.9 秒で到達し、転倒はありませんでした。最高速度は 0.2 m/s で、不感帯のすぐ上です。以前のアプリは 7 秒間姿勢を保ってから 20 cm 先へ進み、robotd のソケットを直接使います。

新しいサンプルは、0.6〜1.8 m 先の全方位の目標に向かい、頭と口も動かし、duck_bridge のトピックだけを使います。課題と成功の判定（0.25 m 以内で停止）が違うので、成功率をそのまま比べることはできません。以前の CEM の課題（目標が 30 cm 以内）は、新しいサンプルでは始めから成功の範囲に入ってしまいます。

## 模倣学習

LeRobot は `./scripts/prepare-assets imitation` で取得できます。外部ソースの取得は `setup-tools` コンテナが行います。ただし、LeRobot 専用の学習コンテナや変換タスクは、このワークスペースの実行構成には入っていません。ROS 2 の MCAP を学習データセットにするときは、機体固有のカメラ同期、座標系、アクションと episode の対応を先に定義し、そのうえで LeRobotDataset に変換してください。
