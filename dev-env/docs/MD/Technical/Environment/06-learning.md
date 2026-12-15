# 06　強化学習

倒立振子を MuJoCo と Isaac Lab で学習します。MuJoCo は CPU 上で Gymnasium と Stable-Baselines3 の PPO を使います。Isaac Lab は Isaac Sim の GPU ベクトル環境で RSL-RL の PPO を使います。ただし、状態の順序、力のスケール、物理パラメーターは基盤ごとに違うので、製品の Observation や Action の定義と比べるときは、各タスクの仕様を見てください。

## MuJoCo

KDE のターミナルでは、`cd /workspace` で移動してから `python /sdk/sim/learning/train_mujoco.py --output artifacts/ppo-42` を実行すると学習できます。専用の CPU 学習コンテナでも、同じコマンドを実行できます。

```bash
./scripts/workspace build mujoco-rl
./scripts/workspace --profile rl run --rm --pull never mujoco-rl \
  python /sdk/sim/learning/train_mujoco.py --steps 2048 --seed 42 --output artifacts/ppo-42
```

学習が終わると、学習済みの `policy.zip` と、SHA-256、乱数 seed、型、関節順序、周期などを記録した `manifest.json` が出力されます。

学習済みのポリシーは SIL で評価でき、そのとき適用されたアクションと C++ 制御コアの出力を同じ MCAP に記録できます。

```bash
./scripts/workspace --profile rl run --rm mujoco-rl ./scripts/run-sil \
  artifacts/sil-ppo-42 --policy artifacts/ppo-42/policy.zip --seed 42
```

## Isaac Sim 5.1.0 / Isaac Lab 2.3.1

Microduck の USD 変換、ライブ観測、直立 PPO については、[Microduck の Isaac Sim 手順](../Microduck/10-microduck.md#isaac-sim--isaac-lab)を見てください。

実行には、NVIDIA GPU、対応するドライバー、NVIDIA Container Toolkit と、Asset 配信への通信が必要です。始める前に、Isaac Sim の [要件](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html) と [ライセンス](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-omniverse-license-agreement/) を読んでおいてください。イメージは upstream の [Isaac Lab Dockerfile](https://github.com/isaac-sim/IsaacLab/blob/v2.3.1/docker/Dockerfile.base) をベースにしていて、Isaac Lab 本体を明示的にインストールし、ビルドの途中で AppLauncher を読み込めるかを検証します。

```bash
./scripts/isaac build
ACCEPT_EULA=Y ./scripts/isaac verify
ACCEPT_EULA=Y ./scripts/isaac train --num_envs 256 --max_iterations 100 --seed 42
```

checkpoint と TensorBoard イベントは `artifacts/isaac/rsl_rl/` に出力されます。GPU 上の observation と action は Isaac Lab の中で処理します。学習のサマリーは、次のようにして MCAP に書き出せます。

```bash
RUN="rsl_rl/cartpole_direct/REPLACE_WITH_RUN_DIRECTORY" # 実際のディレクトリに置き換える
ACCEPT_EULA=Y ./scripts/isaac export-metrics "$RUN"
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint /usr/bin/python3 /sdk/sim/learning/metrics_to_mcap.py \
  "artifacts/isaac/$RUN/metrics.jsonl" artifacts/isaac-metrics-01
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info artifacts/isaac-metrics-01
```

MCAP の `/learning/isaac/scalar` には、tag、学習 step、値、wall time が保存されます。カメラや各環境の全時系列まで集めたい場合は、対象タスクのセンサー出力を ROS 2 adapter に追加してください。Isaac Sim を GUI で操作する場合は、NVIDIA の [コンテナストリーミング手順](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_container.html) に従ってください。

## 模倣学習

LeRobot は `./scripts/prepare-assets imitation` で取得できます。外部ソースの取得は `setup-tools` コンテナが行います。ただし、LeRobot 専用の学習コンテナや変換タスクは、このワークスペースの実行構成には入っていません。ROS 2 の MCAP を学習データセットにするときは、機体固有のカメラ同期、座標系、アクションと episode の対応を先に定義し、そのうえで LeRobotDataset に変換してください。
