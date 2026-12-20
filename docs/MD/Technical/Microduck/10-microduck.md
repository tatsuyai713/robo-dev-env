# 10　Microduck の開発コンテナ

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](05-microduck-control-workflows.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](04-robotd.md)

公式の Microduck MJCF、3D メッシュ、歩行・直立用 ONNX ポリシーは、リビジョンを固定して取得します。CPU の開発ループでは、MuJoCo 3.10、上流の BAM アクチュエータモデルと関節のバックラッシュ設定、50 Hz のポリシー推論を使います。実機側は、上流の Rust ファームウェアを使います。

実機の OS、センサー、歩行推論、サーボ制御については、[Microduck 純正実機の内部構成](02-microduck-internals.md) を見てください。

## セットアップと実行

この章のコマンドは、`dev-env` ディレクトリに移動してから実行します。初回はセットアップを実行してください。Microduck の依存関係と KDE ランチャーは、セットアップで組み込まれます。

```bash
./scripts/run-dev setup
./scripts/run-dev gui
./scripts/run-dev microduck
```

最後のコマンドは、KDE のアプリメニューの **Microduck SIL** と同じ動作をします。公式メッシュの機体を MuJoCo でレンダリングし、既定では 30 秒間、速度指令ゼロの直立状態を実行します。GUI が要らない開発では、次のコマンドが使えます。

```bash
./scripts/run-dev setup --headless
./scripts/run-dev start
./scripts/workspace exec dev ./scripts/run-microduck artifacts/microduck-walk --steps 300 --twist 0.30 0 0
```

