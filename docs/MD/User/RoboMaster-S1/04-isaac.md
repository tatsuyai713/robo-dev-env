# 04　Isaac Sim での学習（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[02](02-project.md) の推論アプリを仮想機体で試すだけなら、既定の MuJoCo のままで進められます。この章では別の実験名を付けて Isaac Sim で学習します。Isaac の起動には NVIDIA GPU が必要です。車体の物理計算（PhysX）と train.py のモデルの計算は、初期設定では NVIDIA GPU で行います。Linux でも WSL2 でも GPU を使えます。CPU で計算したいときは `--device cpu` を付けます。複数の車体を 1 つのシーンに置いて同時に進めるので、並列数（`--parallel`）を増やして学習できます。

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

サンプルが学習するのは、目標との位置の差から、車体の前後と左右の速度を求めるモデルです。サンプルの `train.py` は、まず平面で基礎を学習し、そのあと物理シミュレーションで候補を比べます。Isaac Sim では、PhysX 上で四輪の駆動力と旋回のトルクを加える簡略シャーシ（重力のない剛体 1 個）を使います。自分のモデルでも、MuJoCo のときと同じ train.py がそのまま動き、前後と左右の速度、旋回（`angular.z`）、車輪の角速度（`wheel_rates`）、ジンバルの角速度（`gimbal`）、LED の色（`led_color`）を出力に使えます。ジンバルと LED は、どのシミュレーターでも同じ計算で動きます。カメラ画像は学習に使いません。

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

学習は、Isaac の起動を含めて 1 分半ほどで終わります（初期設定の GPU での実測は 86 秒）。起動の途中に Isaac Sim の `[Warning]` の行がいくつか表示されますが、最後に次の 2 行が出ていれば成功です。

```text
model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 ...）
学習結果: /robo-dev-env/workspace/s1/results/training/s1-isaac-01
```

表示された内容で engine が isaac になっていることを確かめます。`metrics.jsonl` の最後の 3 行は `"engine": "isaac"` で、Isaac の車体で候補を比べた世代です。`evaluation` の `successes` が `episodes` と同じ 64 なら、すべての試行で目標に着いています。保存先に `model.onnx` と `manifest.json` があれば、05 で推論プロジェクトを作成します。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。GPU のメモリが足りなくなった場合は、ほかの SIM を終了してから空きを調べます。学習が途中で失敗した場合は、原因を直してから同じ実験名でもう一度実行できます。

## 自分で書いたモデルを Isaac で学習する

[02 の手順 4](02-project.md) で書いたモデル（mystop。車輪、ジンバル、LED を動かして 1.5 m 先で止まる）を、Isaac でも学習できます。同じ名前では学習し直せないので、新しい名前のプロジェクトを作り、自分で書いた 3 つのファイルをコピーします。USER CODE の区画ごとコピーされるので、`s1 project generate` は要りません。

```bash
s1 project new mystop-isaac --training
cp workspace/s1/training/mystop/io.yaml workspace/s1/training/mystop/model.py workspace/s1/training/mystop/train.py workspace/s1/training/mystop-isaac/
ACCEPT_EULA=Y s1 train mystop-isaac --engine isaac
```

train.py の `train()` は、まず平面シミュレーターで 300 回学習し、続けて `run.envs()` の物理シミュレーターで仕上げます。`--engine isaac` を付けると、この `run.envs()` が Isaac の車体（並列数ぶん）になります。`envs.reset()`、`envs.observe()`、`envs.act()`、`envs.step()`、`envs.x`、`envs.gimbal_yaw`、`envs.led` などの使い方は変わりません。ジンバルと LED は、Isaac でも平面や MuJoCo と同じ計算（指令された角速度を足していく、指令された色を覚える）で動きます。

`metrics.jsonl` の最後の 3 行は `"engine": "isaac"` で、Isaac の車体での仕上げです。`arrived` が並列数（初期値は 16）と同じなら、Isaac の車体でもすべてゴールに着いています。学習後の手順も同じです。

```bash
s1 project new mystopapp-isaac --from mystop-isaac
s1 sim mystopapp-isaac --live --seconds 16
```

SIM の仮想機体は、MuJoCo で学習したときと同じように、1.5 m 先で止まり、ジンバルをゴールに向け、LED を緑、青、赤の順に変えます。

### Isaac の車体での成績も記録する

02 の `evaluate()` は、速い平面シミュレーターで成績を数えています。Isaac の車体でも同じ試験をして記録したいときは、mystop-isaac の **train.py** の区画 `evaluate` を、学習の前に次の内容に置き換えます。`run.envs()` が Isaac の車体です。

```python
    # USER CODE BEGIN evaluate
    rng = np.random.default_rng(20261216)

    def score(envs):
        """envs の車体で 1 回ずつ試して、成功の条件を満たした台数などを返す。"""
        result = rollout(model, envs, tasks(rng, envs.count))
        good = result['arrived'] & (result['light'] < 0.1) & (result['look'] < 0.1)
        return dict(episodes=envs.count, successes=int(good.sum()), arrived=int(result['arrived'].sum()),
                    mean_distance_m=float(result['distance'].mean()), mean_led_error=float(result['light'].mean()),
                    start_led_error=float(result['first']),
                    mean_gimbal_error_rad=float(result['look'].mean()),
                    mean_turn_rad=float(result['turn'].mean()))

    result = score(run.envs('planar', 32))  # 平面シミュレーターの車体 32 台
    if run.engine != 'planar':  # 同じ試験を、選んだ物理シミュレーター（ここでは Isaac）の車体でも行う
        result.update({'physics_' + name: value for name, value in score(run.envs()).items()})
    return result
    # USER CODE END evaluate
```

