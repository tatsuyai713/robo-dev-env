# 05　SIL での動作確認（Microduck）

ホスト PC の端末か、ブラウザで開いた KDE の端末を使います。実機への接続は不要です。

この章では、[04](04-application.md) で作った推論アプリ `mygoalapp`（`duck project new mygoalapp --from mygoal`）を、実機に送る前に PC の SIM で確かめます。アプリは duck_bridge のトピックだけを使うので、SIM でも機体でも、robotd、duck_bridge、アプリの 3 つが同じ形でつながります。

```text
robotd SIM（MuJoCo、純正の歩行ポリシー）
  ↑↓ JSON-RPC のソケット
duck_bridge（/sim/microduck/odom などを配信、/sim/microduck/cmd_vel などを robotd に渡す）
  ↑↓ ROS 2（LWRCL、Zenoh）
mygoalapp（simapp_mygoalapp）
```

## 1　1 回だけ動かして観測する

```bash
duck sim mygoalapp --x 1.0 --y 0.5 --seconds 45 --live
```

アプリを PC 用にビルドし、C のモデルの自己試験を ctest で行ってから、robotd SIM、duck_bridge、アプリを起動して MCAP に記録します。`--live` は KDE の中で Lichtblick を開きます。開かずに記録だけを残すには `--no-live` を付けます。常駐アプリとしては登録されません。io.yaml から作ったアプリは、`duck config` の `sim.engine` にかかわらず robotd SIM（MuJoCo）で動きます。duck_bridge が robotd につながるためです。

### Lichtblick で確認する順番

1. ダックは座った姿勢から立ち上がります。立ち上がるまで目標は配信されず、`/sim/microduck/cmd_vel` は 0 のままです。
2. 立ち上がると、`duck sim` が `/sim/microduck/goal` に目標を 10 Hz で配信します。アプリは `/sim/microduck/odom` と目標からモデルを計算し、`/sim/microduck/cmd_vel`（前進 0.20〜0.40 m/s と旋回）と `/sim/microduck/cmd_head`（頭のヨー）を 100 ms ごとに送ります。頭が目標の方角を向いているかを見ます。
3. odom で目標の近くに来ると、アプリは速度を 0 にし、`/sim/microduck/cmd_mouth` で口を開けます。
4. 実際の位置は `/sim/microduck/ground_truth` で見ます。odom は歩くと実際より約 1.1 倍長く読むので、odom の位置と真値はずれていきます。

終わると端末に次の行が出ます。判定には odom ではなく真値（ground truth）を使います。

```text
GOAL REPORT .../robotd-sil-20261217-005412-008189.goal.json {"final_distance": 0.1798100133302464, "reached_seconds": 7.400000000000538, "fallen": false, "success": true}
```

`success` が `true` になるのは、終了時に目標から 0.25 m 以内にいて、転んでいないときです。この 0.25 m は、02 の学習の成功の判定（train.py の `SUCCESS`）と同じ値です。`false` のときは、`duck sim` が最後に「目標の試験は不合格です」と表示し、終了コード 1 で終わります。その場合は [04](04-application.md) の測定値と原因を見て、学習をやり直すか、アプリの区画で出力を直してから、もう一度試します。実機への配布は見送ります。

記録は `workspace/microduck/results/recordings/robotd-sil-日時/` に、判定の詳細（軌跡を含む）は同じ場所の `.goal.json` に保存されます。

## 2　常駐アプリとして SIM で動かす

別の `duck sim` が終わってから次を実行します。各行の `--sim` を省くと実機が対象になります（[06](06-deploy.md)）。

```bash
duck project deploy mygoalapp --sim
duck project installed --sim
duck project status mygoalapp --sim
duck project logs mygoalapp --sim --lines 30
duck project check mygoalapp --sim
```

`deploy` は SIM 用にビルドし、仮想機体（常駐用のコンテナ）の常駐アプリとして登録して起動します。duck_bridge も同じ仮想機体で動きます。`installed` で登録一覧、`status` で状態、`logs` で直近のログ、`check` で配置した実行ファイルの SHA-256 を確かめます。

常駐させたアプリには目標がまだ届いていないので、ダックは立ったまま止まっています。KDE の端末から目標を配信すると歩き出します。Ctrl+C で配信を止めても、アプリは最後に受け取った目標へ向かって歩き、着くと止まります。

```bash
ros2 topic pub -r 10 /sim/microduck/goal geometry_msgs/msg/Point "{x: 1.0, y: 0.5, z: 0.0}"
```

動いている間に、別の端末で表示や記録ができます。どちらも Ctrl+C で終わり、アプリと仮想機体は止まりません。

```bash
duck live --sim
duck record --sim --seconds 30
```

止める、再開する、片付けるときは次を使います。最後の常駐アプリを止めると、仮想機体も止まります。

```bash
duck project stop mygoalapp --sim
duck project start mygoalapp --sim
duck project remove mygoalapp --sim
```

[06](06-deploy.md) の起動管理のコマンド（`restart`、`enable`、`disable`）も、末尾に `--sim` を付けて仮想機体に使えます。

## 3　ROS 2 ノードから仮想機体を動かす

仮想機体では duck_bridge が動き、robotd の状態を `/sim/microduck/…` に配信します。速度は `/sim/microduck/cmd_vel` に Twist を送ると robotd に渡ります。実機と同じ C++ のプログラムなので、ここで試した指令はそのまま実機でも通ります。

