# 04　Isaac Sim での学習（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## PPO の学習と再生

[Isaac Lab での学習、再生、評価と実機用ビルド](../../Technical/Isaac-PPO.md) に、`s1 project new navigation --training --algorithm ppo` から始める手順があります。PPO のプロジェクトの初期設定は GPU、256 並列、50 回更新です。

## 目標点サンプルの CEM 学習

[02](02-project.md) の推論アプリを仮想機体で試すだけなら、既定の MuJoCo のままで進められます。この章では別の実験名を付けて Isaac Sim で学習します。Isaac の起動には NVIDIA GPU が必要です。車体の物理計算（PhysX）と train.py のモデルの計算を行う装置は、初期設定（`device: auto`）では、シミュレーターと並列数から速いほうが選ばれます。Isaac の `auto` は CPU を選びます。目標点の例題では、並列数 4096 で CPU と GPU がほぼ同じ速さでした（「GPU と CPU を選ぶ」）。Linux でも WSL2 でも GPU を使えます。複数の車体を 1 つのシーンに置いて同時に進めるので、並列数（`--parallel`）を増やして学習できます。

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
| MuJoCo（robot-dev-s1-sim） | PyTorch 2.9.1（既定は CPU 版、ビルド時に CUDA 12.8 版を選択可能）、onnx 1.19.1、PyYAML、numpy 1.26.4、mujoco 3.3.7 |

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## 学習するモデル

サンプルが学習するのは、目標との位置の差から、車体の前後と左右の速度を求めるモデルです。サンプルの `train.py` は、まず平面で基礎を学習し、そのあと物理シミュレーションで候補を比べます。Isaac Sim では、PhysX 上で四輪の駆動力と旋回のトルクを加える簡略シャーシ（重力のない剛体 1 個）を使います。自分のモデルでも、MuJoCo のときと同じ train.py がそのまま動き、前後と左右の速度、旋回（`angular.z`）、車輪の角速度（`wheel_rates`）、ジンバルの角速度（`gimbal`）、LED の色（`led_color`）を出力に使えます。ジンバルと LED は、どのシミュレーターでも同じ計算で動きます。カメラ画像は学習に使いません。

Isaac の車体には、平面シミュレーターと同じ壁があります。車体の中心が ±1.75 m（平面シミュレーターの `Simulation.limit`）を越えると、壁の位置に戻されて止まり、指令が消え、`envs.contact` がそのステップだけ `True` になります（以前の版は、`envs.contact` を立てるだけで車体は壁を通り抜けていました）。`envs.step(dt)` の `dt` は、PhysX の刻み 0.05 秒の倍数にします。それ以外の値はエラーになります（以前の版は、近い倍数に丸めて、指定と違う時間を黙って進めていました）。MuJoCo の `dt` は 0.002 秒の倍数、平面シミュレーターは任意です。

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

学習そのものは、初期設定（`device: auto` で CPU、並列数 16）で約 14 秒です（下の「測った時間」）。これに Isaac の起動（約 7 秒）とコンテナの起動が加わります。GPU（`device: gpu`）で測ったときは、起動を含めた全体が 86 秒でした。起動の途中に Isaac Sim の `[Warning]` の行がいくつか表示されますが、最後に次の 2 行が出ていれば成功です。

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

### Isaac の車体での成績と、平面シミュレーターでの成績

02 の `evaluate()` は、学習したシミュレーターの車体 32 台で成績を数えます。`--engine isaac` では Isaac の車体です。Isaac のシーンには、並列数と 64 の大きいほうの台数の車体を置くので、並列数が 16 でも 32 台で試せます。速い平面シミュレーターでも同じ試験をして並べて記録したいときは、mystop-isaac の **train.py** の区画 `evaluate` を、学習の前に次の内容に置き換えます。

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

    result = score(run.envs(run.engine, 32))  # 学習したシミュレーター（ここでは Isaac）の車体 32 台
    result.update({'planar_' + name: value for name, value in score(run.envs('planar', 32)).items()})
    return result
    # USER CODE END evaluate
