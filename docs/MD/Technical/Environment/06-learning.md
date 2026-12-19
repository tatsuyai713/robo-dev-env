# 06　強化学習

[S1 のカラー画像によるボール追従](../../User/RoboMaster-S1/00-start.md) では、MuJoCo と Isaac Lab の両方で同じ CNN を PPO で学習できます。[画像入力と推論の仕様](../RoboMaster-S1/06-s1-topics.md) に、学習時のテンソルから実機用 C++ までの対応をまとめています。

## MuJoCo

- [Microduck の学習](../../User/Microduck/02-mujoco.md)
- [RoboMaster S1 の学習](../../User/RoboMaster-S1/03-mujoco.md)

訓練結果から推論ノードを作るときは、[機種別の信号定義](../../User/signals.md) で入出力を選択します。

## Isaac Sim 5.1.0 / Isaac Lab 2.3.1

機種別の学習・SIM 評価は [S1・Microduck の PPO 学習と SIM 検証](../Isaac-PPO.md) にまとめています。S1 の目標追従 PPO は RSL-RL、Microduck の目標追従は純正の歩行推論と PPO または交差エントロピー法を使います。

### Microduck の関節制御と直立 PPO

Microduck の USD 変換、ライブ観測、直立 PPO については、[Microduck の Isaac Sim 手順](../Microduck/10-microduck.md#isaac-sim--isaac-lab)を見てください。

実行には、NVIDIA GPU、対応するドライバー、NVIDIA Container Toolkit と、Asset 配信への通信が必要です。この節のコマンドは `dev-env` フォルダで実行します（`cd dev-env`。KDE の端末では `/robo-dev-env/dev-env`）。始める前に、Isaac Sim の [要件](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html) と [ライセンス](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-omniverse-license-agreement/) を読んでおいてください。イメージは upstream の [Isaac Lab Dockerfile](https://github.com/isaac-sim/IsaacLab/blob/v2.3.1/docker/Dockerfile.base) をベースにしていて、Isaac Lab 本体を明示的にインストールし、ビルドの途中で AppLauncher を読み込めるかを検証します。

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

### 目標追従 PPO

`ppo_env.py` が Isaac Lab の DirectRLEnv、`ppo_mujoco.py` が MuJoCo の並列環境、`ppo_isaac.py` が PPO の更新と学習後の評価を受け持ちます。ONNX 出力は学習時の PyTorch 参照値と照合します。`s1 evaluate 学習名 --engine mujoco` では ONNX を使って通常と外乱ありの条件で試験します。`s1 results 学習名` で学習、独立評価、関連アプリの SIL 記録を確認できます。

### train.py の並列環境

S1 の学習は `sdk/sim/learning/s1/s1_learning.py` が受け持ちます。利用者が書いた `train.py` の `train()` と `evaluate()` を呼び、`--engine` で選んだシミュレーターの車体を並列数ぶん渡します。手順は [S1 の学習](../../User/RoboMaster-S1/02-project.md) と [Isaac での学習](../../User/RoboMaster-S1/04-isaac.md) にあります。

| engine | 動く場所 | 車体の計算 |
|---|---|---|
| planar | s1-sim コンテナ | `batch.PlanarBodies`。全台を numpy（または PyTorch のテンソル）で 1 回の配列計算として進めます。並列数は 1048576 まで（GPU のメモリは、`tensors=True` で 434 MiB、numpy の値で 237 MiB） |
| mujoco | s1-sim コンテナ | `batch.Workers`。CPU のコアごとに MuJoCo のプロセスを立て、車体を分けて並列に進めます。常に CPU です。並列数は 4096 まで |
| isaac | isaac コンテナ | `batch.IsaacBodies`。並列数ぶん（最低 64 台）の車体を 1 つの PhysX シーンに置き、まとめて進めます |

S1 の学習コンテナが異常終了したとき、途中の出力があればホストが学習名に `.interrupted-日時` を付けた場所に移し、その場所を表示します。同じ名前でもう一度学習できます。

### 計算に使う装置

`train.device`（`sdk/tools/robot_config.py` の `OPTIONS` が既定値の唯一の定義です）は `auto`、`cpu`、`gpu` のどれかです。選んだ装置と理由は、`s1 train` が「計算に使う装置: …（…）」と表示し、`manifest.json` の `device`（実際に使った装置）と `requested_device`（指定）に記録します。

- `gpu` を指定しても、PyTorch から CUDA を使えない環境では、表示を出して CPU に切り替えます。Isaac の Kit（PhysX）も、`isaac_train.kit_device` が同じ判定で装置を決めてから起動します。
- `auto` は、エンジンと並列数から、計算に使う装置を選びます（`s1_learning.choose_device`）。しきい値は `sdk/tools/robot_config.py` の `S1_AUTO_GPU` だけに書きます。NVIDIA RTX A2000 Laptop GPU（8 GB）と Intel Core i7-14700K（28 スレッド）で、planar の 1 ステップ（入力、モデル、出力、物理）は、numpy の値のまま CPU と GPU が 8192 台で並び（CPU 1.96 ms、GPU 1.91 ms）、16384 台で GPU が 1.6 倍、65536 台で 2.2 倍、1048576 台で 3 倍速くなりました（`tensors=True` なら 6 倍と 10 倍）。そのため planar は 16384 台から GPU を選びます。Isaac は上限の 4096 台まで CPU のほうが速いとして（この比較の測定値は文書に残っていません。未確認）、MuJoCo の物理は CPU で計算するので、どちらも CPU を選びます。PyTorch が CPU 版で GPU のほうが速い並列数のときは、CPU で計算したうえで CUDA 版の入れ方を表示します。
- s1-sim イメージの PyTorch は、既定では CPU 版です。`S1_SIM_TORCH=cu128` を付けて `./scripts/workspace build s1-sim` を実行すると CUDA 12.8 版になります。コンテナへの GPU の受け渡しは、`./scripts/workspace` が NVIDIA GPU（`/dev/nvidiactl`、または WSL2 の `/dev/dxg` と `/usr/lib/wsl/lib/libcuda.so.1`）を見つけたときに行います。CUDA 版のイメージは約 14.8 GB で、CPU 版（約 4.7 GB）より約 10 GB 大きくなります。

`run.envs(engine, count, tensors=True)` は、観測と報酬を `run.torch_device` 上の PyTorch のテンソルで返します（既定の `tensors=False` は numpy の配列で、以前と同じ結果になります）。テンソルのまま計算すると GPU との転送が減ります。この車体とモデルの大きさでは、数千台までは速くなりませんが、planar の 65536 台では 1 ステップが numpy の値の GPU 7.0 ms に対して 2.7 ms、1048576 台では 135 ms に対して 41 ms でした。

### ばらつき（randomization）

training.json の `randomize`、または `train.py` の中の `run.randomize(...)` で、観測のノイズ（`observation_noise`）、指令の遅れ（`action_delay`、制御周期の数）、タイヤの滑りやすさ（`friction`）、車体の重さ（`mass`）、駆動力（`drive_force`）を、環境ごとに乱数で変えられます。指定しないときは何も変えず、以前と同じ学習結果（重みまで同じ）になります。

- planar は、ばらつきを指定したときだけ、Isaac と同じ駆動モデル（応答 100 ms、1 輪あたり最大 4 N）で 0.025 秒ずつ進めます。
- MuJoCo は、`Physics.randomize` が滑りの係数、駆動力の上限、車体の質量と慣性を変えます。
- Isaac は、駆動の計算に倍率を掛けます。

### Isaac の車体の扱い

- 壁（±1.75 m）を越えた車体は、制御周期ごとに壁の位置へ戻して速度と指令を 0 にし、触れた壁ごとに 1 回だけ `contact` を返します。
- `dt` は PhysX の 1 ステップ（0.05 秒）の倍数でなければなりません。端数は丸めずにエラーにします。
- 車体は 5 m 間隔の正方形の格子に並べます。

### 学習結果から機体のアプリまで（目標追従とボール追従）

S1 には、学習結果をアプリにする経路が 2 つあります。一つは `s1 train` で学習する小さなモデル（目標追従の MLP など）で、ONNX を onnx2c で C のコードに変換し、1 本のアプリに組み込みます。もう一つはカメラ画像でボールを追う CNN で、`sdk/training/ball-follow` のスクリプトで学習し、認識（vision）と計画（plan）の 2 つのノードを持つ 1 つのプロジェクトにします。MLP（多層パーセプトロン）は全結合層だけのニューラルネットワーク、CNN（畳み込みニューラルネットワーク）は画像を畳み込み層で処理するニューラルネットワークです。

```mermaid
flowchart TB
  subgraph Goal["目標追従（1 本のアプリ）"]
    G1["s1 project new NAME --training [--example goal]"] --> G2["s1 train NAME --engine planar|mujoco|isaac"]
    G2 --> G3["workspace/s1/results/training/NAME/model.onnx"]
    G3 --> G4["s1 project new APP --from NAME"]
    G4 -->|"onnx2c"| G5["APP/model.c と policy.hpp"]
    G5 --> G6["s1 project build / deploy APP"]
  end
  subgraph Ball["ボール追従（vision と plan の 2 ノード）"]
    B0["sim.sh train NAME --engine mujoco|isaac（B1 と B2 を続けて）"] -.-> B1
    B1["sim.sh train-vision NAME --engine mujoco|isaac"] -->|"vision.json"| B2["sim.sh train-plan NAME --engine mujoco|isaac"]
    B2 -->|"plan.json と visual.json"| B3["workspace/s1/results/ball-follow/NAME/"]
    B3 --> B4["run（export.py）"]
    B4 -->|"確認に通ったとき"| B8["vision.onnx、plan.onnx、gate.json"]
    B8 --> B5["s1 project new P --example ball-follow|ball-drive --from NAME"]
    B5 -->|"onnx2c"| B6["P/vision と P/plan に model.c と policy.hpp"]
    B6 --> B7["s1 project deploy P --backend native|zenoh"]
  end
```

**目標追従の経路。** `s1 train` が利用者の `train.py` で学習し、学習したモデルを `model.onnx` に書き出します。`s1 project new APP --from 学習名` を実行すると、onnx2c（ONNX を依存のない C のコードに変換するツール）が `model.onnx` から `model.c` を作り、`policy.hpp` が io.yaml の入出力とモデルをつなぎます（[app_io.py](../../../../sdk/policy/app_io.py)）。装置の選び方は上の「計算に使う装置」のとおりです。

**ボール追従の経路。** 学習は [sim.sh](../../../../sdk/training/ball-follow/sim.sh) から [visual.py](../../../../sdk/training/ball-follow/visual.py) を呼びます。カメラ、ジンバル、ボールの寸法（焦点距離 320 px、カメラの位置と向き、ジンバルの可動範囲、半径 5 cm の床のボール、学習する距離と止まる距離）は [optics.py](../../../../sdk/training/ball-follow/optics.py) の 1 か所にあり、学習のどの段階もこの値を使います。SIM のカメラも同じ値です。使った値は `vision.json` と `visual.json` の `optics` に記録されます。

`bash sdk/training/ball-follow/sim.sh train 学習名 --engine mujoco|isaac`（User ガイド 00 の 04、05）は、次の 1 と 2 を同じシードで続けて行い、同じファイルを書きます。既定は並列 12（MuJoCo）／36（Isaac）、PPO 48 反復、シード 43 で、同じコマンドは同じ重みになります（Isaac は同じ PC と GPU で確認）。

1. `bash sdk/training/ball-follow/sim.sh train-vision 学習名 --engine mujoco|isaac` が、認識のモデル（CNN と注意機構。ボールが見えているか、中心、直径、色を出す）の重みを `vision.json` に書きます。確かめ用の床のボールの画像で計画ノードの床の確認に通る割合が 90 % に届かなければ、シードを変えて最大 3 候補を学習し、最良のものを残します。
2. `sim.sh train-plan 学習名 --engine mujoco|isaac` が、認識のモデルを固定したまま計画のモデル（検出 7 値とジンバル角 2 つ → 前後、旋回、ジンバル左右・上下、LED の赤・緑・青）を PPO で学習し、`plan.json` と、両方をまとめた `visual.json` を書きます。動きの出力は、計画ノードがボールを見て指令を送った手順だけから学びます（見えていない手順の動きは車体に届かず、その優位度は雑音なので）。以前の版はこれを分けておらず、MuJoCo の既定の学習が止まる大きさで後ろ向きの指令を出して確認に通りませんでした。今もシードによっては通りません（[15 の学習から書き出しまで](../RoboMaster-S1/15-ball-pair.md#学習から書き出しまで)）。`plan.json` には `vision.json` の SHA-256 が入り、学習中に認識のモデルが変わると止まります。
3. `bash sdk/training/ball-follow/run 学習名` は [export.py](../../../../sdk/training/ball-follow/export.py) を呼び、2 つのモデルを ONNX に書き出し、プロジェクトを作るときと同じ onnx2c で C にして、PyTorch、ONNX Runtime、C の出力の一致と、C での画像からの判断（検出、床の確認、計画、LED）を確かめます。全部に通った場合だけ、`vision.onnx`、`plan.onnx` と `gate.json` を結果のフォルダーに書きます。通らなければ、学習の設定と次に試すコマンド（[advice.py](../../../../sdk/training/ball-follow/advice.py)）を表示して書き出しを中止し、終了コード 1 で終わります。`run 学習名 --check` は同じ確認を書き出しなしで行います（`sim.sh play` が最後に使います）。
4. `s1 project new P --example ball-follow|ball-drive --from 学習名` は [ball_pair.py](../../../../sdk/tools/ball_pair.py) を使い、プロジェクト `P` を作ってノード `vision` と `plan` を加え、例題 [sdk/examples/s1-ball-follow](../../../../sdk/examples/s1-ball-follow) のソースを写し、確認に通った ONNX を onnx2c で各ノードの `model.c` と `model.hpp` にし、`model.json` と `pair_model.hpp`（`vision.json` の `optics` から取ったカメラの寸法 `PAIR_FOCAL_PX` など。ball-drive では `PAIR_DRIVE`）を書きます。`gate.json` がない、または記録した SHA-256 が今のファイルと合わないと止まります。ソースと io.yaml はバックエンドによらず同じで、バックエンドは `s1 project build` と `deploy` の `--backend native|zenoh` で選びます。Native の IPC グループへの画像の直接配信、中継の排他、Zenoh の `camera/image_yuy2` と `follow_rates` の経路は、今のソースでは実機で動かしていません（SIM では動きます。[15　画像認識と行動計画](../RoboMaster-S1/15-ball-pair.md)）。

**GPU を使うのはどこか。** `visual.py` は、`--engine isaac` のときだけ `cuda:0`（GPU）で計算し、`--engine mujoco` では CPU で計算します。`--engine isaac` は isaac コンテナで動くので、NVIDIA GPU と `ACCEPT_EULA=Y` が必要です。`run` の確認は CPU で計算します。目標追従の `s1 train` の装置は `train.device` で決まります。

## Microduck の学習（`duck train`）

io.yaml から作った Microduck の学習用プロジェクト（`duck project new 名前 --training`）は、`sdk/sim/learning/microduck/duck_learning.py` が受け持ちます。利用者の API（`train(run)`、`evaluate(model, run)`、`run.envs()`、`envs.observe()`、`envs.act()`、`envs.step()`）は S1 と同じ形です。手順は [Microduck の 02](../../User/Microduck/02-mujoco.md) にあります。ONNX への書き出しは `s1_learning.export_onnx` と同じ処理を写しています。

`duck train 学習名 --engine isaac` は Isaac Lab コンテナ内で [目標追従の学習](../../User/Microduck/03-isaac.md) を行います。USD から作る PhysX シーンを学習と評価で共有し、`manifest.json` の `throughput.isaac` に装置とステップ数を記録します。出力した ONNX を含むアプリは `duck sim` の robotd SIM で検証します。

MuJoCo と surrogate の学習はホストの Docker で `robot-dev-microduck:cuda12.9` のコンテナを起動し、その中の Python 環境で学習します。Docker に NVIDIA のランタイムがあり、device が `cpu` でないときは `--gpus all` を付けます。同時に動く学習は 1 つで、2 つ目は `.duck-train.lock` で待ちます。先に同じ名前の学習が成功すると、待っていた側は結果を上書きせず終了します。学習中の出力は一時ディレクトリに置き、検査に通った結果だけを学習名のディレクトリに保存します。学習後に model.onnx を onnx2c で変換できるかを PC 側で確かめ、training.json の `pass` を満たさない結果は `.failed-日時` に移します。

| ファイル | 役割 |
|---|---|
| `duck_learning.py` | `Run`、`Envs`、ばらつき、装置の選択、ONNX への書き出し、manifest.json |
| `control.py` | robotd の 50 Hz の制御周期と同じ指令の経路。robotd を使わない SIM の速度範囲（vx ±0.4、vy ±0.3、wz ±1.0）、指数平滑（係数 0.2）、300 ms の指令切れ |
| `isaac_train.py`、`isaac_bodies.py` | Isaac Lab 起動、PhysX 200 Hz、純正 velstand の推論 50 Hz。目標点の例では上位の指令 10 Hz |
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

PyTorch から CUDA を使えるとき、`train.device` が `auto` なら、`isaac` は常に GPU、`mujoco` は並列数 128 以上、`surrogate` は 8192 以上で GPU を選びます（`duck_learning.choose_device`、しきい値は `AUTO_MUJOCO_GPU` と `AUTO_SURROGATE_GPU`）。CUDA を使えないときは、`auto` でも `gpu` でも CPU になります。ここで決まるのは SIM（`run.envs()`）の装置と `run.device`、`run.torch_device` だけで、モデルをどこに置くかは train.py が決めます。`--example goal` のサンプルの train.py は、`auto` で GPU が選ばれても、小さなモデルを `Model()` のまま CPU に置きます（入力と出力が numpy なので、そのほうが速いため）。`auto` で GPU を選んだ学習でも、NumPy 配列を使う `surrogate` は 8192 匹未満なら CPU で動きます。`tensors=True` で作る環境と、`device: gpu` を明示して GPU が使える場合は、この切り替えを行いません（`Run.envs_device`）。

並列数は目安です。CPU や GPU、学習するモデルによって速い装置は変わります。`duck train 学習名 --device cpu` または `--device gpu` で指定できます。

Core i7-14700K（28 スレッド）と RTX A2000 Laptop GPU（8 GB）を使い、`sdk/sim/learning/microduck/bench.py` で各条件を 10 秒ずつ 3 回、seed 0 で測りました。表は 1 秒に進められた env-step 数の最小〜最大です。1 env-step は 1 匹を 20 ms 進めることです。観測と指令を 10 Hz で行い、学習モデルの更新と初期化は含めません。

| MuJoCo（匹） | CPU | GPU |
|---:|---:|---:|
| 64 | 3,982〜13,784 | 11,261〜11,583 |
| 80 | 5,816〜15,219 | 13,292〜13,794 |
| 96 | 7,255〜14,222 | 15,365〜15,963 |
| 112 | 8,227〜13,947 | 17,452〜17,994 |
| 128 | 7,337〜15,697 | 19,070〜19,935 |
| 192 | 15,212〜20,370 | 25,397〜26,252 |
| 256 | 17,400〜23,253 | 29,392〜30,885 |
| 384 | 17,719〜28,197 | 36,806〜37,991 |

| 代理モデル（匹） | CPU | GPU |
|---:|---:|---:|
| 64 | 457,102〜467,361 | 191,032〜191,710 |
| 256 | 1,703,756〜1,771,207 | 752,135〜760,280 |
| 768 | 4,166,653〜4,287,419 | 2,252,952〜2,292,179 |
| 2,048 | 8,963,979〜9,010,288 | 5,970,372〜6,065,476 |
| 4,096 | 12,997,412〜13,182,398 | 11,848,478〜11,951,110 |
| 16,384 | 23,016,167〜23,330,430 | 44,658,403〜45,676,588 |
| 65,536 | 25,159,293〜34,307,523 | 119,934,653〜122,188,083 |

MuJoCo は 80 匹で測定範囲が重なり、96 匹以上では GPU が上回りました。`auto` は小さいバッチの起動コストも考慮し、128 匹を目安にします。代理モデルは 4,096 匹で CPU、16,384 匹で GPU が速く、間の 8,192 匹を切り替えの目安にしています。8,192 匹は推定値です。CPU の測定は特に実行時の負荷で変動します。

学習時に端末、`manifest.json` の `throughput`、`metrics.jsonl` に記録する速度は、エンジンごとの `envs.step()` 内の時間から計算します。`observe()` と `act()` は含まれないため、上の表とは測定範囲が異なります。

mujoco の GPU は、最初の周期までに約 7.6 秒（64 匹、カーネルのコンパイルを含む）かかります。コンパイルした結果は `CUDA_CACHE_PATH`（`dev-env/artifacts/microduck-training-cache/cuda`、約 60 MB）に残るので、2 回目からは約 2.8 秒です。PyTorch のメモリの最大は 22 MiB 以下で、mujoco_warp の領域は含みません。mujoco の 8 seed の学習中に `nvidia-smi` を 5 秒ごとに 685 回記録したところ、学習のプロセスが使う GPU のメモリは 126〜258 MiB、GPU 全体の使用量は 4,595〜4,862 MiB（8,192 MiB 中。学習前は約 4,596 MiB）、使用率は中央値 90 %、最大 95 % でした（seed の間の準備の時間を含む平均は 70.6 %。GPU は画面の転送などと共有）。

`--example goal` のサンプル（surrogate で 768 匹、続けて MuJoCo で 384 匹）の学習は次のとおりです。

| 学習 | 学習時間 | env-steps/s | 成功率（64 試行） | 転倒 | 乱れありの成功率 |
|---|---|---|---|---|---|
| mujoco（auto）、seed 43、1、2 を各 1 回 | 226.7〜334.2 s | surrogate 271 万〜358 万（CPU）、MuJoCo 2.59 万〜3.71 万（GPU） | 0.922〜1.000（59〜64 / 64） | 0 | 0.922〜0.969（59〜62 / 64） |

評価は MuJoCo で、全方位の 64 個の目標（半分は 0.6〜1.8 m 先、半分は 0.35〜0.9 m 先）に対して行いました。上の表は [学習の試験記録](../../Research/learning.md) の「Microduck の目標点サンプル（CEM）」にある seed ごとの値（最新の測定）の範囲です。[seed ごとの成績](../../Research/learning.md)と [robotd SIM での到達試験](../../User/Microduck/04-application.md#robotd-sim-で測った値)は利用者向けの手順にあります。世代ごとの時間は、以前の測定（学習時間 228.3〜239.2 s のとき）で、surrogate の 25 世代に 21.6〜25.1 s、MuJoCo の 4 世代に 181.6〜192.0 s でした。最新の測定の世代ごとの時間は記録していません。サンプルの train.py は、候補の計算を `torch.func.vmap` で 1 回にまとめ、小さなモデルを CPU に置いています。

### ばらつき（randomization）

training.json の `randomize`、または `run.randomize(...)`、`run.envs(randomize=...)` で、`observation_noise`、`command_delay`（`envs.act()` の回数）、`response_gain`、`deadband`、`push`、`odometry_scale` を、ダックごとに乱数で変えられます。指定しないときは何も変えません。`odometry_scale` は、robotd SIM の odom が移動量を約 1.1 倍に読むことに合わせて加えました。



## 模倣学習

LeRobot は `./scripts/prepare-assets imitation` で取得できます。外部ソースの取得は `setup-tools` コンテナが行います。ただし、LeRobot 専用の学習コンテナや変換タスクは、このワークスペースの実行構成には入っていません。ROS 2 の MCAP を学習データセットにするときは、機体固有のカメラ同期、座標系、アクションと episode の対応を先に定義し、そのうえで LeRobotDataset に変換してください。