```bash
duck bridge status --sim
duck bridge logs --sim -n 20
```

| 送る先（/sim/ 以下） | 型 | robotd での動作 |
|---|---|---|
| `microduck/cmd_vel` | geometry_msgs/Twist | 歩行速度。vx ±0.4 m/s、vy ±0.3 m/s、旋回 ±1.0 rad/s に制限 |
| `microduck/cmd_head` | std_msgs/Float64MultiArray | 首と頭の目標 4 値 |
| `microduck/cmd_mouth` | std_msgs/Float32 | 口の開き 0〜1 |
| `microduck/cmd_skill` | std_msgs/String | robotd が持つスキル名。SIM では roulade、kick_left、kick_right |
| `microduck/cmd_enable` | std_msgs/Bool | 有効化と停止 |

`cmd_vel` が 300 ms 届かないと、duck_bridge が速度 0 を 1 回送ります。持ち上げ、転倒、脱力の間は速度を転送しません。状態と止められた理由は `/sim/microduck/status` の JSON で確認できます。SIL では 0.15 m/s 以下の前進指令ではほとんど進まず、0.20 m/s で歩きます。

`duck bridge stop --sim` で止め、`duck bridge start --sim` で再開します。自分で start した duck_bridge は、アプリがなくても仮想機体を動かし続けます。`duck bridge remove --sim` を実行すると、次に仮想機体を起動しても duck_bridge は起動しません。`duck bridge deploy --sim` で元に戻ります。

## 4　モデルを使わない C++ アプリ

学習を使わない場合もここから始められます。duck_bridge のトピックを io.yaml で選んで自分で処理を書くアプリは `duck project new 名前 --bridge` で作ります（`duck project generate 名前` のあと app.hpp に書く。手順は [S1 の 02 の 2 章](../RoboMaster-S1/02-project.md) と同じ）。[クイックスタート](../quickstart.md) の CMake のアプリ（`duck project new myduck`）は、次のように試します。

```bash
duck project new myduck
duck project info myduck
duck sim myduck --live
```

`/robo-dev-env/workspace/microduck/app/myduck/src/behavior.cpp` に処理を書きます。まずは初期状態で試します。標準のアプリは速度指令を送りません。端末のテスト結果（`100% tests passed`）と、終了時の記録先を確認します。ソースの編集後は同じコマンドで再試験できます。コンパイルだけを試すときは `duck project build myduck` です。常駐させる手順は上の 2 と同じで、名前を `myduck` にします。

## 5　SIM を初期化する

SIM の全登録を初期化する場合に限り、次の 1 行目で対象を確認してから 2 行目を実行します。削除してよい場合だけ `Yes` と入力してください。

```bash
duck sim reset --dry-run
duck sim reset
```

消えるのは仮想機体の常駐アプリ、ログ、設定だけです。実機のアプリ、PC 上のソース、学習結果、記録は変更しません。

## 6　機体用の実行ファイルだけを作る

```bash
duck project build mygoalapp --yocto
```

機体用（aarch64、LWRCL の Zenoh）の `app_mygoalapp` を作るだけで、実機への送信は行いません。ソースや学習結果を変えたときは、1 の SIM からやり直してください。実機がなければ [07](07-review.md) へ進みます。

## 以前の形式の学習パッケージを試す

> この節は、以前の SDK の形式の学習パッケージ（前方 16〜30 cm の目標に向かう固定のネットワーク。[03](03-isaac.md) の Isaac Lab での学習もこの形式）だけが対象です。02 と 04 の io.yaml の形式のアプリには、この節のコマンドは使えません。以前の形式のパッケージを実機へ配る方法は、この節の `duck sim` と `duck learn cross` を通したあとの、[06](06-deploy.md) の `duck learn deploy` だけです。

以前の形式のパッケージは、まだない名前で `duck train 名前` を実行すると作られます（`duck project new` は使いません）。

```bash
run=microduck-mujoco-01  # 03 の Isaac Lab で学習した場合は microduck-isaac-01
duck train "$run"
duck sim "$run" --live
```

### この形式で Lichtblick で確認する順番

1. 着座から立ち上がるまでの間は、速度指令がゼロのままになっているかを見ます。
2. 7 秒たつと、その時点の位置から前方 20 cm に目標が設定されます。ここでは `/sim/microduck/sdk/policy` の vx と、`/sim/microduck/base_pose` の位置の変化を見ます。
3. 目標まで残り 5 cm 以内になると、指令はゼロになります。端末で `reached=1` と終了時の `distance` が 0.05 以下であることを確かめ、実際の姿勢も見てください。時間は [SIM 時刻](../config.md) で計測します。姿勢を崩していた場合は、配布を見送ります。

この形式の合格の判定（終了時の誤差 5 cm 以内）は、目標が前方 16〜30 cm と近いこの形式だけのものです。io.yaml の形式のアプリの判定は、上の 1 の 0.25 m です。

### 実機用のバイナリだけを作る

```bash
duck learn cross "$run"
```

純正 OS 用の ARM64 版を作るだけで、実機への送信は行いません。Yocto 用を作る場合は、末尾に `--target yocto` を追加します。ソースや重みを変えたときは、`duck sim "$run"` からやり直してください。

---

実機があれば [06　実機への配布と観測](06-deploy.md)、PC だけなら [07　MCAP の再生と比較](07-review.md) に進みます。
