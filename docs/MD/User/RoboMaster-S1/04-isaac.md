# 04　Isaac Sim での学習（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## PPO の学習と再生

[Isaac Lab での学習、再生、評価と実機用ビルド](../ppo.md) に、`s1 project new navigation --training --algorithm ppo` から始める手順があります。PPO のプロジェクトの初期設定（training.json）は MuJoCo、装置 auto、32 並列、50 反復で、Isaac の使用条件に同意しなくても学習できます。Isaac Lab で学習するときは `ACCEPT_EULA=Y s1 train 名前 --engine isaac` のように `--engine isaac` を付けます。

### Isaac Lab の 3D 環境を変更する

`s1 project new navigation --training --algorithm ppo` で作ったフォルダーに `isaac_scene.py` を追加すると、`make_scene(count)` が返す `InteractiveSceneCfg` で学習できます。[プロジェクトの README の固定壁の例](../../../../sdk/policy/s1_app/README-training-ppo.md#ppo-の学習環境に壁を置く) を使って、`ACCEPT_EULA=Y s1 train navigation --engine isaac --parallel 16 --iterations 1` で試してください。適用対象は Isaac Lab の目標点 PPO と学習直後の評価です。ボール認識、通常の SIM、別途実行する評価には自動反映されません。

## 目標点サンプルの CEM 学習

[02](02-project.md) の推論アプリを仮想機体で試すだけなら、既定の MuJoCo のままで進められます。この章では別の実験名を付けて Isaac Sim で学習します。Isaac の起動には NVIDIA GPU が必要です。車体の物理計算（PhysX）と train.py のモデルの計算を行う装置は、初期設定（`device: auto`）では、シミュレーターと並列数から速いほうが選ばれます。Isaac の `auto` は CPU を選びます。目標点の例題では、並列数 4096 で CPU と GPU がほぼ同じ速さで、CPU のほうがわずかに速かったためです。学習の始めに `計算に使う装置: cpu（device: auto。…）` と理由が表示されます。GPU で計算するときは `--device gpu` を付けます（例 `ACCEPT_EULA=Y s1 train 名前 --engine isaac --device gpu`）。Linux でも WSL2 でも GPU を使えます。複数の車体を 1 つのシーンに置いて同時に進めるので、並列数（`--parallel`）を増やして学習できます。

ほかの章と同じく、`s1` のコマンドは KDE の端末か、VS Code の統合ターミナル（開発コンテナ）で実行します。開発コンテナでは `s1` が最初から使えるので、`export PATH` は要りません。

Isaac のイメージは、[01 のセットアップ](01-drive.md) で作成済みです。`--without-isaac` を付けてセットアップした場合は、下の `./dev-env/scripts/isaac build` で作ります。03 の MuJoCo で学習を終えている場合は、この章を飛ばして [05](05-application.md) に進めます。

この章には NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されるかどうかを見てください。次のコマンドは、イメージを作り直す場合にだけ実行します。

```bash
./dev-env/scripts/isaac build
```

既存のイメージでの互換レイヤーの準備とカメラの診断は [RTX 描画の確認](../isaac-rtx.md) を参照してください。

学習に使う Python のパッケージ（PyTorch、onnx、PyYAML、numpy）は、このイメージに入っています。MuJoCo で学習するときのイメージ（`./dev-env/scripts/setup-s1-sim` で作成）にも、同じ役割のパッケージが入っています。どちらも、追加の導入は要りません。

| イメージ | 学習に使う Python のパッケージ |
|---|---|
| Isaac（robot-dev-isaac） | Isaac Sim 付属の PyTorch 2.7.0（CUDA）、onnx 1.23.2、PyYAML、numpy 1.26 |
| MuJoCo（robot-dev-s1-sim） | PyTorch 2.9.1（既定は CPU 版、ビルド時に CUDA 12.8 版を選択可能）、onnx 1.19.1、PyYAML、numpy 1.26.4、mujoco 3.3.7 |

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## 学習するモデル

サンプルが学習するのは、目標との位置の差から、車体の前後と左右の速度を求めるモデルです。サンプルの `train.py` は、まず平面で基礎を学習し、そのあと物理シミュレーションで候補を比べます。Isaac Sim では、PhysX 上で四輪の駆動力と旋回のトルクを加える簡略シャーシ（重力のない剛体 1 個）を使います。自分のモデルでも、MuJoCo のときと同じ train.py がそのまま動き、前後と左右の速度、旋回（`angular.z`）、車輪の角速度（`wheel_rates`）、ジンバルの角速度（`gimbal`）、LED の色（`led_color`）を出力に使えます。ジンバルと LED は、どのシミュレーターでも同じ計算で動きます。カメラ画像は学習に使いません。

Isaac の車体には、平面シミュレーターと同じ壁があります。車体の中心が ±1.75 m（平面シミュレーターの `Simulation.limit`）を越えると、壁の位置に戻されて止まり、指令が消え、`envs.contact` がそのステップだけ `True` になります。`envs.step(dt)` の `dt` は、PhysX の刻み 0.05 秒の倍数にします。それ以外の値はエラーになります。MuJoCo の `dt` は 0.002 秒の倍数、平面シミュレーターは任意です。

## 学習の実行

目標点へ向かうモデルのサンプルから、学習用プロジェクトを作成します。モデルは `model.py`（PyTorch）、報酬は `train.py`、入出力は `io.yaml` にあります。自分のモデルを書く手順は [停止課題の実装例](../../Technical/RoboMaster-S1/13-training.md) を参照してください。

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

学習そのものは、初期設定（`device: auto` で CPU、並列数 16）で約 14 秒です。これに Isaac の起動（約 7 秒）とコンテナの起動が加わります。GPU（`device: gpu`、`--device gpu`）では、テスト環境の PC で起動を含めた全体が約 30 秒（29.8 秒）でした。別の回の測定では 86 秒かかったこともあり、時間は PC と、Isaac の初回の準備（シェーダーなどのキャッシュ）が済んでいるかで変わります。起動の途中に Isaac Sim の `[Warning]` の行がいくつか表示されますが、最後に次の 2 行が出ていれば成功です。

```text
model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 ...）
学習結果: /robo-dev-env/workspace/s1/results/training/s1-isaac-01
```

表示された内容で engine が isaac になっていることを確かめます。`metrics.jsonl` の最後の 3 行は `"engine": "isaac"` で、Isaac の車体で候補を比べた世代です。`evaluation` の `successes` が `episodes` と同じ 64 なら、すべての試行で目標に着いています。保存先に `model.onnx` と `manifest.json` があれば、05 で推論プロジェクトを作成します。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。GPU のメモリが足りなくなった場合は、ほかの SIM を終了してから空きを調べます。学習が途中で失敗した場合は、原因を直してから同じ実験名でもう一度実行できます。

## 保存した目標追従モデルを Isaac で評価・再生する

同じターミナルで次を実行します。標準条件と外乱条件の到達率を確認してから、生成アプリを Isaac で動かします。

```bash
ACCEPT_EULA=Y s1 evaluate "$run" --engine isaac
ACCEPT_EULA=Y s1 play "$run" --engine isaac --live
```

PPO で学習から生成アプリの SIM 実行まで一括で進める場合は、新しい名前で `ACCEPT_EULA=Y s1 workflow navisaac --engine isaac` を実行します。`--dry-run` で各工程に渡すエンジンを確認できます。

## 自分で書いたモデルを Isaac で学習する

[停止課題の実装例](../../Technical/RoboMaster-S1/13-training.md) で書いたモデル（mystop。車輪、ジンバル、LED を動かして 1.5 m 先で止まる）を、Isaac でも学習できます。同じ名前では学習し直せないので、新しい名前のプロジェクトを作り、自分で書いた 3 つのファイルをコピーします。USER CODE の区画ごとコピーされるので、`s1 project generate` は要りません。

```bash
s1 project new mystop-isaac --training
cp workspace/s1/training/mystop/io.yaml workspace/s1/training/mystop/model.py workspace/s1/training/mystop/train.py workspace/s1/training/mystop-isaac/
ACCEPT_EULA=Y s1 train mystop-isaac --engine isaac
```

train.py の `train()` は、まず平面シミュレーターで 300 回学習し、続けて `run.envs()` の物理シミュレーターで仕上げます。`--engine isaac` を付けると、この `run.envs()` が Isaac の車体（並列数ぶん）になります。`envs.reset()`、`envs.observe()`、`envs.act()`、`envs.step()`、`envs.x`、`envs.gimbal_yaw`、`envs.led` などの使い方は変わりません。ジンバルと LED は、Isaac でも平面や MuJoCo と同じ計算（指令された角速度を足していく、指令された色を覚える）で動きます。

`metrics.jsonl` の最後の 3 行は `"engine": "isaac"` で、Isaac の車体での仕上げです。`arrived` が並列数（初期値は 16）と同じなら、Isaac の車体でもすべてゴールに着いています。学習後の手順も同じです。

```bash
s1 project new mystopapp-isaac --from mystop-isaac
ACCEPT_EULA=Y s1 sim mystopapp-isaac --engine isaac --live --seconds 16
```

SIM の仮想機体は、MuJoCo で学習したときと同じように、1.5 m 先で止まり、ジンバルをゴールに向け、LED を緑、青、赤の順に変えます。

並列数と計算装置を調整するときは、[実装例の計測条件と CPU・GPU の選択](../../Technical/RoboMaster-S1/13-training.md) を確認してください。

`s1 sim` の仮想機体は、どちらで学習した場合も、既定では MuJoCo で動きます。

---

[次へ　05　C++ 制御コードの編集とビルド](05-application.md)

[RoboMaster S1 開発ガイド](00-start.md)
