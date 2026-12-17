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

`duck project export mygoal mygoalapp` も同じ処理です（`s1 project export` と同じ）。作成時に別の io.yaml を使うには `--io ファイル` を付けます（`model:` は学習時と同じにします）。作成済みの名前でもう一度実行すると、io.yaml と USER CODE の区画を残して、モデルと自動生成の部分だけが作り直されます。

学習結果の manifest.json に記録した SHA-256 と、model.onnx、reference.npz を照合してから変換します。学習後に書き換えられた結果からは作れません。変換した C のコードは、学習時に保存した入力で PyTorch と同じ出力になるかどうかを検査します。

```text
workspace/microduck/app/mygoalapp/
├── README.md            このフォルダの使い方と制約
├── io.yaml              学習時の io.yaml の写し。信号のトピック名は変えられます
├── node.hpp             信号の購読と配信、タイマー（自動生成）
├── policy.hpp           受信した値 → x → model::forward() → y → 送信（自動生成）
├── app.hpp              自分の処理を書くファイル（USER CODE 区画）
├── main.cpp             App を作って rclcpp::spin() する（自動生成）
├── signals.cmake        選んだ信号のメッセージパッケージ名とモデルのソース名（自動生成）
├── model.c、model.hpp   モデルの計算と重み（onnx2c が生成）
├── model_reference.hpp  自己試験で照合する入力と出力
├── model.json           元の学習、入出力、モデルのファイルの識別値
├── CMakeLists.txt       ビルドの設定
└── project.json         種類と、元の学習名の記録
```

`policy.hpp` は、io.yaml の `timeout_ms` より古い入力しかないとき、推論をやめて速度 0（停止）を 1 回送り、送信をやめます。`timeout_ms` に書かなかった入力は、`default` の時間（学習のひな形は `timeout_ms: {default: 500}`）で、`default` もなければ 500 ms で同じように止まります。Microduck には、古い入力のまま推論を続ける設定はありません（S1 のひな形は `default: 200`。理由は [S1 の 02](../RoboMaster-S1/02-project.md) の「モデルの入出力を決める」）。`app.hpp` の区画では、モデルの出力を送る前に書き換えられます。たとえば頭を動かさないなら、区画の中で頭の値を 0 にします。

## 2　ビルドする

```bash
duck project build mygoalapp --sim
duck project build mygoalapp
```

1 行目は PC の SIM 用（x86_64、`simapp_mygoalapp`）、2 行目は機体用（aarch64、LWRCL の Zenoh、`app_mygoalapp`）です。`s1 project build` と同じく、オプションなしが機体用です（以前の `--yocto` も受け付けますが、オプションなしと同じです）。どちらも同じソースからビルドします。`duck sim` と `duck project deploy --sim` は SIM 用のビルドを自分で行います。PC 用では、続けて C のモデルの自己試験（`--self-test`）を ctest で実行し、`100% tests passed` と表示されれば成功です。機体に配るときも、実行の前に同じ自己試験を行います。

SDK を更新したあとに CMakeLists.txt の古さを知らされた場合は、`duck project migrate mygoalapp --dry-run` で変更を確かめてから、`duck project migrate mygoalapp` で更新します。

アプリのノードは、`odom` を受信したときにモデルを呼びます。odom は 50 Hz で届くので、io.yaml の `timers:` の周期（100 ms、学習の DT と同じ）より短い間隔の受信は間引き、5 回に 1 回呼びます。odom が周期の 1.5 倍（150 ms）より長く届かない間は、タイマーが呼びます（`timeout_ms` による停止はそのままです）。io.yaml の `model:` に `trigger: timer` と書くと、タイマーだけで呼びます。robotd SIM で同じアプリを 10 回ずつ動かすと、指令を送った時点の odom の古さ（中央値）は、タイマーだけの 7.4〜11.3 ms に対して 0.09〜0.47 ms になりました。ただし robotd は届いた指令を次の 20 ms の周期で読むので、odom の元になった周期から指令が歩行に使われるまでは、どちらも 1 周期（中央値 19.8 ms）で変わりません。タイマーだけで呼ぶひな形で作ったアプリは、build と sim のときにメモが出ます。`duck project migrate mygoalapp` で、`USER CODE` の区画を残したまま node.hpp と app.hpp を受信で呼ぶひな形にできます。

## 3　SIM で動かす

```bash
duck sim mygoalapp --x 1.0 --y 0.5 --seconds 45 --live
```

robotd SIM、duck_bridge、アプリを起動し、MCAP に記録します。`--live` は KDE の中で Lichtblick を開き、動いているところを見せます。`--no-live` で開かずに記録だけを残せます。

| 指定 | 内容 |
|---|---|
| `--x`、`--y` | 目標点 m。io.yaml で `target`（`/microduck/goal`）を選んだアプリだけで使えます。ダックが立ち上がってから、10 Hz で `/microduck/goal` に配信します。距離に上限はありません（S1 の `s1 sim` は出発点から 5 cm より遠く 30 cm 以内だけを受け付けます） |
| `--seconds` | 実行時間。目標ありは 60 秒、なしは 10 秒が既定です |
| `--until-reached [HOLD]` | 目標から 0.25 m 以内に HOLD 秒（省略すると 3 秒）続けていたら、`--seconds` を待たずに終えます。判定は真値で行い、`.goal.json` に `ended_early` が入ります。`--x`、`--y` が必要です |

robotd SIM では、odom の原点が SIM の原点（ダックの出発点）と同じです。目標点も同じ座標で書きます。目標を指定した実行では、終わりに真値（`/microduck/ground_truth`）で判定した結果を表示し、記録の横に `.goal.json` を保存します。

```text
GOAL REPORT .../robotd-sil-20261217-081459-188595.goal.json {"final_distance": 0.1643633514906804, "reached_seconds": 8.020000000000625, "fallen": false, "success": true}
```

