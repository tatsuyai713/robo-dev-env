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

## 模倣学習

LeRobot は `./scripts/prepare-assets imitation` で取得できます。外部ソースの取得は `setup-tools` コンテナが行います。ただし、LeRobot 専用の学習コンテナや変換タスクは、このワークスペースの実行構成には入っていません。ROS 2 の MCAP を学習データセットにするときは、機体固有のカメラ同期、座標系、アクションと episode の対応を先に定義し、そのうえで LeRobotDataset に変換してください。
