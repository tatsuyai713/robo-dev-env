# 04　Isaac Sim での学習（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[02](02-project.md) の推論アプリを仮想機体で試すだけなら、既定の MuJoCo のままで進められます。この章では別の実験名を付けて Isaac Sim で学習します。Isaac の起動には NVIDIA GPU が必要です。WSL でも動作するように、車体の物理計算には PhysX の CPU 実行を使います。複数の車体を 1 つのシーンに置いて同時に進めるので、並列数（`--parallel`）を増やして学習できます。

ホスト PC の端末でリポジトリ直下を開き、`export PATH="$PWD/sdk:$PATH"` を実行してから進めます。開発コンテナの端末（VS Code のターミナル）からも、同じコマンドをそのまま実行できます（その場合 `export` は要りません）。

Isaac のイメージは、[01 のセットアップ](01-drive.md) で作成済みです。03 の MuJoCo で学習を終えている場合は、この章を飛ばして [05](05-application.md) に進めます。

この章には NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されるかどうかを見てください。次のコマンドは、イメージを作り直す場合にだけ実行します。

```bash
./dev-env/scripts/isaac build
```

学習に使う Python のパッケージ（PyTorch、onnx、PyYAML、numpy）は、このイメージに入っています。MuJoCo で学習するときのイメージ（`./dev-env/scripts/setup-s1-sim` で作成）にも、同じ役割のパッケージが入っています。どちらも、追加の導入は要りません。

| イメージ | 学習に使う Python のパッケージ |
|---|---|
| Isaac（robot-dev-isaac） | Isaac Sim 付属の PyTorch 2.7.0（CUDA）、onnx 1.23.2、PyYAML、numpy 1.26 |
| MuJoCo（robot-dev-s1-sim） | PyTorch 2.9.1（CPU 版）、onnx 1.19.1、PyYAML、numpy 1.26.4、mujoco 3.3.7 |

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## 学習するモデル

サンプルが学習するのは、目標との位置の差から、車体の前後と左右の速度を求めるモデルです。サンプルの `train.py` は、まず平面で基礎を学習し、そのあと物理シミュレーションで候補を比べます。Isaac Sim では、PhysX 上で四輪の駆動力と旋回のトルクを加える簡略シャーシ（重力のない剛体 1 個）を使います。自分のモデルでも、MuJoCo のときと同じ train.py がそのまま動き、前後と左右の速度、旋回（`angular.z`）、車輪の角速度（`wheel_rates`）を出力に使えます。カメラ画像は学習に使いません。

## 学習の実行

目標点へ向かうモデルのサンプルから、学習用プロジェクトを作成します。モデルは `model.py`（PyTorch）、報酬は `train.py`、入出力は `io.yaml` にあります。自分のモデルを書く手順は [02 の手順 4](02-project.md) を参照してください。

```bash
run=s1-isaac-01
s1 project new "$run" --training --example goal
s1 project info "$run"
```

次に学習を実行し、条件と成績を確認します。

```bash
ACCEPT_EULA=Y s1 train "$run" --engine isaac --seed 43
dir=workspace/s1/results/training/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

学習は、Isaac の起動を含めて 1 分ほどで終わります。起動の途中に Isaac Sim の `[Warning]` の行がいくつか表示されますが、最後に次の 2 行が出ていれば成功です。

```text
model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 ...）
学習結果: /robo-dev-env/workspace/s1/results/training/s1-isaac-01
```

表示された内容で engine が isaac になっていることを確かめます。`metrics.jsonl` の最後の 3 行は `"engine": "isaac"` で、Isaac の車体で候補を比べた世代です。`evaluation` の `successes` が `episodes` と同じ 64 なら、すべての試行で目標に着いています。保存先に `model.onnx` と `manifest.json` があれば、05 で推論プロジェクトを作成します。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。GPU のメモリが足りなくなった場合は、ほかの SIM を終了してから空きを調べます。学習が途中で失敗した場合は、原因を直してから同じ実験名でもう一度実行できます。

## 自分で書いたモデルを Isaac で学習する

[02 の手順 4](02-project.md) で書いた旋回のモデル（myturn）を、Isaac でも学習できます。同じ名前では学習し直せないので、新しい名前のプロジェクトを作り、自分で書いた 3 つのファイルをコピーします。USER CODE の区画ごとコピーされるので、`s1 project generate` は要りません。

```bash
s1 project new myturn-isaac --training
cp workspace/s1/training/myturn/io.yaml workspace/s1/training/myturn/model.py workspace/s1/training/myturn/train.py workspace/s1/training/myturn-isaac/
ACCEPT_EULA=Y s1 train myturn-isaac --engine isaac
```

train.py の `train()` は、まず平面シミュレーターで探し、続けて `run.envs()` の物理シミュレーターで仕上げます。`--engine isaac` を付けると、この `run.envs()` が Isaac の車体（並列数ぶん）になります。`envs.reset()`、`envs.observe()`、`envs.act()`、`envs.step()`、`envs.yaw` などの使い方は変わりません。学習後の手順も同じです。

```bash
s1 project new myturnapp-isaac --from myturn-isaac
s1 sim myturnapp-isaac --live
```

SIM の仮想機体は、MuJoCo で学習したときと同じように、左に 90 度回って止まります。

### Isaac の車体での成績も記録する

02 の `evaluate()` は、速い平面シミュレーターで成績を数えています。Isaac の車体でも同じ試験をして記録したいときは、myturn-isaac の **train.py** の区画 `evaluate` を、学習の前に次の内容に置き換えます。`run.envs()` が Isaac の車体です。

```python
    # USER CODE BEGIN evaluate
    rng = np.random.default_rng(20261216)
    envs = run.envs('planar', 32)  # 平面シミュレーターの車体 32 台
    episodes(model, envs, tasks(rng, envs.count))
    errors = np.abs(heading_error(envs))
    result = dict(episodes=envs.count, successes=int((errors < 0.1).sum()), mean_error_rad=float(errors.mean()))
    if run.engine != 'planar':  # 同じ試験を、選んだ物理シミュレーター（ここでは Isaac）の車体でも行う
        envs = run.envs()  # 並列数ぶんの Isaac の車体
        episodes(model, envs, tasks(rng, envs.count))
        errors = np.abs(heading_error(envs))
        result.update(physics_episodes=envs.count, physics_successes=int((errors < 0.1).sum()),
                      physics_mean_error_rad=float(errors.mean()))
    return result
    # USER CODE END evaluate
