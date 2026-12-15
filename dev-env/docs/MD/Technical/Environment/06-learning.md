# 06　強化学習

MuJoCo は Gymnasium と Stable-Baselines3 PPO を CPU で動かします。Isaac Lab は Isaac Sim の GPU ベクトル環境と RSL-RL PPO を使用します。両方で倒立振子の例を使います。状態順序、力のスケール、物理パラメーターが基盤ごとに異なるので、製品の Observation / Action 定義と比較するときは各タスクの仕様を参照してください。

## MuJoCo

KDE の端末では `cd /workspace` 後に `python /sdk/sim/learning/train_mujoco.py --output artifacts/ppo-42` で学習できます。専用の CPU 学習コンテナでも同じコマンドを実行できます。

```bash
./scripts/workspace build mujoco-rl
./scripts/workspace --profile rl run --rm --pull never mujoco-rl \
  python /sdk/sim/learning/train_mujoco.py --steps 2048 --seed 42 --output artifacts/ppo-42
```

学習済み `policy.zip` と、SHA-256・乱数 seed・型・関節順序・周期などを含む `manifest.json` が出力されます。

学習済みポリシーを SIL で評価し、適用アクションと C++ 制御コアの出力を同じ MCAP に記録できます。

```bash
./scripts/workspace --profile rl run --rm mujoco-rl ./scripts/run-sil \
  artifacts/sil-ppo-42 --policy artifacts/ppo-42/policy.zip --seed 42
```

## Isaac Sim 5.1.0 / Isaac Lab 2.3.1

Microduck の USD 変換、ライブ観測、直立 PPO は [Microduck の Isaac Sim 手順](../Microduck/10-microduck.md#isaac-sim--isaac-lab)を参照してください。

NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit、Asset 配信への通信が必要です。Isaac Sim の [要件](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html) と [ライセンス](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-omniverse-license-agreement/) を確認してください。upstream の [Isaac Lab Dockerfile](https://github.com/isaac-sim/IsaacLab/blob/v2.3.1/docker/Dockerfile.base) をベースに、Isaac Lab 本体を明示的にインストールし、ビルド中に AppLauncher の読み込みを検証します。

```bash
./scripts/isaac build
ACCEPT_EULA=Y ./scripts/isaac verify
ACCEPT_EULA=Y ./scripts/isaac train --num_envs 256 --max_iterations 100 --seed 42
```

checkpoint と TensorBoard イベントは `artifacts/isaac/rsl_rl/` に出力されます。GPU の observation / action は Isaac Lab 内で処理し、学習サマリーを MCAP に書き出せます。

```bash
RUN="rsl_rl/cartpole_direct/REPLACE_WITH_RUN_DIRECTORY" # 実際のディレクトリに置き換える
ACCEPT_EULA=Y ./scripts/isaac export-metrics "$RUN"
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint /usr/bin/python3 /sdk/sim/learning/metrics_to_mcap.py \
  "artifacts/isaac/$RUN/metrics.jsonl" artifacts/isaac-metrics-01
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info artifacts/isaac-metrics-01
```

MCAP の `/learning/isaac/scalar` に tag、学習 step、値、wall time を保存します。カメラや各環境の全時系列を収集する場合は、対象タスクのセンサー出力を ROS 2 adapter に追加してください。GUI で Isaac Sim を操作する場合は NVIDIA の [コンテナストリーミング手順](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_container.html) を参照してください。

## 模倣学習

`./scripts/prepare-assets imitation` で LeRobot を取得できます。外部ソースの取得は `setup-tools` コンテナで行います。LeRobot 専用の学習コンテナや変換タスクは、このワークスペースの実行構成には含まれません。ROS 2 MCAP を学習データセットにする際は、機体固有のカメラ同期、座標系、アクションと episode の対応を定義してから LeRobotDataset に変換します。
