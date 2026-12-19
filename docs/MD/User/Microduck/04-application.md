# 04　学習結果から C++ アプリを作り、SIM で動かす（Microduck）

コマンドはホスト PC の端末かブラウザの KDE の端末で、リポジトリ直下から実行します。

[02](02-mujoco.md) または [03](03-isaac.md) で学習したモデルを、LWRCL の C++ ノード（アプリ）にします。アプリが使うのは duck_bridge のトピックだけです。robotd のソケットや関節を直接触らないので、同じソースを PC 用（x86_64、SIM）と機体用（aarch64）にビルドできます。SIM で試したものを、そのまま機体で動かせる設計です（今の版は実機ではまだ確かめていません）。

```text
アプリ（LWRCL のノード）
  /microduck/odom、/microduck/goal を購読
    → model::forward()（onnx2c が生成した C のコード）
    → /microduck/cmd_vel、/microduck/cmd_head、/microduck/cmd_mouth を配信
duck_bridge
  指令値をそのまま robotd に渡す。指令が 0.3 秒届かないと止める
robotd
  純正の歩行ポリシーで関節を動かす（SIM では MuJoCo）
```

## 1　アプリを作る

以下は 02 の学習名 `mygoal` を使います。03 の Isaac で学習した場合は、`mygoal` を `physxgoal` に読み替えてください。[02 の 7 章](02-mujoco.md#7学習名のまま-sim-で確かめるverifyevaluateplayreview) のコマンド（`duck build 学習名 --sim`、`duck evaluate 学習名` など）で自動生成したアプリ `学習名-app`（`mygoal-app`、`physxgoal-app`）を使う場合は、2 から先の `mygoalapp` をその名前に読み替えます。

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

`duck project export mygoal mygoalapp` も同じ処理です。作成時に別の io.yaml を使うには `--io ファイル` を付けます（`model:` は学習時と同じにします）。作成済みの名前でもう一度実行すると、io.yaml と USER CODE の区画を残して、モデルと自動生成の部分だけが作り直されます。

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

`policy.hpp` は、io.yaml の `timeout_ms` より古い入力しかないとき、推論をやめて速度 0（停止）を 1 回送り、送信をやめます。`timeout_ms` に書かなかった入力は、`default` の時間（学習のひな形は `timeout_ms: {default: 500}`）で、`default` もなければ 500 ms で同じように止まります。Microduck には、古い入力のまま推論を続ける設定はありません。`app.hpp` の区画では、モデルの出力を送る前に書き換えられます。たとえば頭を動かさないなら、区画の中で頭の値を 0 にします。

## 2　ビルドする

```bash
duck project build mygoalapp --sim
duck project build mygoalapp
```

1 行目は PC の SIM 用（x86_64、`simapp_mygoalapp`）、2 行目は機体用（aarch64、LWRCL の Zenoh、`app_mygoalapp`）です。オプションなしが機体用です。どちらも同じソースからビルドします。`duck sim` と `duck project deploy --sim` は SIM 用のビルドを自分で行います。PC 用では、続けて C のモデルの自己試験（`--self-test`）を ctest で実行し、`100% tests passed` と表示されれば成功です（`duck sim` が自分で行うビルドでは、この表示はログファイルに入り、端末には「ビルドしました」だけが出ます。3 章）。機体に配るときも、実行の前に同じ自己試験を行います。

アプリのノードは、`odom` を受信したときにモデルを呼びます。odom は 50 Hz で届くので、io.yaml の `timers:` の周期（100 ms、学習の DT と同じ）より短い間隔の受信は間引き、5 回に 1 回呼びます。odom が周期の 1.5 倍（150 ms）より長く届かない間は、タイマーが呼びます（`timeout_ms` による停止はそのままです）。io.yaml の `model:` に `trigger: timer` と書くと、タイマーだけで呼びます。odom を受信したときに呼ぶと、指令を送る時点の odom がタイマーだけのときより新しくなります。robotd SIM で測った値は [技術資料の「推論の呼び出し」](../../Technical/Microduck/06-microduck-app.md#推論の呼び出し) にあります（1 台の PC で測った目安です）。

## 3　SIM で動かす

```bash
duck sim mygoalapp --x 1.0 --y 0.5 --seconds 45 --live
```

robotd SIM、duck_bridge、アプリを起動し、MCAP に記録します。`--live` は KDE のデスクトップ（ブラウザで開いた [KDE](https://127.0.0.1:6443/)）の中で Lichtblick を開き、動いているところを見せます。KDE を開いていないと画面は出ませんが、記録は続きます。`--no-live` で開かずに記録だけを残せます。Lichtblick の画面がすでに開いているときは、新しく開かずにその画面を使います（画面は 1 つだけ。SIM を起動し直すと自動でつながり直します）。記録は終わった後に [MCAP Navigator](https://127.0.0.1:8081/) で再生できます（[07](07-review.md)）。

**S1 の SIM と同時に動かさないでください。** S1 と Microduck の SIM は、どちらも `/sim` の名前空間を使います。同時に動かすと、記録や Lichtblick に相手のトピック（`/sim/diagnostics` の中の `robomaster_driver` など）が混ざります。`duck sim` は S1 の SIM が動いているのを見つけると警告を表示します（見つけられない場合もあるので、先に S1 の SIM を終えてから実行してください）。

アプリのノード名は `app_アプリ名`（例 `/sim/app_mygoalapp`）です。アプリ名のハイフン `-` は下線 `_` に変わります（`physxgoal-app` なら `app_physxgoal_app`）。アプリのログの行の `[sim.app_mygoalapp]` がこの名前です（名前空間とノード名を `.` でつないだもの。ROS 2 の rclcpp でも同じ形です）。機体では名前空間だけが `/duck_機体ID` に変わり、ノード名は同じになる設計です（実機ではまだ確かめていません）。

| 指定 | 内容 |
|---|---|
| `--x`、`--y` | 目標点 m。io.yaml で `target`（`/microduck/goal`）を選んだアプリだけで使えます。ダックが立ち上がってから、10 Hz で `/microduck/goal` に配信します。距離に上限はありません |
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

判定の 0.25 m は、02 の学習の成功の判定（train.py の `SUCCESS`）と同じ値です。終了時に 0.25 m 以内にいないか、転んだときは、`GOAL REPORT` の `"success"` が `false` になり、`duck sim` は「目標の試験は不合格です」と表示して終了コード 1 で終わります。学習中の判定や `duck evaluate` の判定との違いは [02 の 6 章](02-mujoco.md#6成功の判定コマンドごとの違い) の表にあります。

### 端末に出る表示とログファイル

`duck sim` は、ふだんは次のものだけを端末に出します。

- ビルドの開始と完了（「ビルド: simapp_アプリ名」「ビルドしました」）。自分のコードのコンパイラの警告（`warning:`）とエラーは、その場で出ます
- `duck sim` の日本語の説明の行（実行時間、ノード名、画面を開くかどうか）
- アプリのログ（`[sim.app_アプリ名]` の行。`RCLCPP_INFO` などで出したもの）と、アプリが標準出力に書いた行
- エラー（`ERROR` の行、`Traceback`、日本語の「失敗」「不合格」の表示）と、目標の試験の `GOAL REPORT`
- 最後の結果の行。うまく終わると `SIM OK  duck sim アプリ名: 終わりました。記録（MCAP）: …mcap` と、全部の出力を保存したファイルの場所を出します

```text
ビルド、SIM、記録の細かい出力は /robo-dev-env/workspace/microduck/results/sessions/myapp/sim-20261219-094131-266368.log に保存します（端末に全部出すには --verbose）
ビルド: simapp_myapp（SIM 用 x86_64）
ビルドしました（1 秒）
duck sim myapp: robotd SIM + duck_bridge + simapp_myapp（10 秒）
…
[INFO] [2026-12-19 09:41:35.745] [sim.app_myapp]: 動いています
…
SIM OK  duck sim myapp: 終わりました。記録（MCAP）: /robo-dev-env/workspace/microduck/results/recordings/robotd-sil-…/robotd-sil-…_0.mcap
全部の出力: /robo-dev-env/workspace/microduck/results/sessions/myapp/sim-20261219-094131-266368.log
```

ビルドの細かい行（CMake、ctest）、robotd、MuJoCo、記録（rosbag2）、通信ライブラリ（Zenoh）、docker compose の行と、duck_bridge のいつもの行は、`workspace/microduck/results/sessions/アプリ名/sim-日時.log` にだけ書きます。最初の行にこのファイルの場所が出ます。全部を端末に出すには `--verbose` を付けます（`duck sim myapp --verbose`）。

**失敗したときは、隠さずに表示します。** 終了コードが 0 でないときは、ログファイルの最後の 30 行を端末に出し、「duck sim アプリ名: 失敗しました（終了コード N）」とログファイルの場所を表示します。ビルドに失敗したときは、ビルドの出力を全部出し、最後に「ビルドに失敗しました: workspace/microduck/app/アプリ名/app.hpp の N 行目…」と、直す場所を表示します。SIM が最後まで動いても記録（MCAP）ができなかったときは、成功とはみなさず、「終わりましたが、記録（MCAP）ができませんでした」とログファイルの場所を表示して終了コード 1 で終わります。

### ログファイルにある英語のメッセージ

ログファイル（と `--verbose` の端末）には、robotd や通信ライブラリの英語のメッセージがたくさんあります。次のものは SIM ではふつうに出るもので、直す必要はありません。

| メッセージ（一部） | 出る理由 |
|---|---|
| `intents went stale — the velocity command is zeroed` | アプリが速度指令（io.yaml の `velocity`）を送っていない間（速度を使わないアプリ、起動直後、立ち上がりの途中、試験の終わり、入力が古くて推論を止めたとき）に、robotd が安全のために速度を 0 にした知らせです。1 秒に 1 回出ます。端末には、最初の 1 回の代わりに日本語の「メモ: robotd の「intents went stale …」は…」を 1 回だけ出します |
| `pickup_detector.onnx does not exist` | 持ち上げ検出のモデルは SIM にはありません。SIM では持ち上げ検出を使わないので影響はありません |
| `scheduling priority`、`thread priority`（Zenoh の共有メモリの見張り） | PC では root でないため、通信ライブラリがスレッドの優先度を上げられなかった知らせです。PC の SIM では影響はありません |
| `Scouting delay elapsed before start conditions are met`（Zenoh） | 通信ライブラリが、ほかの参加者を探す待ち時間を過ぎた知らせです。SIM ではふつうに出ます |
| `Subscribed to topic '/sim/…'`、`Recording...`（rosbag2） | 記録を始めた知らせです |
| `Container robot-dev-… Running`、`Created` | SIM のコンテナを起動した知らせです |

次の英語の行は端末にも出ます。

| メッセージ（一部） | 意味とすること |
|---|---|
| `[duck_bridge] rejected microduck/cmd_vel: motion blocked (see status.motion_blocked)` | duck_bridge が動作指令を止めている間（転倒、持ち上げ、無効化など。理由の一覧は生成した node.hpp の `bridge_blocked()` の説明）に届いた速度指令を捨てた知らせです。理由は `/sim/microduck/status` の `motion_blocked`（アプリでは `bridge_blocked()`）で分かります。止める理由がなくなれば、指令はまた通ります |
| `[duck_bridge] watchdog: no cmd_vel for 300 ms, sent zero velocity` | 速度指令が 300 ms 届かなかったので、duck_bridge が安全のために速度 0 を送った知らせです。アプリが速度指令を送るのをやめたとき（試験の終わり、入力が古くて推論を止めたとき）に出ます |
| `Microduck アプリ: 見張り: 10 秒間 spin が進まないので…`（日本語） | アプリの `rclcpp::spin` が 10 秒止まったので、アプリが終了コード 70 で終わった知らせです。コールバックの中で長く待つ処理（`sleep` や重い計算）がないか確かめます |

### ログの時刻

ログファイルの名前（`sim-日時.log`）、記録のフォルダーの名前（`robotd-sil-日時`）、アプリのログの行の時刻は、どれも PC の時刻（日本なら日本時間）です。`duck evaluate` と `duck play` の検証記録の名前には、時差（例 `+0900`）も付きます。robotd と通信ライブラリ（Zenoh）の英語の行の時刻（`2026-12-19T00:38:35Z` のように末尾が `Z`）だけは協定世界時（UTC）です。

## 4　SIM に常駐させる

アプリを仮想機体に常駐させ、目標を配信して動かす手順（`duck project deploy mygoalapp --sim`、`start`、目標の配信、`stop`、`remove`）は、[05 の 2 章](05-sil.md#2常駐アプリとして-sim-で動かす) にまとめてあります。

---

[次へ　05　SIL での動作確認](05-sil.md)　｜　[09　学習アプリを機体に配る](09-robot.md)
