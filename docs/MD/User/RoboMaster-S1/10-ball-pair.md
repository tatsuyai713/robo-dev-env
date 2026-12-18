# 10　認識と行動計画を2本のアプリで動かす

S1 のカメラでボールを見つけ、ジンバルで中央に捉え、見かけの大きさに応じて前後・斜めに動き、球の色に合わせて LED を点灯する課題です。認識 CNN と行動計画モデルを順番に学習し、SIM で確認してから、S1 にアプリを2本配布します。最後に Native と Zenoh それぞれで機体内の共有メモリ（SHM）通信を確認します。駆動試験は任意です。

## 1　準備

EX はこの教材のサンプルディレクトリです。端末を開き直したら最初のコード欄を再実行します。開発環境で `s1` が使え、カラー画像対応の S1 がセットアップ済みであることを前提にします。PC と S1 を同じ Wi-Fi に接続します。以降の操作に USB は使いません。

```bash
cd /robo-dev-env
EX=sdk/examples/s1-ball-follow
s1 id
s1 project installed
```

目的の機体 ID かを確認します。別の制御アプリが動作中なら試験を始めず、管理者に確認します。以下では新しい実験名 `duo01` を使います。使ったことがある場合は、全コマンドで別の名前に揃えます。

## 2　どちらか一方の環境で学習する

認識側は背景、物体、球の位置や色を変えた合成カラー画像で学習します。行動計画側は認識側の重みを固定し、画像から得た特徴量とジンバル角を使って、選択した物理 SIM で PPO 学習します。

### MuJoCo

```bash
bash "$EX/sim.sh" train-vision duo01 --engine mujoco
bash "$EX/sim.sh" train-plan duo01 --engine mujoco --parallel 12 --iterations 48
bash "$EX/sim.sh" play duo01 --engine mujoco --parallel 12
```

### Isaac Lab

GPU 環境で NVIDIA の利用条件に同意している場合に実行します。

```bash
export ACCEPT_EULA=Y
bash "$EX/sim.sh" train-vision duo01 --engine isaac
bash "$EX/sim.sh" train-plan duo01 --engine isaac --parallel 36 --iterations 48
bash "$EX/sim.sh" play duo01 --engine isaac --parallel 12
```

### 結果を確認する

```bash
"$EX/run" duo01
```

再生で左右から球に近づくか、見失ったときに停止するかを確認します。変換試験では PyTorch、ONNX、C++ の出力一致を確認します。変換が一致しても、追従に失敗するモデルは駆動に使わないでください。

`workspace/s1/results/ball-follow/duo01/` に認識用の `vision.json`、計画用の `plan.json`、SIM 再生用の `visual.json` が揃います。認識側を再学習したら計画側も学習し直し、新しい実験名で2本を生成します。

## 3　配布と起動の違い

`s1 project new` は PC にソースを作ります。`s1 project deploy` は1本をビルドして Wi-Fi で登録します。登録直後は `inactive disabled` です。ここで2本とも登録されていることを確認します。`s1 project start` は機体にある指定の1本だけを起動します。再ビルドや再転送はありません。

**この手順では対象機体の登録がこの2本だけの場合に all を使います。** all は実験名やバックエンドで絞り込みません。ほかの登録があれば、各操作で all の位置にこの実験の登録名を1つずつ指定します。起動は認識、計画の順、停止・削除は計画、認識の順です。remove は機体上の登録とファイルを削除します。

## 4　Native で2本を実行する

### PC でアプリを生成する

```bash
s1 project new duo01_n_vision --example ball-vision --from duo01 --backend native
s1 project new duo01_n_plan --example ball-plan --from duo01 --backend native
```

### 1本ずつ登録して照合する

```bash
s1 project deploy duo01_n_vision --backend native
s1 project deploy duo01_n_plan --backend native
s1 project installed
s1 project check all
```

2本が停止中で両方の SHA256 が OK なら、認識、計画の順に起動します。

```bash
s1 project start all
s1 project status all
s1 project logs all -n 10
```

両方が active で PID が異なることを確認します。数秒後にログを再取得し、認識側の tx と計画側の `Native-SHM rx` が増えることを確認します。球を左右に動かして seen、速度、LED 色の予測値を見ます。この計画アプリには駆動出力がありません。

### 停止して登録を削除する

駆動を試す場合は削除前に手順6を行います。次の方式に移る前に次を実行します。

```bash
s1 project stop all
s1 project remove all
s1 project installed
```

## 5　Zenoh で2本を実行する

### PC でアプリを生成する

```bash
s1 project new duo01_z_vision --example ball-vision --from duo01 --backend zenoh
s1 project new duo01_z_plan --example ball-plan --from duo01 --backend zenoh
```

### 1本ずつ登録して照合する

```bash
s1 project deploy duo01_z_vision --backend zenoh
s1 project deploy duo01_z_plan --backend zenoh
s1 project installed
s1 project check all
```

2本が停止中で両方の SHA256 が OK なら、認識、計画の順に起動します。

```bash
s1 project start all
s1 project status all
s1 project logs all -n 10
```

両方が active で PID が異なることを確認します。数秒後にログを再取得し、認識側の tx と計画側の `Zenoh-SHM rx` が増えることを確認します。球を左右に動かして seen、速度、LED 色の予測値を見ます。この計画アプリには駆動出力がありません。

### 停止して登録を削除する

駆動を試す場合は削除前に手順6を行います。次の方式に移る前に次を実行します。

```bash
s1 project stop all
s1 project remove all
s1 project installed
```

## 6　任意の駆動試験

実物の球に反応し、隠すと未検出になることを先に確認します。四輪を浮かせて固定し、車輪とジンバルから手や物を離し、他の操縦アプリを終了してすぐに電源を切れるようにします。認識側を動かしたまま、計画側だけを停止します。現在の方式に合う方だけを使います。

### Native

```bash
s1 project stop duo01_n_plan
s1 project new duo01_n_drive --example ball-drive --from duo01 --backend native
s1 project deploy duo01_n_drive --backend native
s1 project check duo01_n_drive
```

次の行で四輪・ジンバル・LED の追従を30秒間実行します。

```bash
s1 project start duo01_n_drive --supervised
```

終了後に駆動版を削除し、予測版を再開します。

```bash
s1 project remove duo01_n_drive
s1 project start duo01_n_plan
```

### Zenoh

```bash
s1 project stop duo01_z_plan
s1 project new duo01_z_drive --example ball-drive --from duo01 --backend zenoh
s1 project deploy duo01_z_drive --backend zenoh
s1 project check duo01_z_drive
```

次の行で四輪・ジンバル・LED の追従を30秒間実行します。

```bash
s1 project start duo01_z_drive --supervised
```

終了後に駆動版を削除し、予測版を再開します。

```bash
s1 project remove duo01_z_drive
s1 project start duo01_z_plan
```

異常時は別端末で `s1 estop stop` を実行し、停止しなければ電源を切ります。再試験時は登録済みなら start から、機体から削除済みで PC にソースが残っている場合は deploy から再開します。

## 受信できないとき

- tx が増えない場合はカラー画像の配信と撮影時刻を確認します。撮影から100 msを超えた特徴量は使用しません。
- tx だけ増える場合は両方の実験名、バックエンド、重みの組合せを確認します。SHM を利用できないサンプルは破棄されます。
- 片方だけ配布された場合は `s1 project installed` を確認し、未登録のアプリだけを配布します。