`final_distance` は終了時の目標までの距離 m、`reached_seconds` は初めて 0.25 m 以内に入った時刻（目標の配信を始めてから）、`fallen` は胴体が 0.07 m より下がったかどうかです。

### robotd SIM で測った値

[02](02-mujoco.md) のサンプル（`--example goal`）で seed 43（既定）と 1 のモデルを学習し、それぞれのアプリを 15 個の目標で試しました。出発点は原点で、正面が x の正方向、左が y の正方向です。各回とも `duck sim アプリ --x X --y Y --seconds 45 --no-live` で実行しました。

**34 回すべてで転倒せず、終了時に目標から 0.25 m 以内にいました。** 表の距離は終了時の真値と目標の差、時間は目標の配信から初めて 0.25 m 以内に入るまでの秒数です。正面の遠い目標 (1.8, 0) と真右の目標 (0, -0.7) は各モデルで 2 回ずつ試し、値を実行順に並べました。

| 目標 (x, y) m | seed 43 距離 m | seed 43 時間 s | seed 1 距離 m | seed 1 時間 s |
|---|---:|---:|---:|---:|
| (1.8, 0) | 0.179、0.191 | 12.90、12.92 | 0.120、0.139 | 13.48、13.34 |
| (0, -0.7) | 0.157、0.148 | 6.94、6.98 | 0.127、0.141 | 26.86、26.76 |
| (1, 0.5) | 0.164 | 8.02 | 0.095 | 8.46 |
| (1.5, -0.5) | 0.151 | 10.88 | 0.127 | 11.36 |
| (0.8, 0.8) | 0.154 | 8.40 | 0.099 | 8.82 |
| (0.6, -0.3) | 0.137 | 3.96 | 0.093 | 3.74 |
| (0.7, 0) | 0.154 | 4.38 | 0.095 | 3.72 |
| (0.5, 0.5) | 0.127 | 4.88 | 0.060 | 5.10 |
| (0, 0.7) | 0.070 | 8.32 | 0.065 | 8.24 |
| (-0.5, 0.5) | 0.076 | 12.58 | 0.066 | 13.04 |
| (-0.7, 0) | 0.087 | 18.26 | 0.083 | 17.56 |
| (-0.5, -0.5) | 0.141 | 9.22 | 0.094 | 20.72 |
| (0.5, -0.5) | 0.135 | 4.40 | 0.094 | 5.40 |
| (-0.3, 0.6) | 0.057 | 10.96 | 0.066 | 10.62 |
| (-1, -0.4) | 0.155 | 15.48 | 0.084 | 22.12 |

真右の目標では、seed 43 は約 7 秒、seed 1 は約 27 秒かかりました。終了時の距離だけでなく、向きを変えて目標まで歩く時間にも差が出ます。

モデルは odom の x と y を学習時の倍率の中間値 1.05 で割ってから、目標までの距離を求めます。robotd SIM では odom が実際の移動より約 1.1 倍長く読むため、特に遠い目標で手前に止まる傾向があります。

判定の 0.25 m は、02 の学習の成功の判定（train.py の `SUCCESS`）と同じ値です。終了時に 0.25 m 以内にいないか、転んだときは、`GOAL REPORT` の `"success"` が `false` になり、`duck sim` は「目標の試験は不合格です」と表示して終了コード 1 で終わります。

## 4　SIM に常駐させる

```bash
duck project deploy mygoalapp --sim
duck project status mygoalapp --sim
```

SIM 用にビルドして、仮想機体の常駐アプリとして登録します。管理の各コマンドは [05](05-sil.md) と同じです。常駐させたアプリに目標を送るには、KDE の端末で次のコマンドを実行し、 `/sim/microduck/goal`（`geometry_msgs/msg/Point`、odom 座標 m）に配信します。

```bash
ros2 topic pub -r 10 /sim/microduck/goal geometry_msgs/msg/Point "{x: 1.0, y: 0.5, z: 0.0}"
```

Ctrl+C で配信を止めると、最後の目標を受け取ってから 500 ms 以上たった時点で、サンプルは次の推論の代わりに停止指令を 1 回送ります。アプリ自体は起動したままです。アプリを停止するには次のコマンドを実行します。

```bash
duck project stop mygoalapp --sim
```

## 以前の形式のアプリ

> **以前の形式**　この節は、以前の SDK で作った学習パッケージだけが対象です。

以前の SDK で作った学習パッケージ（`control.hpp` を編集する形式）は、これまでどおり次のコマンドでビルドと試験ができます。この形式のアプリは robotd のソケットを直接使うので、機体では duck_bridge を通りません。新しく作るときは、この章の `--from` の形式を使ってください。学習から SIM での確認までの手順は、[05 の「以前の形式の学習パッケージを試す」](05-sil.md#以前の形式の学習パッケージを試す)にあります。

```bash
duck learn build microduck-mujoco-01
duck sim microduck-mujoco-01 --engine mujoco
```

`duck learn train` は `duck train` に変わりました。以前の SDK のコマンド（`duck learn …`、`duck new`、`duck build`、`duck sil`、`duck nodes`、`duck deploy`、`duck check`、`duck run`）も既存のプロジェクトのために動きますが、実行すると最初に「メモ: duck build は以前の SDK のコマンドです。今の形式は …」（`duck learn` では「メモ: duck learn … は以前の形式の学習パッケージ用です。今の形式は …」）の 1 行で、今のコマンドを案内します。内部の処理は [API と rclcpp の接続箇所](../../Technical/Environment/17-policy-api.md) にあります。

---

[次へ　05　SIL での動作確認](05-sil.md)　｜　[09　学習アプリを機体に配る](09-robot.md)