資産だけを取得する場合は、`./scripts/prepare-assets microduck` を実行します。取得と検証は `setup-tools` コンテナの中で行われます。組み込んでいるパッケージは、[Microduck RL](https://github.com/pollen-robotics/microduck_rl)、[Microduck 本体](https://github.com/pollen-robotics/microduck)、[公式ポリシー](https://huggingface.co/pollen-robotics/microduck-policies)です。STL のライセンスは Pollen Robotics の CC BY-NC-SA 4.0 で、詳細は取得先の `LICENSE-MODELS.md` にあります。

## ライブで観測する

KDE の **Microduck SIL** でバイナリを選ぶと、Lichtblick が WSS 接続と専用レイアウトを開きます。[MCAP Navigator](https://127.0.0.1:8081/) では [センサー記録](../../../../samples/README.md) を選びます。画面には、3D、角速度、加速度、関節角度、ベース姿勢が表示されます。

表示用の外観は、[公式 MJCF](https://github.com/pollen-robotics/microduck_rl/tree/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf/src/mjlab_microduck/robot/microduck) を [表示用 URDF](../../../../sdk/robot/microduck/microduck.urdf) に変換して作ったものです。URDF は 16 リンク、67 個の visual で、公式の STL 39 種を参照します。物理演算には MJCF を使い、動きは TF で反映します。URDF は可視化用で、実機の関節制限や慣性は定義していません。再生成するときは、`./scripts/workspace exec dev python3 /sdk/robot/microduck/export_visual.py` を実行します。STL は Copyright Pollen Robotics で、ライセンスは [CC BY-NC-SA 4.0](https://github.com/pollen-robotics/microduck_rl/blob/5cb94acc14fdaeca0e0e2b20e076b18761db0aaf/LICENSE-MODELS.md) です。


| トピック | 用途 |
|---|---|
| `/sim/microduck/joint_states` | 15 関節の角度、速度、アクチュエータ出力 |
| `/sim/microduck/base_pose` | MuJoCo が計算した胴体の位置と姿勢 |
| `/sim/microduck/model` | RViz 用 STL マーカー |
| `/sim/tf` | 各リンクと IMU の座標変換 |
| `/sim/microduck/imu` | IMU 姿勢、角速度 rad/s、加速度 m/s² |
| `/sim/microduck/policy_step` | 14 次元のポリシー出力、15 個の目標角度、使用した速度指令、ポリシー SHA-256 |
| `/sim/microduck/clock` | 仮想時刻 |
| `/sim/microduck/lwrcl_status` | lwrcl の C++ 購読ノードが計数した正常・不正の関節状態 |

実行中に、別の端末から指令を変えられます。これはシミュレーション用の指令で、採用された値は MCAP の `policy_step` に残ります。

```bash
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 topic pub --once \
  /sim/microduck/sdk/cmd_vel geometry_msgs/msg/Twist '{linear: {x: 0.30}}'
```

終了したあとは、同じ Lichtblick の左ペインから MCAP を開くか、次のコマンドで記録を検査します。

```bash
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint /usr/bin/python3 \
  -m sim.microduck.check_recording artifacts/microduck-walk --steps 300 --require-lwrcl
```

## ポリシー開発

CPU で推論して目で確かめるときは、`./scripts/run-microduck --policy /path/to/export.onnx` を使います。この経路は、入出力が同梱の `velstand` と互換のポリシーを前提にしています。

GPU での歩行 PPO 学習では、公式の mjlab タスクを `microduck-train` コンテナで起動します。通常は `duck stock` から使います。コンテナの作り直し、学習、エクスポート、robotd SIM での確認、実機への配布までの手順は [08 robotd を使った歩行モデルの評価](08-microduck-robotd-workflow.md) にあります。

| 項目 | 内容 |
|---|---|
| イメージ | `robot-dev-microduck:cuda12.9`（[MicroduckTraining.Dockerfile](../../../../dev-env/containers/MicroduckTraining.Dockerfile)。CUDA 12.9.1 runtime、Ubuntu 24.04、Python 3.12、uv 0.8.22） |
| Python 環境 | `dev-env/artifacts/microduck-training-env`。microduck_rl の `uv.lock` どおり mjlab 1.3.0、mujoco-warp 3.8.1、warp-lang 1.12.0、torch 2.9.1（CUDA 12）、rsl-rl-lib 5.0.1 |
| キャッシュ | `dev-env/artifacts/microduck-training-cache`（uv と Warp のカーネル。初回の Warp コンパイルは約 30 秒） |
| 作業ディレクトリ | `workspace/microduck/results/stock/NAME`。学習器の `logs/` はここにでき、`vendor/` には書き込みません |
| GPU | Compose の `deploy.resources` で NVIDIA GPU を予約します。W&B は使わず、TensorBoard 形式で記録します（`WANDB_MODE=offline`） |

```bash
./scripts/prepare-assets microduck
duck stock setup
duck stock train walk01 --task Mjlab-Velocity-Flat-MicroDuck --envs 256 --iterations 5
```

`duck stock setup` は、イメージがなければ `./scripts/workspace --profile microduck-training build microduck-train` を実行し、続けて `uv sync --locked` で Python 環境をそろえます。Compose の既定コマンド（`./scripts/workspace run --rm microduck-train`）も残してあり、その場合の出力は `workspace/microduck/results/walk/` です。正式なタスク設定は、取得した `vendor/microduck_rl/README.md` を見てください。

配布の練習用に、機体の代わりになる疑似機体のイメージ `robot-dev-duck-fake-robot:trixie`（[MicroduckFakeRobot.Dockerfile](../../../../dev-env/containers/MicroduckFakeRobot.Dockerfile)）も用意しています。Debian 13 に sshd、ユーザー microduck、robotd イメージの robotd と robotctl を入れたもので、`duck stock fake-robot up` で起動します。モーター、updaterd、configd はありません。

## Isaac Sim / Isaac Lab

既存の Isaac Sim 5.1.0 / Isaac Lab 2.3.1 コンテナで、公式 MJCF を USD に変換して使います。[NVIDIA の動作要件](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html)を満たす GPU ホストと、NVIDIA Container Toolkit が必要です。

初回は次の順に準備します。GUI 用のセットアップで Isaac イメージを作成済みの場合は、最初の二行を省略できます。

```bash
./scripts/run-dev setup --headless
./scripts/isaac build
ACCEPT_EULA=Y ./scripts/isaac import-microduck
```

次のコマンドは、Microduck の関節を動かして観測します。既定では、ベースを固定して頭部のヨー軸を動かします。浮動ベースでの PhysX の挙動を見るときは、`--free-base` を追加します。

```bash
ACCEPT_EULA=Y ./scripts/isaac run-microduck --steps 1500
```

[Lichtblick](https://127.0.0.1:8080/) では、`/sim/microduck/joint_states`、`/sim/microduck/joint_targets`、`/sim/microduck/base_pose`、`/sim/microduck/model` を表示できます。3D の固定フレームは `world` です。lwrcl の受信診断は `/sim/microduck/lwrcl_status` に出ます。各実行の MCAP と元の時系列は、`artifacts/isaac/microduck/run.*/` に保存されます。

KDE の **Microduck Isaac Sim** は、PhysX をヘッドレスで実行し、Chrome の Lichtblick でライブ接続を開きます。ネイティブの RTX ウィンドウを試す場合は、`run-microduck --desktop` を指定します。互換レイヤー適用前には RTX 初期化中に異常終了していました。標準イメージへの適用方法とヘッドレスでの撮影試験は [RTX 描画の確認](../../User/isaac-rtx.md) を参照してください。このほか、Isaac Sim のコンテナからは、オプションの `run-microduck --stream --steps 3000` で WebRTC 配信も使えます。

### 目標追従モデルの学習

[io.yaml の目標追従プロジェクト](../../User/Microduck/03-isaac.md) は `duck train 学習名 --engine isaac` で USD の並列シーンを使います。上位の速度指令と姿勢を交差エントロピー法で調整し、歩行には純正 velstand を使います。物理は 200 Hz、歩行推論は 50 Hz、目標追従は 10 Hz です。学習と [SIM での検証](../Isaac-PPO.md) は別々に実行できます。

### 関節を直接制御する直立タスク

PhysX で直立姿勢を学習する PPO タスクも用意しています。1,500 ステップの可視化とこの PPO タスクは、別々に実行できます。

```bash
ACCEPT_EULA=Y ./scripts/isaac train-microduck --num_envs 32 --max_iterations 2 --seed 42
```

学習ログとチェックポイントは `artifacts/isaac/rsl_rl/microduck_isaac_balance/` に保存されます。Isaac 側は PhysX の位置アクチュエータを使うので、MuJoCo/BAM の `velstand` チェックポイントとは観測と行動の仕様が違います。実機デーモンやクライアントを開発する場合は、上流の [robotd を使うシミュレーション](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/robot/simulation.md)を見てください。

## このワークスペースでの確認結果

次は、どれも PC の MuJoCo のシミュレーションで確かめた結果です。実機では確かめていません。

- 公式メッシュの MuJoCo でのレンダリングは確認済みです。画像は `../samples/microduck-render.png` です。
- 前進歩行は確認済みです（条件: 前進指令 0.30 m/s、300 ステップ。結果: 約 6 秒で機体の基準位置が前方へ 0.896 m 移動）。
- 実行中の指令切り替えと記録は確認済みです（条件: ROS 2 の速度指令で直立から歩行に切り替え、420 ステップ。結果: 欠損なく MCAP に保存。lwrcl が関節状態を購読し、不正サンプルは 0 件）。
