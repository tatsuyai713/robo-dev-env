# 04　学習結果から C++ アプリを作り、SIM で動かす（Microduck）

コマンドはホスト PC の端末かブラウザの KDE の端末で、リポジトリ直下から実行します。

[02](02-mujoco.md) で学習したモデルを、LWRCL の C++ ノード（アプリ）にします。アプリが使うのは duck_bridge のトピックだけです。robotd のソケットや関節を直接触らないので、同じソースを PC 用（x86_64、SIM）と機体用（aarch64）にビルドでき、SIM で試したものがそのまま機体で動きます。

```text
アプリ（LWRCL のノード）
  /microduck/odom、/microduck/goal を購読
    → model::forward()（onnx2c が生成した C のコード）
    → /microduck/cmd_vel、/microduck/cmd_head、/microduck/cmd_mouth を配信
duck_bridge
  指令を ±0.4 m/s などに制限して robotd に渡す。指令が 0.3 秒届かないと止める
robotd
  純正の歩行ポリシーで関節を動かす（SIM では MuJoCo）
```

## 1　アプリを作る

```bash
duck project new mygoalapp --from mygoal
```

```text
model.onnx を onnx2c で model.c に変換しました。学習時の PyTorch の出力と一致しています（最大差 1.2e-07）
/robo-dev-env/workspace/microduck/app/mygoalapp
自分のコードを書く場所: /robo-dev-env/workspace/microduck/app/mygoalapp/app.hpp（USER CODE の区画）
SIM: duck sim mygoalapp --x 1.0 --y 0.5
機体: duck project deploy mygoalapp USER@HOST
```

学習結果の manifest.json に記録した SHA-256 と、model.onnx、reference.npz を照合してから変換します。学習後に書き換えられた結果からは作れません。変換した C のコードは、学習時に保存した入力で PyTorch と同じ出力になるかどうかを検査します。

```text
workspace/microduck/app/mygoalapp/
├── io.yaml              学習時の io.yaml の写し。信号のトピック名は変えられます
├── node.hpp             信号の購読と配信、タイマー（自動生成）
├── policy.hpp           受信した値 → x → model::forward() → y → 送信（自動生成）
├── app.hpp              自分の処理を書くファイル（USER CODE 区画）
├── main.cpp             App を作って rclcpp::spin() する（自動生成）
├── model.c、model.hpp   モデルの計算と重み（onnx2c が生成）
├── model_reference.hpp  自己試験で照合する入力と出力
├── CMakeLists.txt       ビルドの設定
└── project.json         種類と、元の学習名の記録
```

`policy.hpp` は、io.yaml の `timeout_ms` より古い入力しかないとき、推論をやめて出力 0（停止）を送ります。`app.hpp` の区画では、モデルの出力を送る前に書き換えられます。たとえば頭を動かさないなら、区画の中で頭の値を 0 にします。

## 2　ビルドする

```bash
duck project build mygoalapp
duck project build mygoalapp --yocto
```

1 行目は PC 用（x86_64、SIM で使う）、2 行目は機体用（aarch64、LWRCL の Zenoh）です。どちらも同じソースからビルドします。PC 用では、続けて C のモデルの自己試験（`--self-test`）を ctest で実行し、`100% tests passed` と表示されれば成功です。機体に配るときも、実行の前に同じ自己試験を行います。

SDK を更新したあとに CMakeLists.txt の古さを知らされた場合は、`duck project migrate mygoalapp --dry-run` で変更を確かめてから、`duck project migrate mygoalapp` で更新します。

## 3　SIM で動かす

```bash
duck sim mygoalapp --x 1.0 --y 0.5 --seconds 45 --live
```

robotd SIM、duck_bridge、アプリを起動し、MCAP に記録します。`--live` は KDE の中で Lichtblick を開き、動いているところを見せます。`--no-live` で開かずに記録だけを残せます。

| 指定 | 内容 |
|---|---|
| `--x`、`--y` | 目標点 m。io.yaml で `target`（`/microduck/goal`）を選んだアプリだけで使えます。ダックが立ち上がってから、10 Hz で `/microduck/goal` に配信します |
| `--seconds` | 実行時間。目標ありは 60 秒、なしは 10 秒が既定です |

robotd SIM では、odom の原点が SIM の原点（ダックの出発点）と同じです。目標点も同じ座標で書きます。目標を指定した実行では、終わりに真値（`/microduck/ground_truth`）で判定した結果を表示し、記録の横に `.goal.json` を保存します。

```text
GOAL REPORT .../robotd-sil-20261217-005412-008189.goal.json {"final_distance": 0.1798100133302464, "reached_seconds": 7.400000000000538, "fallen": false, "success": true}
```

`final_distance` は終了時の目標までの距離 m、`reached_seconds` は初めて 0.25 m 以内に入った時刻（目標の配信を始めてから）、`fallen` は胴体が 0.07 m より下がったかどうかです。

### robotd SIM で測った値

[02](02-mujoco.md) のサンプル（`--example goal`）を、MuJoCo（GPU）で seed を 4 通りに変えて学習し、それぞれのアプリを次の 5 つの目標で動かした結果です（`duck sim アプリ --x X --y Y --seconds 45 --no-live`、出発点は原点で向きは x 方向）。