`manifest.json` の `evaluation` に、`physics_` で始まる項目が加わります。`physics_successes` が `physics_episodes`（並列数。初期値は 16）と同じなら、Isaac の車体でも、すべての試行で 3 つの条件を満たしています。

### 並列数を増やす

Isaac は、1 つのシーンに並列数ぶんの車体を置き、1 回の物理計算でまとめて進めます。台数を増やしても時間はあまり延びないので、MuJoCo より大きい並列数が向いています。

```bash
ACCEPT_EULA=Y s1 train mystop-isaac --engine isaac --parallel 256
```

毎回この台数にするときは、training.json の `parallel` を書き換えます。

### GPU と CPU を選ぶ

計算に使う装置は、training.json の `device` で決まります。初期設定は `gpu` です。

| device | Isaac の物理計算（PhysX） | train.py のモデルの計算（PyTorch） |
|---|---|---|
| gpu（初期設定） | NVIDIA GPU | `run.torch_device` が GPU を指します。`Model().to(run.torch_device)` と書いたモデルは GPU で計算されます |
| cpu | CPU | CPU |

CPU で計算するときは `--device cpu` を付けます。

```bash
ACCEPT_EULA=Y s1 train mystop-isaac --engine isaac --device cpu
```

毎回 CPU にするときは、training.json の `device` を `"cpu"` に書き換えるか、`s1 config set train.device cpu` を実行します。train.py は変えずにそのまま動きます（`envs` の値は、どちらの場合も numpy の配列です）。

`gpu` を選んでいても、GPU が使えない環境では、次の表示が出て自動で CPU に切り替わります。学習結果の `manifest.json` の `device` には、実際に使った装置が記録されます。

```text
device: gpu ですが、この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。
```

MuJoCo で学習するとき（`--engine mujoco`）は、物理計算は常に CPU です。MuJoCo 用のイメージに入っている PyTorch も CPU 版なので、上の表示が出て、モデルの計算も CPU になります。

初期設定を GPU にしているのは、今後、大きなモデルや多い台数で学習することを見込んでいるためです。GPU は、1 回の計算にかかる時間が、モデルの大きさや車体の数によらずほぼ一定です。CPU は、モデルが大きいほど、車体が多いほど時間が延びます。ただし、この S1 の車体は剛体 1 個の軽いモデルで、02 の例題のモデルも重みが約 1,000 個と小さいので、いまの例題では CPU のほうが速く終わります。速さを優先するときは `--device cpu` を付けてください。次の表は、16 コアの CPU と NVIDIA RTX PRO 1000（WSL2）での実測です。

02 の例題（mystop）を Isaac で学習したときの、起動から保存までの時間と成績です。

| 並列数 | device | 学習全体の時間 | 平面での成功数 | Isaac での仕上げで着いた台数 |
|---:|---|---:|---:|---:|
| 16 | gpu | 約 207 秒 | 32 / 32 | 16 / 16 |
| 16 | cpu | 約 82 秒 | 32 / 32 | 16 / 16 |
| 256 | gpu | 約 239 秒 | 32 / 32 | 256 / 256 |
| 256 | cpu | 約 81 秒 | 32 / 32 | 256 / 256 |

どの回も、PhysX が CPU に切り替わったことを示すログ（`switching to software`）は出ていません。GPU のほうが時間がかかるのは、小さなモデルを GPU で計算すると、1 回ごとにデータを GPU へ送って戻す時間のほうが、計算そのものより長くなるためです。この例題では、平面シミュレーターでの 300 回の学習がその大半を占めます。

物理計算だけの時間は次のとおりです（車体を 200 ステップ進める時間。入出力を numpy の配列に直す時間を含みます）。

| 車体の数 | 物理 200 ステップ（CPU） | 物理 200 ステップ（GPU） | シーンの準備（CPU / GPU） |
|---:|---:|---:|---:|
| 16 | 0.22 秒 | 1.36 秒 | 0.2 / 0.5 秒 |
| 256 | 0.28 秒 | 1.36 秒 | 0.6 / 1.6 秒 |
| 1024 | 0.51 秒 | 1.49 秒 | 3.3 / 7.2 秒 |
| 4096 | 1.26 秒 | 1.48 秒 | 14 / 25 秒 |

GPU は車体の数が増えても時間がほぼ変わらず、CPU は車体の数に応じて延びます。並列数の上限（4096）までは CPU のほうが速く、その先で GPU が逆転します。

CPU と GPU では、計算の順序の違いから、結果がわずかに変わります。同じ条件で 200 ステップ進めたときの差は、位置で約 0.0002 m、向きで約 0.0002 rad でした。学習結果の重みも同じにはなりませんが、成績（成功数）は変わりませんでした。

WSL2 では、NVIDIA のドライバーが `libcuda.so.1` だけを提供し、PhysX が開く `libcuda.so` がありません。そのままでは PhysX が GPU を使えず、CPU に切り替わります（ログに `GPU solver pipeline failed, switching to software` と出ます）。この SDK は、Isaac のコンテナを起動するときに `libcuda.so` のリンクを自動で作るので、追加の作業は要りません。

`s1 sim` の仮想機体は、どちらで学習した場合も、既定では MuJoCo で動きます。

---

[次へ　05　C++ 制御コードの編集とビルド](05-application.md)