```

`manifest.json` の `evaluation` に `physics_successes` が加わります。`physics_episodes`（並列数。初期値は 16）と同じなら、Isaac の車体でも、すべての試行で目標の向きに止まれています。

### 並列数を増やす

Isaac は、1 つのシーンに並列数ぶんの車体を置き、1 回の物理計算でまとめて進めます。台数を増やしても時間はあまり延びないので、MuJoCo より大きい並列数が向いています。

```bash
ACCEPT_EULA=Y s1 train myturn-isaac --engine isaac --parallel 256
```

毎回この台数にするときは、training.json の `parallel` を書き換えます。

### 物理計算を GPU で行う

車体の物理計算（PhysX）は、初期設定では CPU で行います。NVIDIA GPU で行うときは `--device gpu` を付けます。Linux でも WSL2 でも使えます。

```bash
ACCEPT_EULA=Y s1 train myturn-isaac --engine isaac --device gpu --parallel 4096
```

毎回 GPU にするときは、training.json の `device` を `"gpu"` に書き換えるか、`s1 config set train.device gpu` を実行します。train.py は変えずにそのまま動きます（`envs` の値は、どちらの場合も numpy の配列です）。学習結果の `manifest.json` の `device` に、使った装置が記録されます。

どちらが速いかは、車体の数で決まります。GPU は 1 ステップの時間が車体の数によらずほぼ一定で、CPU は車体の数に応じて延びます。この S1 の車体は剛体 1 個の軽いモデルなので、並列数の上限（4096）までは CPU のほうが速く、初期設定を CPU にしています。次の表は、16 コアの CPU と NVIDIA RTX PRO 1000（WSL2）での実測です。

| 車体の数 | 物理 200 ステップ（CPU） | 物理 200 ステップ（GPU） | サンプルの学習全体（CPU） | サンプルの学習全体（GPU） |
|---:|---:|---:|---:|---:|
| 16 | — | — | 約 24 秒 | 約 56 秒 |
| 256 | 0.22 秒 | 1.22 秒 | 約 28 秒 | 約 64 秒 |
| 4096 | 0.74 秒 | 1.18 秒 | 約 87 秒 | 約 115 秒 |

学習全体の時間は、サンプル（`--example goal`）のもので、Isaac の起動とシーンの準備を含みます。GPU では、起動とシーンの準備にも CPU より長くかかります（4096 台のシーンの準備は CPU で約 10 秒、GPU で約 22 秒）。計算結果は CPU と GPU で一致します。

WSL2 では、NVIDIA のドライバーが `libcuda.so.1` だけを提供し、PhysX が開く `libcuda.so` がありません。そのままでは PhysX が GPU を使えず、CPU に切り替わります（ログに `GPU solver pipeline failed, switching to software` と出ます）。この SDK は、Isaac のコンテナを起動するときに `libcuda.so` のリンクを自動で作るので、追加の作業は要りません。

`s1 sim` の仮想機体は、どちらで学習した場合も、既定では MuJoCo で動きます。

---

[次へ　05　C++ 制御コードの編集とビルド](05-application.md)