```

`manifest.json` の `evaluation` に、`planar_` で始まる項目が加わります。`successes` と `planar_successes` がどちらも 32 なら、Isaac の車体でも平面シミュレーターの車体でも、すべての試行で 3 つの条件を満たしています。

### 並列数を増やす

Isaac は、1 つのシーンに並列数ぶんの車体を置き、1 回の物理計算でまとめて進めます。条件を変えて再び学習するときは、結果が重ならないように別の名前でプロジェクトを作成し、同じモデルと学習コードをコピーします。

```bash
s1 project new mystop-isaac-256 --training
cp workspace/s1/training/mystop-isaac/{io.yaml,model.py,train.py} workspace/s1/training/mystop-isaac-256/
ACCEPT_EULA=Y s1 train mystop-isaac-256 --engine isaac --parallel 256
```

毎回この台数にするときは、training.json の `parallel` を書き換えます。

### GPU と CPU を選ぶ

計算に使う装置は、training.json の `device` で決まります。初期設定は `auto` です。

| device | Isaac の物理計算（PhysX） | train.py のモデルの計算（PyTorch） |
|---|---|---|
| auto（初期設定） | CPU | Isaac と MuJoCo では CPU。平面（`--engine planar`）では並列数 16384 以上で CUDA が使えるときに GPU、それ以外は CPU |
| gpu | NVIDIA GPU | `run.torch_device` が GPU を指します。`Model().to(run.torch_device)` と書いたモデルは GPU で計算されます |
| cpu | CPU | CPU |

選んだ装置と理由は、学習の最初に表示されます。

```text
計算に使う装置: cpu（device: auto。isaac で並列数 16 では、測った範囲で CPU のほうが速いので CPU（上限の 4096 台まで CPU のほうが速い））
```

GPU で計算するときは `--device gpu` を付けます。

```bash
s1 project new mystop-isaac-gpu --training
cp workspace/s1/training/mystop-isaac/{io.yaml,model.py,train.py} workspace/s1/training/mystop-isaac-gpu/
ACCEPT_EULA=Y s1 train mystop-isaac-gpu --engine isaac --device gpu
```

毎回 GPU にするときは、training.json の `device` を `"gpu"` に書き換えるか、`s1 config set train.device gpu` を実行します。train.py は変えずにそのまま動きます（`envs` の値は、どの装置でも numpy の配列です）。

`gpu` を選んでいても、GPU が使えない環境では、次の表示が出て自動で CPU に切り替わります。Isaac の物理計算（Kit の起動時の装置）も CPU になります。学習結果の `manifest.json` の `device` には実際に使った装置が、`requested_device` には指定した装置が記録されます。

```text
device: gpu ですが、この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。
```

MuJoCo で学習するとき（`--engine mujoco`。平面シミュレーターも同じ）は、s1-sim コンテナで動きます。このイメージの PyTorch は、既定では CPU 版です。CUDA 12.8 版にするには、`S1_SIM_TORCH=cu128 ./dev-env/scripts/workspace build s1-sim` を実行します。`./dev-env/scripts/workspace` は、NVIDIA GPU を見つけたとき（Linux の `/dev/nvidiactl`、または WSL2 の `/dev/dxg` と `/usr/lib/wsl/lib/libcuda.so.1`）にコンテナへ GPU を渡します。CUDA 版のイメージは約 14.8 GB で、CPU 版（約 4.7 GB）より約 10 GB 大きくなります。この章の例題の大きさ（MuJoCo、Isaac、平面の数千台まで）では CPU のほうが速いので、CUDA 版は既定にしていません。MuJoCo の物理計算は、どちらでも CPU です。CUDA 版が役に立つのは、平面シミュレーターで 16384 台以上を進めるときです（下の「平面シミュレーターで多い台数を進める」）。CPU 版のまま `device: gpu` を指定したときや、auto で GPU のほうが速い並列数のときは、上のコマンドが表示されます。

#### 測った時間

NVIDIA RTX A2000 Laptop GPU（8 GB）と Intel Core i7-14700K で、目標点のサンプル（`--example goal`）を学習したときの、学習の開始から結果の保存までの時間です（Isaac の起動、約 7 秒は含みません）。成績は、どの回も 64 / 64 でした。

| シミュレーター | 並列数 | cpu | gpu |
|---|---:|---:|---:|
| 平面 | 16 | 6.9 秒 | 12.1 秒 |
| 平面 | 256 | 9.6 秒 | 14.8 秒 |
| 平面 | 4096 | 32.6 秒 | 36.8 秒 |
| MuJoCo | 16 | 14.9〜15.3 秒 | 19.2〜19.7 秒 |
| MuJoCo | 64 | 24.0〜24.9 秒 | 29.9〜30.7 秒 |
| MuJoCo | 256 | 64.8 秒 | 69.8〜70.0 秒 |
| Isaac | 16 | 13.6 秒 | 26.9 秒 |
| Isaac | 256 | 16.2 秒 | 31.4 秒 |
| Isaac | 1024 | 27.9 秒 | 40.9 秒 |
| Isaac | 4096 | 60.4 秒 | 64.3 秒 |

02 の例題（mystop）では、Isaac の 16 台で cpu が約 51 秒、gpu が約 75 秒、256 台で約 51 秒と約 74 秒でした（どれも 32 / 32）。

MuJoCo は seed 43、physics_generations 3 で、16 台と 64 台は各 3 回、256 台は各 2 回測りました。物理計算はどちらも CPU です。各回とも通常条件の目標到達は 64 回中 64 回でした。

Isaac では CPU のほうがはっきり速いので、`auto` は CPU を選びます。この S1 の車体は剛体 1 個の軽いモデルで、例題のモデルも重みが 32 個（2 入力 × 8、8 × 2 出力）と小さいので、GPU に送って戻す時間のほうが計算そのものより長くなります。台数が増えると差は縮み、Isaac の 4096 台でほぼ並びます。どの回も、PhysX が CPU に切り替わったことを示すログ（`switching to software`）は出ていません。

#### 平面シミュレーターで多い台数を進める

平面シミュレーター（`--engine planar`、または train.py の `run.envs('planar', N)`）は、全部の車体を 1 回の配列計算で進めるので、台数を大きく増やせます。並列数の上限は、mujoco と isaac が 4096、planar が 1048576 です。次は、目標点のサンプルのモデルで、入力の取得、モデルの計算、出力、物理の 1 ステップにかかった時間です（3 回の中央値）。

| 台数 | cpu（numpy） | gpu（numpy の値） | gpu（`tensors=True`） |
|---:|---:|---:|---:|
| 4,096 | 1.12 ms | 1.19 ms | 1.18 ms |
| 8,192 | 1.96 ms | 1.91 ms | 1.17 ms |
| 16,384 | 3.68 ms | 2.35 ms | 1.20 ms |
| 65,536 | 15.7 ms | 7.0 ms | 2.66 ms |
| 262,144 | 73.9 ms | 30.4 ms | 10.2 ms |
| 1,048,576 | 402 ms | 135 ms | 40.9 ms |

numpy の値のままでも、8192 台で並び、16384 台から GPU のほうが速くなるので、`auto` は planar の 16384 台から GPU を選びます（PyTorch が CUDA 版のとき）。この測定で PyTorch が GPU に割り当てたメモリの最大値は、65,536 台で numpy の値を使うと 24 MiB、`tensors=True` で 35 MiB、1,048,576 台ではそれぞれ 237 MiB、434 MiB でした。CUDA の初期化や画面表示などに必要なメモリは別にかかります。しきい値と上限は `sdk/tools/robot_config.py` の `S1_AUTO_GPU` と `S1_PARALLEL` にだけ書いてあり、`s1 train` と `s1 config` はどちらもそこを読みます。

平面シミュレーターで 65,536 台を進めるには、目標点の学習プロジェクトで `s1 train 学習名 --engine planar --parallel 65536 --device auto` を実行します。最初の「計算に使う装置」で GPU が選ばれたか確認してください。モデルと平面の物理計算が GPU で動いても、サンプルの報酬計算は numpy を使うので CPU で動きます。

この PC で目標点のサンプルを 65,536 台、seed 43 で各 1 回学習したとき、学習時間（`train_seconds`）は `cpu` で 428.9 秒、`auto`（GPU）で 218.2 秒でした。通常と乱れありの評価では、どちらも各 64 回すべてで目標に届きました。

観測と報酬を GPU の上に置いたまま計算するときは、`tensors=True` で環境を作ります。値は `run.torch_device` の上の PyTorch のテンソルになり、numpy への変換と GPU との転送が減ります。

```python
envs = run.envs(tensors=True)       # 値は torch.Tensor（run.torch_device の上）
x = envs.observe()                  # 形 (N, 入力の数) のテンソル
envs.act(model(x))                  # テンソルをそのまま渡せる
```

ただし、この例題の 16 台では、テンソルで書いても速くなりませんでした（目標点のサンプルを書き換えて測った結果、平面の 16 台で cpu 8.6 秒、gpu 32.2 秒。Isaac の 16 台で cpu 16.5 秒、gpu 47.7 秒）。平面シミュレーターの数万台以上では、上の表のとおり numpy の値より 2〜3 倍速くなります。

CPU と GPU では、計算の順序の違いから、結果がわずかに変わります。同じ条件で 200 ステップ進めたときの差は、位置で約 0.0002 m、向きで約 0.0002 rad でした。学習結果の重みも同じにはなりませんが、成績（成功数）は変わりませんでした。

WSL2 では、NVIDIA のドライバーが `libcuda.so.1` だけを提供し、PhysX が開く `libcuda.so` がありません。そのままでは PhysX が GPU を使えず、CPU に切り替わります（ログに `GPU solver pipeline failed, switching to software` と出ます）。この SDK は、Isaac のコンテナを起動するときに `libcuda.so` のリンクを自動で作るので、追加の作業は要りません。

`s1 sim` の仮想機体は、どちらで学習した場合も、既定では MuJoCo で動きます。

---

[次へ　05　C++ 制御コードの編集とビルド](05-application.md)
