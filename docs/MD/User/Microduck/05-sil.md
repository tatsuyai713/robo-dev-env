# 05　SIL での動作確認（Microduck）

ホスト PC の端末か、ブラウザで開いた KDE の端末を使います。実機への接続は不要です。

この章では、[04](04-application.md) で作った推論アプリ `mygoalapp`（`duck project new mygoalapp --from mygoal`）を、実機に送る前に PC の SIM で確かめます。アプリは duck_bridge のトピックだけを使うので、SIM でも機体でも、robotd、duck_bridge、アプリの 3 つが同じ形でつながります。学習を使わず、io.yaml で選んだ信号に自分で処理を書くアプリ（`duck project new 名前`）の作り方は、4 章にあります。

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

記録は `workspace/microduck/results/recordings/robotd-sil-日時/` に、判定の詳細（軌跡を含む）は同じ場所の `.goal.json` に保存されます。記録には `/sim` の下の全部のトピックが入ります。アプリが自分で作ったトピック（`/sim/local/…` など）と、io.yaml の右側で名前を変えたトピックも入ります（S1 の SIM のカメラ画像だけは入れません）。日時は PC の時刻です。

目標点 `--x`、`--y` の距離に上限はありません。試験中に一度も転倒せず、終了時に目標から 0.25 m 以内なら合格です（学習中の判定や `duck evaluate` との違いは [02 の 6 章](02-mujoco.md#6成功の判定コマンドごとの違い)）。

実行中に出る英語の robotd のメッセージ（`intents went stale` など）の多くはふつうに出るものです。見分け方は [04 の「ログファイルにある英語のメッセージ」](04-application.md#ログファイルにある英語のメッセージ) にあります。S1 の SIM と同時に動かすと記録が混ざるので、S1 の SIM は先に終えておきます。

Ctrl+C で途中で止めると、`duck sim` は「中断しました」と表示し、SIM のコンテナを止めます。そこまでの記録（MCAP）は残り、その場所も表示します。終了コードは 130 です。

## 2　常駐アプリとして SIM で動かす

別の `duck sim` が終わってから次を実行します。各行の `--sim` を省くと実機が対象になります（[06](06-deploy.md)）。

```bash
duck project deploy mygoalapp --sim
duck project start mygoalapp --sim
duck project installed --sim
duck project status mygoalapp --sim
duck project logs mygoalapp --sim --lines 30
duck project check mygoalapp --sim
```

`deploy` は SIM 用にビルドし、仮想機体（常駐用のコンテナ）の常駐アプリとして停止状態で登録します。start で起動します。duck_bridge も同じ仮想機体で動きます。`installed` で登録一覧、`status` で状態、`logs` で直近のログ、`check` で配置した実行ファイルの SHA-256 を確かめます。アプリがまだ何も出力していないときは、`logs` は「ログはまだありません」と 1 行だけ表示します。

動いている SIM のトピックは、`duck topic list --sim`、`duck topic echo /sim/microduck/odom --sim`、`duck node list --sim` で見られます。`--sim` を付けないと、Wi-Fi 上の機体を探します（機体がなければ何も表示されません）。

常駐させたアプリには目標がまだ届いていないので、ダックは立ったまま止まっています。KDE の端末から目標を配信すると歩き出します。Ctrl+C で配信を止めると、最後の目標を受け取ってから 500 ms 以上たった時点で、サンプルは次の推論の代わりに停止指令を 1 回送ります。アプリ自体は起動したままです。

```bash
ros2 topic pub -r 10 /sim/microduck/goal geometry_msgs/msg/Point "{x: 1.0, y: 0.5, z: 0.0}"
```

動いている間に、別の端末で表示や記録ができます。どちらも Ctrl+C で終わり、アプリと仮想機体は止まりません。

```bash
duck live --sim
duck record --sim --seconds 30
```

`duck record --sim` も、`/sim` の下の全部のトピック（アプリが自分で作ったものを含む）を記録します。

### サービスとパラメーター

アプリが `create_service` で作ったサービスは、KDE の端末から呼べます。

```bash
ros2 service list -t | grep /sim/
ros2 service call /sim/local/reset std_srvs/srv/Trigger
```

`duck live --sim`、`duck sim --live` などが開く Lichtblick の画面（題名が `wss://gateway:8080/live – Lichtblick` のウィンドウ）は 1 つだけ使います。開いているときは新しく開かずに、その画面を前面に出します。この画面はデスクトップ共通の中継につながっていて、SIM を起動し直すと自動でつながり直します。閉じるときはウィンドウの × で閉じます。Microduck の画面にはカメラの表示はありません（SIM の配信にカメラのトピックがないため）。

止める、再開する、片付けるときは次を使います。最後の常駐アプリを止めると、仮想機体も止まります。

```bash
duck project stop mygoalapp --sim
duck project start mygoalapp --sim
duck project remove mygoalapp --sim
```

[06](06-deploy.md) の起動管理のコマンド（`restart`、`enable`、`disable`）も、末尾に `--sim` を付けて仮想機体に使えます。

## 3　ROS 2 ノードから仮想機体を動かす

仮想機体では duck_bridge が動き、robotd の状態を `/sim/microduck/…` に配信します。速度は `/sim/microduck/cmd_vel` に Twist を送ると robotd に渡ります。duck_bridge は実機と同じ C++ のプログラムですが、指令を受け付ける相手が違います。仮想機体では PC のノードからの指令も通りますが、実機の既定では機体の上のプロセスからの指令だけを受け付け、PC のノードからの指令は捨てられます。実機では、ノードをアプリとして機体に配布してください（[06 の「指令を受け付ける相手」](06-deploy.md#指令を受け付ける相手)）。

```bash
duck bridge status --sim
duck bridge logs --sim -n 20
```

| 送る先（/sim/ 以下） | 型 | robotd での動作 |
|---|---|---|
| `microduck/cmd_vel` | geometry_msgs/Twist | 歩行速度。適用範囲は robotd が管理 |
| `microduck/cmd_head` | std_msgs/Float64MultiArray | 首と頭の目標 4 値 |
| `microduck/cmd_mouth` | std_msgs/Float32 | 口の開き 0〜1 |
| `microduck/cmd_skill` | std_msgs/String | robotd が持つスキル名。SIM では roulade、kick_left、kick_right |
| `microduck/cmd_enable` | std_msgs/Bool | 有効化と停止 |

`cmd_vel` が 300 ms 届かないと、duck_bridge が速度 0 を 1 回送ります。持ち上げ、転倒、脱力の間は速度を転送しません。状態と止められた理由は `/sim/microduck/status` の JSON で確認できます。SIL では 0.15 m/s 以下の前進指令ではほとんど進まず、0.20 m/s で歩きます。

`duck bridge stop --sim` で止め、`duck bridge start --sim` で再開します。自分で start した duck_bridge は、アプリがなくても仮想機体を動かし続けます。`duck bridge remove --sim` を実行すると、次に仮想機体を起動しても duck_bridge は起動しません。`duck bridge deploy --sim` で元に戻ります。

## 4　モデルを使わない C++ アプリを作る

学習を使わずに、duck_bridge のトピックを io.yaml で選び、自分で処理を書くアプリです。手順は次の 4 つで、この節に全部書いてあります。

1. `duck project new myduck` でひな形を作る
2. io.yaml で使う信号の行の `# ` を外す
3. `duck project generate myduck` でコードを生成する
4. app.hpp の USER CODE 区画に自分のコードを書き、`duck sim myduck` で試す

[クイックスタート](../quickstart.md) で作った `myduck` も、この種類のアプリです。

### ひな形を作る

```bash
duck project new myduck
```

```text
/robo-dev-env/workspace/microduck/app/myduck
1. /robo-dev-env/workspace/microduck/app/myduck/io.yaml で使う信号を選ぶ
2. duck project generate myduck  （app.hpp のひな形と通信のコードができます）
3. app.hpp に自分のコードを書いて duck sim myduck
```

`myduck` は自分で決めた名前です。すでに作成済みなら、`duck project list` と `duck project info myduck` で確認して再開します。作成済みの名前でもう一度実行すると、io.yaml と自分のコード（USER CODE の区画）を残して、自動生成の部分だけが作り直されます。この時点でできるのは次のファイルで、C++ のコードはまだありません。

```text
/robo-dev-env/workspace/microduck/app/myduck/
├── README.md        このフォルダの使い方と制約
├── io.yaml          使う信号の選択（全部コメントになっている）
├── CMakeLists.txt   ビルドの設定
└── project.json     種類の記録
```

`duck project list` は、名前と種類を 1 行ずつ表示します。このアプリは `myduck app`、学習用プロジェクトは `training`、学習結果から作ったアプリは `inference` です。

### 使う信号を選ぶ

**workspace → microduck → app → myduck → io.yaml** を開きます。duck_bridge のトピックが 1 行ずつコメントになっているので、使う行の先頭の `# ` を外します。字下げの空白 2 個は残してください。ここでは、オドメトリを受け取る `odom` と、口の開きを送る `mouth` を選びます。

```yaml
inputs:
  odom: /microduck/odom  # nav_msgs/msg/Odometry  robotd のオドメトリ (duck_bridge)
outputs:
  mouth: /microduck/cmd_mouth  # std_msgs/msg/Float32  口の開き 0..1 (duck_bridge)
```

字下げを忘れて `odom:` を行の先頭から書くと、`duck project generate` が「odom は信号名ですが、字下げがありません」と表示し、正しい形を示します。信号の一覧と書き方は [信号の選択](../signals.md) にあります。歩かせる指令には `velocity`、duck_bridge の状態には `robot_status` を使います（似た名前の `sdk_velocity` と `status` は使いません）。名前空間（SIM の `/sim`、機体の `/duck_機体ID`）は自動で付くので、io.yaml には書きません。

同じファイルの `timers:` で、周期ごとに呼ばれる関数を決めます。1 行が 1 つのタイマーで、「関数名: 周期 ms」と書きます。最初は、`App::control()` を 50 ms ごとに呼ぶ 1 行が入っています。学習用プロジェクトのひな形だけは、学習の `DT`（0.1 s）に合わせて `control: 100` です。

```yaml
timers:
  control: 50
```

周期を変えるときは数値を書き換えます。行を増やすと、タイマーが増えます。たとえば `slow: 1000` の行を足すと、1 秒ごとに呼ばれる `App::slow()` ができます。速度を送るタイマーは、duck_bridge の見張り（300 ms）より十分短くしてください。この手順では、そのまま進めます。

### コードを生成する

```bash
duck project generate myduck
```

```text
更新: node.hpp signals.cmake main.cpp app.hpp
USER CODE BEGIN から USER CODE END までの間（自分のコード）は、そのまま残しています。
  タイマー control()  50 ms ごと
```

```text
├── node.hpp         アプリのノード（クラス App）。選んだ信号の購読と配信、timers のタイマー。区画 includes、init、members
├── app.hpp          タイマーから呼ばれる App::control()。自分の処理を書くファイル。区画 includes、control
├── main.cpp         全体が自動生成。App を作って rclcpp::spin() する
└── signals.cmake    全体が自動生成。選んだ信号のメッセージパッケージ名
```

アプリは `rclcpp::Node` を継承したクラス `App` 1 つです。node.hpp を開くと、`create_subscription`、`create_publisher`、`create_wall_timer` がそのまま並んでいます。`create_wall_timer` は io.yaml の `timers:` の行ごとに 1 つ作られ、書いた周期（ここでは 50 ms）ごとに、同じ名前の関数（ここでは `App::control()`）を呼びます。関数の中身は、app.hpp の同じ名前の USER CODE 区画に書きます。あとで io.yaml を変えたときは、もう一度 `duck project generate myduck` を実行します。USER CODE 区画の中に書いた自分のコードは残ります。

Microduck の node.hpp は、選んだ信号のほかに duck_bridge の状態（`microduck/status`）をいつも購読します。duck_bridge が動作の指令を止めている間（持ち上げ、転倒、脱力など）は、`bridge_blocked()` がその理由（`picked_up`、`fallen`、`hold_off` など）を返します。止めていなければ空の文字列です。

### 自分のコードを書く

**app.hpp** を開きます。先頭に、選んだ信号と型、使い方がコメントで入っています。`App::control()` の `USER CODE BEGIN control` から `USER CODE END control` までの間に、次のように書いて、Ctrl+S で保存します。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    if (!odom) return;                     // odom をまだ受信していない
    std_msgs::msg::Float32 msg;
    msg.data = 0.5f;                       // 口を半分開ける
    mouth->publish(msg);
    // USER CODE END control
}
```

周期をまたいで覚えておく変数は node.hpp の区画 `members` に、追加の `#include` は区画 `includes` に書きます。

io.yaml で選んだ信号の名前が、そのまま `App` のメンバーになります。入力は受信した最新のメッセージ（未受信なら `nullptr`）で、`odom_age_ms()` で最後に受信してからの時間が分かります。出力は `publish()` を呼んだときだけ送信されます。使える API と制約は、作成したフォルダの README.md にもあります。

### 実機を使わず SIM で試す

```bash
duck sim myduck --live
```

アプリを PC 用（x86_64、`simapp_myduck`）にビルドし、選択した SIM（既定は robotd SIM の MuJoCo。Isaac の手順は [03](03-isaac.md)）、duck_bridge、アプリを起動して MCAP に記録します。アプリを 10 秒（`--seconds` で変更）動かしたところで `duck` コマンドが止めます。時間を決めるのは `duck` コマンドで、アプリのコードに時間の制限は入っていません。目標（`--x`、`--y`）は、io.yaml で `target` を選んだアプリだけで使えます。この例のように目標のないアプリでは、成否の判定はせず、記録だけを残します。

記録は `workspace/microduck/results/recordings/robotd-sil-日時/` にでき、終了時に端末に表示されます。MCAP Navigator で開き、`/sim/microduck/cmd_mouth` に 0.5 が並んでいることを確かめます。io.yaml を編集せず、`duck project generate` もしないで `duck sim myduck` を実行すると、「node.hpp がまだありません」と表示されて止まります。

io.yaml から作ったアプリは、`duck config` の `sim.engine` にかかわらず robotd SIM（MuJoCo）で動きます。duck_bridge が robotd につながるためです。

### 歩かせる

io.yaml の `outputs:` で `velocity`（`/microduck/cmd_vel`）も選び、`duck project generate myduck` を実行してから、区画 `control` を次のように書き換えます。odom で 0.5 m 進むまで、前へ 0.25 m/s で歩きます。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    geometry_msgs::msg::Twist msg;                       // 速度 0 から始める
    if (odom && odom_age_ms() < 200 && bridge_blocked().empty()
        && odom->pose.pose.position.x < 0.5) {
        msg.linear.x = 0.25;                             // 前へ 0.25 m/s
    }
    velocity->publish(msg);                              // 毎周期送る
    // USER CODE END control
}
```

```bash
duck sim myduck --seconds 30 --live
```

速度を送るときの決まりは次のとおりです。

- duck_bridge は速度をそのまま robotd に渡します。純正の歩行ポリシーは、前進の指令がおよそ 0.17 m/s 未満だと歩き出しません。
- 速度は毎周期送ります。`microduck/cmd_vel` が 300 ms 届かないと、duck_bridge が速度 0 を 1 回送ります。
- 持ち上げ、転倒、脱力の間、duck_bridge は速度を転送しません。止まったあとは、原因が消えてから 2 秒待ち、そのあと次のどちらかで再開します。速度 0 を 1 回受け取ったとき、または 300 ms 以上何も送られなかったあとに新しく速度を受け取ったときです。同じ速度を送り続けるだけでは再開しません。上の例は `bridge_blocked()` が空でない間は速度 0 を送るので、自動で再開できます。
- robotd SIM のオドメトリは、歩くと実際より約 1.1 倍長く読みます。実際の位置は `/sim/microduck/ground_truth` で見ます。

### 実機用の実行ファイルを作る

```bash
duck project build myduck
```

機体用（aarch64、LWRCL の Zenoh）の `app_myduck` を作ります（`dev-env/artifacts/bin/lwrcl/zenoh/app_myduck`）。端末には `duck sim` と同じように、日本語の行とコンパイラの警告とエラーだけが出ます。ビルドの出力の全部は `workspace/microduck/results/sessions/myduck/build-日時.log` に保存します（全部を端末に出すには `--verbose`）。ここまでの操作では、機体には何も書き込まれません。`duck project build myduck --sim` は PC の SIM 用（`simapp_myduck`）のコンパイルと自己試験だけを行います。オプションなしが機体用です。ソースファイルを増やしたときは、CMakeLists.txt の `add_executable` の行の最後にファイル名を書き足します。

### 常駐させる、機体で動かす

SIM に常駐させる手順は、上の 2 と同じです（名前を `myduck` にします）。機体では、アプリは duck_bridge と一緒に systemd のユーザーサービスとして常駐します。手順は [06](06-deploy.md) にあります。

```bash
duck project deploy myduck --sim
duck project start myduck --sim
duck project deploy myduck user@robot-host
duck project start myduck user@robot-host
```

機体で一度だけ試すときは、`duck project deploy myduck user@robot-host` → `duck project start myduck user@robot-host` → `duck record user@robot-host` → `duck project remove myduck user@robot-host` の順に使います。

## 5　SIM を初期化する

記録付きの単発試験（`duck sim`）は先に終了してください。次のコマンドは削除対象の一覧だけを表示します。常駐プロセスも停止しません。

```bash
duck sim reset --dry-run
```

**注意**　次の操作は全 Microduck プロジェクトが対象です。残したい SIM の録画や試験結果は表示されたフォルダーの外にコピーしてください。

```bash
duck sim reset
```

一覧を確認し、削除する場合だけ `Yes` と入力します。Enter だけなら中止します。全常駐アプリと仮想機体が停止し、次のものが削除されます。

| 削除するもの | 場所 |
|---|---|
| SIM の登録、配置した実行ファイル、ログ | `dev-env/artifacts/duck-sim-services` |
| SIM 用のビルド（実行ファイルと専用ビルドキャッシュ） | `dev-env/artifacts/bin/yocto/x86_64/simapp_*` と、その CMake のビルドフォルダー |
| SIM の録画 | `workspace/microduck/results/recordings/` の `robotd-sil-*`、`mujoco-sil-*`、`isaac-sil-*` と、その `.goal.json` |
| SIM の試験結果とログ | `workspace/microduck/results/training/*/` と `results/sessions/*/` の `sim-日時`、`sil-日時`、`sim.json`、`sil.json`。`duck sim` のログ `results/sessions/名前/sim-日時.log` もここに入ります |

プロジェクトのソース、学習済みモデル、実機の記録（`robotd-hardware-*`、`duck record` の `microduck-observe-*`）、実機の登録、S1 は保持します。

初期化後は `duck project installed --sim` で登録が空になったことを確認できます。再開するときは、残っているソースから `duck project deploy mygoalapp --sim` で登録し直します。

## 6　プロジェクトを消す

使わなくなったプロジェクトは `duck project delete` で消します。消すものの一覧を表示し、`Yes` と入力したときだけ消します。

```bash
duck project delete myduck
duck project delete mygoal --results
```

| 指定 | 消すもの |
|---|---|
| アプリ（`myduck`、`mygoalapp` など） | `workspace/microduck/app/名前/` と、ビルドしたプログラム（`simapp_名前`、`app_名前`）、機体用にまとめた配布物（`dev-env/artifacts/bin/duck-nodes/名前`）、`--backend native` でビルドしたもの（`dev-env/artifacts/bin/native/duck/名前/`）、それぞれのビルドの途中のファイル（`dev-env/artifacts/cmake/…/sil-zenoh` などで、CMakeCache.txt にこのアプリのプログラム名か native の配置先があるものだけ）。SIM の記録（`results/recordings`）と `duck sim` のログ（`results/sessions/名前/`）は残します |
| 学習用プロジェクト（`mygoal` など） | `workspace/microduck/training/名前/` と、学習結果 `workspace/microduck/results/training/名前/`（`.failed-日時` を含む）、検証記録 `workspace/microduck/results/evaluation/名前/`（`duck verify`、`duck evaluate` などの記録） |
| `--results` を付けた学習用プロジェクト | 学習結果だけ。プロジェクトは残るので、同じ名前で `duck train` をやり直せます |

- SIM に常駐登録しているアプリは消せません。先に `duck project remove 名前 --sim` で登録を消します。機体に登録したアプリも、先に `duck project remove 名前 USER@HOST` で機体から消します。
- 学習用プロジェクトを消しても、そこから作った推論アプリはそのまま動きます（モデルはアプリの中にあります）。
- SIM の記録（`results/recordings/`）は消しません。

機体用の実行ファイルだけを作る方法は 4 章の「実機用の実行ファイルを作る」と同じです（推論アプリなら `duck project build mygoalapp`）。ソースや学習結果を変えたときは、機体に配る前に 1 の SIM からやり直してください。

---

実機があれば [06　実機への配布と観測](06-deploy.md)、PC だけなら [07　MCAP の再生と比較](07-review.md) に進みます。
