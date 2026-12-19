# 09　浮上状態での往復試験（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

この章では、[02](02-project.md) と同じようにホストの VS Code から desktop に接続し、統合ターミナルを開いて作業します。第 1～3 節の `s1` は、どのフォルダからでも実行できます。第 4 節の、コマンドで再生と比較を行う部分は、`cd /robo-dev-env` してから同じ端末で実行します（`--open` のウィンドウは KDE の画面に開きます。[08](08-review.md#端末で記録を再生する)）。

この試験では、車体の向きを保ったまま、前進 1.5 m、速度指令ゼロ、後退 1.5 m、速度指令ゼロの順に試します。旋回の指令はゼロです。学習した速度モデルを使う C++ アプリは、SIM では PC 用、実機では Android ARMv7 用に同じソースからビルドします。各環境に一時配置し、実行が終わると今回のアプリを撤去します。

## 1　MuJoCo で学習し、ROS 2 で再現する

下のコマンドは、1 行ずつ実行します。`smooth-01` は組み込みの往復パッケージです。`train` は速度モデルを学習しますが、同じ名前の有効なモデルがあれば、それを再利用します。`sim` はそのモデルで仮想の S1 を動かし、`--live` を付けると Lichtblick を開きます。学習をやり直すときは、先に `s1 project new smooth-02 --training --from smooth-01` で新しい名前を付け、すべてのコマンドでその名前を使ってください。

```bash
s1 train smooth-01
s1 sim smooth-01 --live
```

保存先は `/robo-dev-env/workspace/s1/results/training/smooth-01/` です。学習の進捗は `metrics.jsonl`、学習結果は `model.json`、仮想走行の記録は `sim-日時/` に残ります。

往復の順番と距離は固定です。学習が交差エントロピー法で最適化するのは、巡航速度、加減速それぞれの時間、制動位置の補正、速度曲線の形です。Lichtblick では、`/sim/cmd_vel` の linear.x が正、ゼロ、負、ゼロの順に変わります。

実機がない場合は、第 2 節と第 3 節を飛ばし、第 4 節で SIM の記録だけを開いてください。自作の推論アプリを試したい場合は、[02](02-project.md) の `s1 sim mycontroller --live` の手順を使います。

## 2　Wi-Fi で車輪と IMU を確認する

01 の第 4 節で登録した S1 を使います。USB を外し、SIM が終了してから、KDE で下のコマンドを 1 行ずつ実行します。`wifi-status` で `TLS paired` と表示されたら、次の行に進みます。`lichtblick real` は実機を観測するコマンドで、`--no-record` は記録を保存しない指定、`--seconds 60` は 60 秒間の指定です。この節では、車輪は回りません。

```bash
s1 wifi-status
s1 lichtblick real --no-record --seconds 60
```

Lichtblick の Topics で、対象の機体の `/s1_シリアル番号/sdk/wheels` と `/s1_シリアル番号/imu` の受信件数が増えることを確認します。60 秒経過するか Ctrl+C を押すと観測が終了します。

## 3　実機の車輪を回しながら観測する

第 2 節の観測が終わったら、`s1 id` で対象の S1 を確認します。**コマンドが終了するまで Wi-Fi 接続を維持してください。** `bench` は実機での往復試験、`--raised` は四輪を浮かせたことを自分で確かめたという印です。

**注意｜次のコマンドで実機の車輪が回ります。** 四輪が浮いていて、機体が固定され、周囲に人や物がない場合にだけ実行してください。このコマンドは、地上を走らせるためのものではありません。実行の前に、Wi-Fi 接続とバッテリー残量を確かめ、ほかの操縦アプリを終了させます。

```bash
s1 bench smooth-01 --raised --live
```

一時アプリの転送と起動、走行許可の更新、終了時の撤去には、機体ごとの鍵で認証した Wi-Fi の TLS 接続を使います。計測・映像・音声は、PC が S1 の Zenoh ピアから Wi-Fi で直接受信します。端末には `S1 onboard observation: Wi-Fi / TLS: Wi-Fi` と表示されます。

S1 上の `smooth_roundtrip` は、車輪の回転量から移動距離を求め、学習済みの 5 つの係数と経過時間を使って約 50 ms ごとに速度指令を計算します。`sdk/wheels` の受信から `cmd_vel` の配信、車体への指令まで、すべて機体内で完結します。

PC はアプリの起動と観測・記録を担当し、試験中は約 100 ms ごとに Wi-Fi 経由で走行許可を更新します。走行許可は 400 ms で失効します。更新が間に合わなかった場合は試験を中止し、同じ接続で走行を再開しません。機体の停止とアプリの撤去を確認してください。配信経路は `report.json` の `observation`、許可更新の最大往復時間（ミリ秒）は `max_keep_ms` に残ります。

KDE で、実機の 3D モデルとカメラ映像を確認し、四輪の速度、IMU が更新されていくのを見ます。このサンプルは機体内で起動してから 5 秒後に、車輪の回転量を使った往復走行を始めます。映像の有無にかかわらず車輪が回るので、実行前に固定してください。試験中、LED は 2 秒ごとに緑、青、オレンジ、紫の順で変わります。往復試験で使用する距離は、車輪の回転から求めた仮想の距離です。

速度曲線がゼロに達すると、静止して待つことなく、次の制御周期から後退が始まります。中断するときは Ctrl+C を押します。終了したときは、四輪が止まったことを自分の目でも確かめてください。

## 4　記録を再生する

実験フォルダの `sim-日時/` と `bench-日時/` に、結果の `report.json` と記録の `recording/` が残ります。ブラウザで再生するには、MCAP Navigator で **Refresh → bags → workspace → s1 → results → training → smooth-01 → 試験日時 → recording** を開き、`recording_0.mcap` を選んで ▶ を押します。

次のコマンドで SIM の記録を開きます。先に `cd /robo-dev-env` でリポジトリのフォルダに移ってください（ホスト PC の端末ならリポジトリ直下で、`/robo-dev-env/sdk/observe` を `./sdk/observe` に置き換えます）。最後に完了した SIM の記録を A、実機の記録を B に指定し、`replay` で実機の記録を開いたうえで、`compare` で両者を比べます。

```bash
cd /robo-dev-env
D=workspace/s1/results/training/smooth-01
bag_path() {
  python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["session"])' "$D/$1.json"
}
A="$D/$(bag_path sim)/recording"
/robo-dev-env/sdk/observe replay "$A" --open
```

第 3 節まで実行し、実機の記録もある場合に限り、同じ端末で次を実行します。`sim.json` と `bench.json` は各モードの直近の成功記録を指すので、比較したい試験の日時か確認してください。

```bash
B="$D/$(bag_path bench)/recording"
/robo-dev-env/sdk/observe replay "$B" --open
/robo-dev-env/sdk/observe compare "$A" "$B"
```

- legs の distance_m は、四輪の回転角の平均に半径 0.05 m を掛けて求めた距離です。空転試験では、床の上を移動した距離や滑りは測れません。
- 各区間の `end_s` は走行開始からの経過秒、`error_m` は `distance_m` から 1.5 m を引いた値です。
- success は、実行と記録が完了したことを表します。実機が静止したかどうかや、距離の精度を判定するものではありません。

## 5　滑らかさを評価する

手順 4 と同じ端末で、学習したモデルと基準モデルの値を並べます。

```bash
python3 - "$D/model.json" <<'PYTHON'
import json, sys
with open(sys.argv[1]) as stream:
    model = json.load(stream)
for key in ("baseline", "validation"):
    result = model[key]
    print(key, "end_m", result["end_m"], "jerk_rms", result["actual"]["jerk_rms"])
PYTHON
```

`end_m` は往復後の位置で、絶対値が小さいほど出発点に近くなります。`jerk_rms` は加速度の変化の大きさで、小さいほど滑らかです。この表は MuJoCo の検証値です。実機での車輪の空転や床上の制動距離は評価できません。

[計算方法と学習条件](../../Technical/RoboMaster-S1/14-shuttle.md) ｜ [車輪を浮かせた試験の記録](../../Research/RoboMaster-S1/raised-wheels.md)

[RoboMaster S1 開発ガイド](00-start.md)
