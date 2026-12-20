# 03　Isaac Sim での学習（Microduck）

既存の歩行モデルを使わずに脚の関節角を直接学習する場合は、[座位から立ち上がって歩く動作を学ぶ](10-direct-joints.md) に進んでください。

Isaac のイメージは、[01 のセットアップ](01-drive.md) の `./dev-env/scripts/run-dev setup` で作成済みです（`--without-isaac` を付けた場合を除く）。MuJoCo の学習イメージとは別のものです。Isaac Sim を使わない場合は、この章を飛ばして [04](04-application.md) に進めます。学習名で確かめるコマンド（verify、evaluate、play、review）は [02 の 7 章](02-mujoco.md#7学習名のまま-sim-で確かめるverifyevaluateplayreview) で説明しているので、この章を読まなくても困りません。

この章には NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されるかどうかを見てください。次のコマンドは、イメージを作り直す場合にだけ実行します。

```bash
./dev-env/scripts/isaac build
```

既存のイメージでの互換レイヤーの準備とカメラの診断は [RTX 描画の確認](../isaac-rtx.md) を参照してください。

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## io.yaml のプロジェクトで PhysX を使う

[02 の目標点サンプル](02-mujoco.md) を Isaac Lab で学習します。作成済みの USD がある場合は最初のコマンドを省けます。学習結果の名前は毎回変えてください。

```bash
ACCEPT_EULA=Y ./dev-env/scripts/isaac import-microduck
duck project new physxgoal --training --example goal
ACCEPT_EULA=Y duck train physxgoal --engine isaac --parallel 64 --device auto
cat workspace/microduck/results/training/physxgoal/manifest.json
```

このサンプルは交差エントロピー法で、速度と頭の向きを決める上位モデルを学習します。軽量な surrogate で探索した後に、PhysX で調整と評価を行います。サンプルの train.py は PhysX の段階でダックを 8 個の候補に等分するので、`--parallel` は 8 の倍数にします（割り切れないと「ダックの数 … を候補の数 8 で割り切れません」と表示して止まります）。`auto` は CUDA が利用可能な場合に PhysX に GPU を使い、少数の surrogate は CPU で計算します。`--device cpu` でも Isaac の起動には NVIDIA GPU が必要です。

- `run.envs()` は USD を複製した並列シーンを使います。物理は 200 Hz、純正 velstand の歩行推論と指令平滑化は 50 Hz、サンプルの上位モデルは 10 Hz です。初期化時は 1 秒間、静止指令で姿勢を整えます。
- シーンは学習と評価で共有します。初回に `parallel`、初回の台数、評価用の 64 のうち最大の台数を確保します。異なる台数に切り替えるときは毎回 `envs.reset()` から始めてください。MuJoCo 学習は別の実験名で起動します。
- `manifest.json` の `throughput.isaac` で物理に使った装置とステップ数を確認できます。`evaluation` の到達率と転倒数は通常条件と乱れありの条件を分けて読みます。PhysX のサーボモデルと真の位置から作るオドメトリには実機との差があります。
- 学習後は [04](04-application.md) で ONNX から C++ アプリを生成し、下記の `duck sim` で同じ PhysX 上で動作を確かめます。

## PPO で目標追従を学習する（Isaac を使う場合）

PPO は強化学習の方法の一つで、試行を繰り返しながら、報酬が増える方向へモデルの重みを少しずつ直していきます。1 反復（iteration）は、ダックを決まった歩数だけ動かして記録を集め、それを使って重みを更新する 1 回分です。`--algorithm ppo` のプロジェクトの既定は MuJoCo（64 並列、50 反復）で、Isaac なしで学習できます（[共通実習　PPO](../ppo.md)）。Isaac Lab で学習するときだけ、`--engine isaac` と `ACCEPT_EULA=Y` を付けます。

```bash
duck project new duckppo --training --algorithm ppo
ACCEPT_EULA=Y duck train duckppo --engine isaac
duck review duckppo
```

目標追従モデルの上位指令を RSL-RL で学習し、歩行は純正 velstand が担当します。1 回の収集は 0.1 秒 × 32 ステップです。評価は前方 0.4〜0.8 m、左右 ±0.25 m の目標に対し、転倒せず 3.2 秒後に距離が 0.25 m 以内なら成功です。この判定だけでは停止や位置の保持を確認できません（[判定の違い](02-mujoco.md#6成功の判定コマンドごとの違い)）。反復数は training.json の `iterations` か `--iterations N` で変えます。RSL-RL 3.0.1 は Isaac のイメージに入っているので、追加の取得はありません。各ファイルの役割は、プロジェクトの README.md にあります。

## 学習名から SIM で検証する

Isaac で学習したモデルも、[02 の 7 章](02-mujoco.md#7学習名のまま-sim-で確かめるverifyevaluateplayreview) と同じコマンドで確かめます。次のコマンドは `physxgoal-app` という推論アプリを自動生成します。

```bash
duck build physxgoal --sim
duck verify physxgoal --sim
ACCEPT_EULA=Y duck evaluate physxgoal --engine isaac
ACCEPT_EULA=Y duck play physxgoal --engine isaac --x 0.8 --y 0
ACCEPT_EULA=Y duck sim physxgoal-app --engine isaac --x 1 --y 0.5 --seconds 45 --until-reached 2 --live
duck review physxgoal
```

- `verify --sim` は PC 用バイナリの推論結果を照合します。物理 SIM は起動しません。`evaluate` と `play` は、コマンドの `--engine`、保存した `sim.engine`、学習時のエンジンの順に選びます。`duck workflow --engine isaac` は学習と評価の両方に Isaac を使います。
- `duck sim APP --engine isaac` は Isaac の USD から立位で開始し、PhysX で関節運動と接地を計算します。歩行ポリシーは velstand です。duck_bridge が速度、頭、口の指令を中継し、姿勢と関節状態を配信します。オドメトリにはシミュレーション上の実位置を使います。robotd のスキル呼び出しには対応していません。
- `--live` で Lichtblick に接続し、終了後は [07](07-review.md) で MCAP を開きます。目標への到達、保持、転倒は MCAP と同じ名前の `.goal.json` で確認できます。`--engine mujoco` を選ぶと robotd SIM だけを起動します。
- 常駐サービス用の SIM は robotd SIM（MuJoCo）です。Isaac で試すときは上記の `duck sim`、`evaluate`、`play` を使ってください。MuJoCo の常駐アプリとして動かすときは `duck deploy physxgoal --sim` で登録し、起動と管理は [05 の 2 章](05-sil.md#2常駐アプリとして-sim-で動かす) の手順で、名前を `physxgoal-app` にして行います。**deploy で `--sim` を省略すると、選んだ実機に配布し、停止状態で登録します。**

---

[次へ　04　学習結果から C++ アプリを作り、SIM で動かす](04-application.md)