| 学習（mujoco、GPU） | 目標 (x, y) m | 終了時の距離 m | 0.25 m 以内に入った時刻 s | 転倒 |
|---|---|---|---|---|
| seed 43（既定） | (1.0, 0.5) | 0.180 | 7.4 | なし |
|  | (1.5, −0.5) | 0.176 | 9.4 | なし |
|  | (0.8, 0.8) | 0.176 | 8.0 | なし |
|  | (1.8, 0.0) | 0.214 | 11.2 | なし |
|  | (0.6, −0.3) | 0.131 | 3.5 | なし |
| seed 1 | (1.0, 0.5) | 0.173 | 7.5 | なし |
|  | (1.5, −0.5) | 0.179 | 9.8 | なし |
|  | (0.8, 0.8) | 0.210 | 27.9 | なし |
|  | (1.8, 0.0) | 0.207 | 10.9 | なし |
|  | (0.6, −0.3) | 0.138 | 3.8 | なし |
| seed 2 | (1.0, 0.5) | 0.158 | 6.3 | なし |
|  | (1.5, −0.5) | 0.192 | 8.8 | なし |
|  | (0.8, 0.8) | 0.155 | 6.7 | なし |
|  | (1.8, 0.0) | 0.199 | 10.1 | なし |
|  | (0.6, −0.3) | 0.139 | 3.4 | なし |
| seed 3 | (1.0, 0.5) | 0.161 | 5.8 | なし |
|  | (1.5, −0.5) | 0.165 | 7.7 | なし |
|  | (0.8, 0.8) | 0.159 | 6.2 | なし |
|  | (1.8, 0.0) | 0.199 | 9.0 | なし |
|  | (0.6, −0.3) | 0.122 | 2.9 | なし |

20 回とも、ダックは目標の方へ歩いて 0.25 m 以内（0.12〜0.21 m）に止まり、転びませんでした。seed 1 の (0.8, 0.8) だけは、0.25 m 以内に入るまでに 27.9 s かかりました。

サンプルの model.py は `STOP = 0.05` で、training.json に `"randomize": {"odometry_scale": [1.0, 1.1]}` が入っています。robotd SIM のオドメトリは、歩くと実際の移動より約 1.1 倍長く読みます。モデルは odom で目標に着いたと判断して止まるので、真値では目標の少し手前に止まります。この 2 つを入れる前のサンプル（`STOP = 0.10`、`randomize` なし）を seed 43 で学習したアプリは、同じ 5 つの目標で 0.190〜0.257 m に止まり、(1.5, −0.5) の 0.252 m と (1.8, 0.0) の 0.257 m は 0.25 m を超えました。`randomize` だけを入れた場合も、seed 1 の (1.8, 0.0) が 0.262 m で 0.25 m を超えました。

判定の 0.25 m は、02 の学習の成功の判定（train.py の `SUCCESS`）と同じ値です。終了時に 0.25 m 以内にいないか、転んだときは、`GOAL REPORT` の `"success"` が `false` になり、`duck sim` は「目標の試験は不合格です」と表示して終了コード 1 で終わります。
surrogate だけ（CPU、seed 43）で学習したアプリも、同じ 5 つの目標で 0.120〜0.213 m に止まり、5 つとも成功しました。

## 4　SIM に常駐させる

```bash
duck project deploy mygoalapp --sim
duck project status mygoalapp --sim
duck project stop mygoalapp --sim
```

SIM 用にビルドして、仮想機体の常駐アプリとして登録します。管理の各コマンドは [05](05-sil.md) と同じです。常駐させたアプリに目標を送るには、別のノードから `/sim/microduck/goal`（`geometry_msgs/msg/Point`、odom 座標 m）に配信します。

```bash
ros2 topic pub -r 10 /sim/microduck/goal geometry_msgs/msg/Point "{x: 1.0, y: 0.5, z: 0.0}"
```

この PC で、上の表の seed 43 のアプリを常駐させて上の目標を 40 秒配信したところ、ダックは真値で (0.01, 0.01) から (0.82, 0.44) まで歩いて止まりました（目標まで 0.19 m）。`duck sim` で同じ目標を試したとき（0.180 m）とほぼ同じ位置です。

## 以前の形式のアプリ

以前の SDK で作った学習パッケージ（`control.hpp` を編集する形式）は、これまでどおり次のコマンドでビルドと試験ができます。この形式のアプリは robotd のソケットを直接使うので、機体では duck_bridge を通りません。新しく作るときは、この章の `--from` の形式を使ってください。学習から SIM での確認までの手順は、[05 の「以前の形式の学習パッケージを試す」](05-sil.md#以前の形式の学習パッケージを試す)にあります。

```bash
duck learn build microduck-mujoco-01
duck sim microduck-mujoco-01 --engine mujoco
```

`duck learn train` は `duck train` に変わりました。古いコマンドも動きますが、新しいコマンドを案内します。内部の処理は [API と rclcpp の接続箇所](../../Technical/Environment/17-policy-api.md) にあります。

---

[次へ　05　SIL での動作確認](05-sil.md)　｜　[09　学習アプリを機体に配る](09-robot.md)
