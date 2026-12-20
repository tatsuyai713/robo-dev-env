# 12　関節 PPO を実機に移す前に確認すること

起立のみ、歩行のみ、起立から歩行までをそれぞれ作る場合は [14　3 種類の関節 PPO](14-motion.md) に進んでください。

立位から 15 関節を制御し、前後・左右・旋回の速度追従と機体用 ONNX の照合を行う場合は [13　全身 PPO](13-locomotion.md) に進みます。

[第 10 章](10-direct-joints.md) の関節 PPO は SIM と実機側で同じ推論コードを使います。**機体側の通常のバスは読み取り専用です。推論の確認だけで、実機を起立・歩行させることはできません。** この章では PC 上で、学習結果と機体側の入出力、角度制限の違いを調べます。機体への接続や書き込みは行いません。

## 1　機体側の経路を確認する

| 経路 | できること | 関節 PPO との違い |
|---|---|---|
| 通常の APP と duck_bridge | 速度などを指令し、関節の実測値と目標値を読む | `microduck/joint_targets` はブリッジが配信する記録用の値です。ここへ送信してもサーボ指令にはなりません。 |
| `duck_nodes policy` と `duck_bus` | センサー標本から機体側で目標角を計算する | SIM と同じ `nodes/policy.py` の `Policy.step` が、39 入力・15 出力の `seated-v1`、61 入力・14 出力、65 入力・15 出力の各形式を処理します。 |
| `duck_bus` と Dynamixel | 実機では通常は読み取り専用。書き込みは Native ローカル IPC で回数を限定したベンチ試験のみ | 初期実測姿勢からの変位が各軸 0.10 rad 以下に制限され、座位からの起立には使えません。 |

実装は `sdk/robot/microduck/` の `bridge/bridge.cpp`、`nodes/nodes.cpp`、`nodes/policy.py`、`joint_io.hpp`、`dynamixel.hpp` で確認できます。通常の [APP の配布](06-deploy.md) で関節 PPO を導入することはできません。

## 2　モデルの入力と出力を照合する

学習結果の `manifest.json` で `example` が `joints`、`algorithm` が `ppo` であることを確認します。過去の結果には観測の先頭に胴体の高さを使った版もあります。**配列の長さだけでは判別できないため、結果と一緒に保存された `model.py` を確認してください。** 以下は `layout` が `seated-v1` の `joint_policy.onnx` の仕様です。

| 入力の添字（0 始まり） | 1 台分の観測値、float32、形状 [1, 39] |
|---|---|
| 0 | 目標前進速度（m/s）× 10 |
| 1〜4 | 胴体の四元数 w, x, y, z |
| 5 | 前傾方向の角速度（rad/s）× 0.1 |
| 6〜8 | `min(tick/40, 1)`、`sin(2π tick/22)`、`cos(2π tick/22)` |
| 9〜23 | 実測関節角から座位の `SIT` を引いた値（rad） |
| 24〜38 | 前回の補正角（rad）。開始時は全軸ゼロ |

20 ms ごとに tick を 0 から進めます。出力は [1, 15] の平滑化済み補正角（rad）です。次回の観測にはこの出力をそのまま使います。目標角を求めるには、純 PPO では `SIT` に補正角を足し、保存されたモデルと同じ上下限でクリップします。`initialization` が `prior` の場合は、共通推論コードが ONNX のメタデータに保存された係数から時刻と姿勢に応じた基準角を計算します。機体側の `home` は座位と異なります。

| 添字 | 順序 | サーボ ID |
|---|---|---|
| 0〜4 | 左股 yaw、roll、pitch、膝、足首 | 20〜24 |
| 5〜9 | 首 pitch、頭 pitch、yaw、roll、口 | 30〜34 |
| 10〜14 | 右股 yaw、roll、pitch、膝、足首 | 10〜14 |

## 3　PC で目標角の変化を調べる

リポジトリ直下で、`NAME` を学習済みプロジェクト名に置き換えます。以下は学習前の `zero.onnx` と最終段階の `joint_policy.onnx` を SIM で実行する例です。

```bash
NAME=firstlegs
./sdk/duck sim "$NAME" --stage zero --seconds 10
./sdk/duck sim "$NAME" --stage walk --seconds 10
```

次の例は学習直後の評価を調べます。長時間の再生結果を調べる場合は `R` に再生時に表示された `workspace/microduck/results/sessions/学習名/joints-日時` を指定します。

```bash
R="workspace/microduck/results/training/$NAME"
python3 - "$R/trajectory.csv" <<'PY'
import csv, math, sys
with open(sys.argv[1]) as f:
    reader = csv.DictReader(f)
    names = reader.fieldnames[-15:]
    rows = [[float(row[k]) for k in names] for row in reader]
if len(rows) < 2 or not all(math.isfinite(v) for row in rows for v in row):
    sys.exit("標本不足または非有限値")
for name, q in zip(names, zip(*rows)):
    step = max(abs(a-b) for a, b in zip(q, q[1:]))
    span = max(q) - min(q)
    print(f"{name:18} 最大変化 {step:.5f} rad  全幅 {span:.5f} rad")
PY
```

連続する目標角の差が 0.025 rad を超える軸や、全幅が 0.20 rad を超える軸があれば、そのままの軌道はベンチ制限に収まりません。全幅は同じ起点から ±0.10 rad 以内に収まるための必要条件です。CSV の末尾 15 列は目標角です。初回の実測角との差、追従誤差、電流はこの表から判定できません。

## 4　実機移行までに必要な検証

1. **推論を照合する。** [第 14 章の手順 6](14-motion.md) に沿って、同じ試行の `samples.jsonl` と `trajectory.csv` を使います。`--shadow --compare` はセンサー標本から順に観測を作り、前回の推論結果を次の入力に戻して、全時刻・全軸の指令を比較します。
2. **入力を照合する。** 保存済みのセンサーログで IMU の取り付け向き、四元数の順序と符号、前傾時の角速度の符号、左右の関節順を照合します。SIM のみで得られる真値に依存するモデルはそのまま使えません。
3. **機体側の判定を模擬する。** 実測角と目標角の両方に `joint_io.hpp` の `validate` を適用します。例えば口の範囲は −5〜30 度で、モデルの対称なクリップ範囲とは異なります。ベンチでは起点との差、前指令との差に加え、現在の実測角との差も各軸 0.08 rad 以下が必要です。初回の前指令は初期実測角です。
4. **異常時を模擬する。** バスは同じセッション・連番・時刻の指令を 20 ms 周期内に 1 回だけ受け付けます。ベンチでは初回書き込みまで 2 秒、開始後は 3 周期がタイムアウトの基準です。古い標本、推論遅延、IMU 未準備、傾き、温度・電圧・電流の異常を模擬し、指令の拒否や停止処理を確認します。

これらは移植前の確認項目です。実機での歩行には、歩行用の制御経路、座位への移行、転倒や通信断に対応する停止処理を別途設計し、機体上で検証する必要があります。ベンチ制限を緩めて歩行させる手順はありません。
