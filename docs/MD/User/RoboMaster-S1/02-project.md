# 02　C++ アプリと学習プロジェクトの作成（RoboMaster S1）

SIM は標準で ROS Namespace `/sim` を使います。`io.yaml` には実機と共通の `/odom` などを指定し、SIM の通信用 CLI や MCAP では `/sim/odom` を参照します。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

この章では、S1 で動く C++ アプリと、学習用のプロジェクトを作ります。どちらも進め方は同じです。まずひな形を作り、`io.yaml` で使う信号を選び、`s1 project generate` でコードを生成してから、決まったファイルに自分のコードを書きます。機械学習を使わない場合は、手順 1〜2 で SIM での実行まで終わります。学習と推論を試す場合は、手順 4 から 7 に進んでください。手順 4〜7 に実機は要りません。

作ったフォルダには README.md が入ります。そのフォルダで何をどのファイルに書くか、使える API、制約をまとめてあるので、作業の前に読んでください。

## VS Code から開発コンテナに接続

Windows では [WSL からの接続手順](../../../../dev-env/VSCode-WSL.md) に従います。GUI を起動した WSL で `robo-dev-env` に移動して `code .` を実行し、F1 → **Dev Containers: Reopen in Container** を選びます。稼働中の desktop に直接 Attach する方法もあります。Linux ホストでは VS Code に Dev Containers を入れ、`robo-dev-env` を開いて同じ Reopen 操作を行います。接続後に新しい統合ターミナルを開きます。

```bash
pwd
command -v s1
```

標準では、順に `/robo-dev-env`、`/usr/local/bin/s1` と表示されます。ホストの保存場所が表示された場合は、左下の接続表示を見直し、コンテナに接続できてからターミナルを開き直してください。

### 実機なしで一度通して試す

[01](01-drive.md) の手順 1〜3 でデモまで終えたら、VS Code の統合ターミナルで次の 4 行を順に実行します。USB、機体の登録、Wi-Fi の設定は、どれも要りません。最後の行を実行する前に、ブラウザで KDE を開いておいてください。

```bash
s1 project new mytraining --training --example goal
s1 train mytraining
s1 project new mycontroller --from mytraining
s1 sim mycontroller --live
```

`--example goal` は、目標点へ向かうモデルのサンプル一式（入出力、モデル、報酬）を入れた学習用プロジェクトを作ります。自分のモデルを一から書く場合は `--example` を付けず、手順 4 に進みます。手順 4 では、空のひな形から、入出力の設定、モデルと報酬の実装、学習、C++ アプリでの実行までを、例のコードを載せて通します。同じ名前でもう一度学習しようとすると、結果を保護するために失敗します。同じ名前での新規作成は、自分のコードを残して自動生成の部分だけを作り直します。もう一度走らせるだけなら、最後の 1 行だけで足ります。**注意｜project deploy と project start で --sim を省略すると実機向けになります。**

## 1　プロジェクトの種類と進め方

| 種類 | 作るコマンド | 自分で書く場所 | 全体が自動生成のファイル |
|---|---|---|---|
| C++ アプリ | `s1 project new 名前` | io.yaml、app.hpp と node.hpp の USER CODE 区画 | main.cpp、signals.cmake |
| 学習 | `s1 project new 名前 --training` | io.yaml、training.json、model.py・train.py の USER CODE 区画 | なし |
| 学習済みモデルを使う C++ アプリ | `s1 project new 名前 --from 学習名` | app.hpp と node.hpp の USER CODE 区画（そのままでも動きます） | policy.hpp、main.cpp、signals.cmake、weights.hpp |

どの種類も、次の順で進めます。

```text
s1 project new 名前          ひな形と io.yaml、README.md ができる
  ↓ io.yaml を編集            使う信号を選ぶ。学習ではモデルの入出力も書く
s1 project generate 名前     io.yaml からコードを生成
  ↓ 自分のコードを書く        アプリは app.hpp、学習は model.py・train.py の USER CODE 区画
s1 sim 名前 または s1 train 名前
```

学習済みモデルを使うアプリだけは、入出力が学習時の io.yaml で決まっているので、作成と同時にコードの生成まで終わります。

**自動生成の部分と自分のコードの区別**　STM32CubeMX と同じ決まりです。生成されるファイルには、`// USER CODE BEGIN 区画名` と `// USER CODE END 区画名`（Python では `#`）で挟まれた区画があります。自分のコードはこの区画の中にだけ書きます。`s1 project generate` を実行すると、区画の中はそのまま残り、区画の外は io.yaml から作り直されます。区画の外に書いたものは消えます。`USER CODE` の行そのものは消さないでください。区画が見つからないファイルは、元の内容を `ファイル名.bak` に残して作り直されます。作成済みの名前で `s1 project new` をもう一度実行しても、失敗せず、同じように自動生成の部分だけが作り直されます。

C++ のコードは、生成されるものも含めて rclcpp の API と C++ 標準ライブラリだけで書きます。S1 と SIM では rclcpp 互換の LWRCL でビルドし、同じソースを ROS 2 の rclcpp でもビルドできます。

学習用プロジェクトは `s1 project list --training`、C++ アプリは `s1 project list --app` に表示されます。名前は英小文字で始め、英小文字、数字、ハイフン、下線だけを使って 49 文字以内にします。01 の `smooth-01` は組み込みの往復サンプルで、こうした組み込みの名前や、既存のプロジェクト名は使えません。

## 2　C++ アプリを作ってビルドする

### ひな形を作る

VS Code の統合ターミナルに次の行を貼り付けて、Enter を押します。ターミナルへの貼り付けは Ctrl+Shift+V です。

```bash
s1 project new myapp
```

`myapp` は自分で決めた名前です。すでに作成済みなら、`s1 project list` と `s1 project info myapp` で確認して再開します。作成済みの名前でもう一度実行すると、io.yaml と自分のコードを残して、自動生成の部分だけが作り直されます。この時点でできるのは次のファイルで、C++ のコードはまだありません。

```text
/robo-dev-env/workspace/s1/app/myapp/
├── README.md        このフォルダの使い方と制約
├── io.yaml          使う信号の選択（全部コメントになっている）
├── CMakeLists.txt   ビルドの設定
└── project.json     種類の記録
```

### 使う信号を選ぶ

**エクスプローラー → workspace → s1 → app → myapp → io.yaml** を開きます。信号が 1 行ずつコメントになっているので、使う行の先頭の `# ` を外します。字下げの空白 2 個は残してください。ここでは、機体の状態を受け取る `raw` と、文字列を送る `hello` を選びます。

```yaml
inputs:
  raw: /sdk/raw  # std_msgs/msg/String  温度・CPU・無線などの JSON
outputs:
  hello: /user/hello  # std_msgs/msg/String  SDK サンプルの文字列
```

信号の一覧と書き方は [信号の選択](../signals.md) にあります。

同じファイルの `timers:` で、周期ごとに呼ばれる関数を決めます。1 行が 1 つのタイマーで、「関数名: 周期 ms」と書きます。最初は、`App::control()` を 50 ms ごとに呼ぶ 1 行が入っています。

```yaml
timers:
  control: 50
```

周期を変えるときは数値を書き換えます。行を増やすと、タイマーが増えます。たとえば `slow: 1000` の行を足すと、1 秒ごとに呼ばれる `App::slow()` ができます。この手順では、そのまま進めます。

### コードを生成する

```bash
s1 project generate myapp
```

```text
├── node.hpp         アプリのノード（クラス App）。選んだ信号の購読と配信、timers のタイマー。区画 includes、init、members
├── app.hpp          タイマーから呼ばれる App::control()。自分の処理を書くファイル。区画 includes、control
├── main.cpp         全体が自動生成。App を作って rclcpp::spin() する
└── signals.cmake    全体が自動生成。選んだ信号のメッセージパッケージ名
```

アプリは `rclcpp::Node` を継承したクラス `App` 1 つです。node.hpp を開くと、`create_subscription`、`create_publisher`、`create_wall_timer` がそのまま並んでいます。`create_wall_timer` は io.yaml の `timers:` の行ごとに 1 つ作られ、書いた周期（ここでは 50 ms）ごとに、同じ名前の関数（ここでは `App::control()`）を呼びます。関数の中身は、app.hpp の同じ名前の USER CODE 区画に書きます。あとで io.yaml を変えたときは、もう一度 `s1 project generate myapp` を実行します。USER CODE 区画の中に書いた自分のコードは残ります。

### 自分のコードを書く

**app.hpp** を開きます。先頭に、選んだ信号と型、使い方がコメントで入っています。`App::control()` の `USER CODE BEGIN control` から `USER CODE END control` までの間に、次のように書いて、Ctrl+S で保存します。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    if (!raw) return;                      // raw をまだ受信していない
    std_msgs::msg::String msg;
    msg.data = "Hello from myapp!";
    hello->publish(msg);
    // USER CODE END control
}
```

周期をまたいで覚えておく変数は node.hpp の区画 `members` に、追加の `#include` は区画 `includes` に書きます。

io.yaml で選んだ信号の名前が、そのまま `App` のメンバーになります。入力は受信した最新のメッセージ（未受信なら `nullptr`）で、`raw_age_ms()` で最後に受信してからの時間が分かります。出力は `publish()` を呼んだときだけ送信されます。

### 実機を使わず SIM で試す

```bash
s1 sim myapp
```

このコマンドは、アプリを PC 用にコンパイルし、一時配置して、仮想機体に接続します。アプリを 10 秒（`--seconds` で変更）動かしたところで `s1` コマンドが止め、記録を残します。動かす時間を決めるのは `s1` コマンドで、アプリのコードに時間の制限は入っていません。`/sim/user/hello` が何件記録されたかは、`workspace/s1/results/sessions/myapp/sim-日時/report.json` の `counts` で分かります。この試験で調べるのは、プロセスが正常に終了したかどうかと、シミュレーターと通信できたかどうかです。

### 実機用の実行ファイルを作る

```bash
s1 project build myapp
```

実機向けには Android NDK のコンテナで ARMv7（armeabi-v7a、API 19）用の実行ファイルとライブラリを用意します。ここまでの操作では、機体には何も書き込まれません。`s1 project build myapp --sim` は PC 用のコンパイルだけを行います。ソースファイルを増やしたときは、CMakeLists.txt の `add_executable(s1_app main.cpp)` の main.cpp の後ろにファイル名を書き足します。

## 3　アプリを登録して継続運転する

### まず SIM で試す

ブラウザの開発デスクトップでターミナルを開きます。ここでは 2 章で作成した `myapp` を使います。実機の接続は不要です。

```bash
s1 project deploy myapp --sim
s1 project installed --sim
s1 project status myapp --sim
ros2 topic echo /sim/user/hello --once
```

初回の deploy は、C++ をビルドし、実行ファイルを登録してプロセスを起動します。`active enabled` は「現在稼働中、次回も自動起動」の意味です。初回は MuJoCo の起動を待ちます。2 章のアプリなら `Hello from myapp!` が届きます。

```bash
s1 project new second
s1 project generate second
s1 project deploy second --sim
s1 project stop myapp --sim
s1 project installed --sim
s1 project start myapp --sim
s1 project restart second --sim
```

`second` は信号を何も選んでいない、何もしないアプリです。名前の違うプロジェクトは別々のプロセスです。停止後の一覧で myapp が inactive、second が active なら、片方だけ停止できています。

| コマンド | 現在のプロセス | 次回の自動起動 |
|---|---|---|
| start / stop / restart | 起動 / 停止 / 再起動 | 維持 |
| enable / disable | 維持 | 有効 / 無効 |
| enable --now / disable --now | 起動 / 停止 | 有効 / 無効 |
| deploy（更新） | 稼働中なら更新して再起動、停止中なら維持 | 維持 |
| remove | 停止し、登録と実行用ファイルを削除 | なし |

```bash
s1 project disable second --now --sim
s1 project enable second --sim
s1 project status second --sim
s1 project remove second --sim
s1 project remove myapp --sim
```

enable だけなら `inactive enabled` です。次回の開発デスクトップへのログイン時に有効なアプリが起動します。すぐ起動するには `enable second --now --sim` とします。SIM の登録ファイルは `/robo-dev-env/dev-env/artifacts/s1-sim-services/projects/myapp/unit.json`、ログは同じ場所の `app.log` です。最後の 1 本が止まると常駐用の仮想機体も終了します。remove 後もソースと過去の記録は残ります。

**単発試験と常駐の違い**　`s1 sim myapp --live` と `s1 bench myapp --raised --live` は最新ソースからそれぞれの環境用にビルドし、一時配置して起動します。今回の実行用コピーは終了時に撤去します。アプリは一時実行では 10 秒で終了し、常駐登録した場合は止めるまで動き続けます。常駐中の同じ処理と競合しないよう、単発試験の前に該当アプリを停止してください。

### S1 の SIM を初期化する

記録付きの単発試験は先に終了してください。次のコマンドは削除対象の一覧だけを表示します。常駐プロセスも停止しません。

```bash
s1 sim reset --dry-run
```

**注意**　次の操作は全 S1 プロジェクトが対象です。残したい SIM の録画や試験結果は表示されたフォルダーの外にコピーしてください。

```bash
s1 sim reset
```

一覧を確認し、削除する場合だけ `Yes` と入力します。Enter だけなら中止します。全常駐アプリと仮想機体が停止し、SIM の登録、配置した実行ファイル、専用ビルドキャッシュ、ログ、SIM の録画と試験結果が削除されます。プロジェクトのソース、学習済みモデル、実機の登録やベンチ試験の記録、Microduck は保持します。

初期化後は `s1 project installed --sim` で登録が空になったことを確認できます。再開するときは、残っているソースから `s1 project deploy myapp --sim` で登録し直します。

### 自作アプリを実機で一度だけ動かす

[01](01-drive.md) で登録した S1 を 1 台だけ USB 接続し、Wi-Fi も維持します。**編集内容によっては車輪が回ります。** 四輪を浮かせて機体を固定し、周囲を空けてください。2 章のアプリは車輪を動かしません。

```bash
s1 id
s1 bench myapp --raised --live
```

`s1 id` で選択したシリアル番号を確認してから、2 行目を実行します。Android 用にビルドしたアプリを S1 に転送し、機体内で起動します。表示と記録は PC が担当します。終了処理が済むまで USB を抜かないでください。

### 実機での通信

S1 本体の Launcher が機体内の Zenoh と登録済みアプリを起動します。アプリは PC や外部ルーターなしで機体内の `sdk/raw` などを受信できます。開発デスクトップが Wi-Fi で機体を購読し、同じ ROS 2 既定ドメイン（0） に接続します。Zenoh にアクセスできる端末が通信に参加できるため、信頼できるネットワークで使ってください。

```bash
s1 topic list
ros2 node list
ros2 topic list -t
```

実機の名前空間は `/s1_シリアル番号` です。複数の機体はそれぞれ独立し、SIM の名前空間は `/sim` です。PC 側で変換する IMU やオドメトリなどは、PC 切断時の機体内で利用できるかを別途確認してください。

### 機体を選ぶ

[01 の手順 4](01-drive.md) で登録した S1 を USB で 1 台だけ接続します。`s1 list --usb` は接続した機体のシリアル番号を読み取り、登録情報を更新します。通常の `s1 list` は保存された一覧を表示します。旧形式の ID が表示される機体は、1 台ずつ接続して更新してください。

```bash
s1 list --usb
# 「シリアル番号」を一覧に表示された値に置き換える
s1 select シリアル番号
s1 id
s1 info
```

登録が 1 台だけなら自動で選ばれます。`s1 list` の `*` は選択中の機体です。`s1 select` の選択はワークスペースのほかの端末にも反映されます。環境変数 `S1_ID` が設定されていればそちらが優先されます。切り替える前に `unset S1_ID` を実行してください。

`s1 info シリアル番号` は選択を変えずに照会します。表示される ROS 2 ノードは PC の Zenoh ピアから見える範囲です。機体の端末を開くには、USB 接続中に `s1 shell` または `s1 shell シリアル番号` を使います。Android の root シェルを終了するには `exit` と入力します。

### 実機でアプリを管理する

**注意**　初回 deploy 直後と機体起動時にアプリが実行されます。動作を確認し、機体を固定してから操作します。USB で選択中の機体を接続します。

```bash
s1 project deploy myapp
s1 project installed
s1 project status myapp
s1 project stop myapp
s1 project start myapp
```

実機では `--sim` を外します。ビルド先は Android ARMv7 API 19 です。登録情報は機体の `/data/s1-launcher/work/projects/myapp/unit.json`、現在のバイナリは `current/bin/`、ログは `app.log` にあります。別名で deploy すれば複数登録できます。同じ名前で deploy するとそのアプリだけを更新します。更新後の起動確認に失敗すると旧版への切り戻しを試みます。

起動後に USB を抜いても実行は続きます。実機のアプリを登録から外すときは USB を再接続し、`s1 project remove myapp` を実行します。PC のプロジェクトは残ります。`s1 project list` は PC のソース一覧、`s1 project installed` は機体の登録一覧です。

## 4　学習プロジェクトを作り、モデルを書いて学習する

どんなモデルを、どう学習させるかは、学習用プロジェクトのファイルに自分で書きます。モデルは PyTorch で書きます。SDK が受け持つのは、シミュレーターとの接続、学習したモデルの保存、ロボットで動く C のコードへの変換、C++ アプリへの組み込みです。C++ のモデルを自分で書く必要はありません。ここからの操作に、実機は要りません。

```text
学習（PC）
  io.yaml      モデルの入出力を決める
  model.py     モデル（PyTorch）。x（入力）から y（出力）を計算する Model
  train.py     課題、報酬、重みの探し方
    ↓ s1 train
  model.onnx   学習したモデル（計算と重みを 1 つにまとめた ONNX 形式のファイル）

アプリ（SIM と実機）
  s1 project new myturnapp --from myturn
    ↓ model.onnx を onnx2c で C のコードに変換し、PyTorch と出力が一致するか検査してから生成
  node.hpp     io.yaml の信号を購読・配信するノード
  policy.hpp   受信した値 → x → model::forward() → y → 送信
  model.c      モデルの計算と重み（onnx2c が生成した C のコード）
  model.hpp    model.c を C++ から呼ぶ model::forward()
```

S1 の上では Python も PyTorch も動きません。そこで、学習したモデルを ONNX（モデルの計算と重みを 1 つのファイルにまとめる標準形式）に書き出し、PC の上で OSS の [onnx2c](https://github.com/kraiskil/onnx2c) を使って C のコードに変換します。変換後のコードが使うのは C の数学関数だけなので、ロボットに追加のライブラリは要りません。

この手順では、空のひな形から始めて、次のモデルを自分で書き、学習し、C++ アプリにして SIM で動かすところまでを通します。書くコードはすべてこの手順に載せてあるので、そのまま写せば最後まで進めます。

| 項目 | この手順で作るもの |
|---|---|
| 課題 | 車体をその場で回し、左 90 度（ヨー角 π/2 rad）の向きで止める |
| モデルの入力 | 車体の向き（`/odom` のヨー角 rad）、旋回の角速度（`/imu` の z 軸 rad/s） |
| モデルの出力 | 旋回速度の指令（`/cmd_vel` の `angular.z` rad/s） |
| モデルの形 | 入力 2 → 隠れ層 4（tanh）→ 出力 1 の全結合、バイアスなし。重みは 12 個 |
| 名前 | 学習用プロジェクト `myturn`、C++ アプリ `myturnapp` |

自分の課題に取り組むときは、同じ順で、入出力、モデル、報酬を自分のものに置き換えます。

### ひな形を作る

```bash
s1 project new myturn --training
```

```text
/robo-dev-env/workspace/s1/training/myturn/
├── README.md        このフォルダの使い方と制約
├── io.yaml          使う信号と、モデルの入出力
├── training.json    学習の設定
└── project.json     種類の記録
```

この時点では、モデルや学習のコードはまだありません。動くサンプル一式から始めたい場合は、`s1 project new 名前 --training --example goal` で作ると、目標点へ向かうモデルの io.yaml、model.py、train.py が入っていて、そのまま `s1 train` できます。

### モデルの入出力を決める

VS Code で **workspace → s1 → training → myturn → io.yaml** を開き、3 か所を編集して保存します。

1. `inputs:` の下の `pose` と `imu` の行から、行頭の `# ` を外します（字下げの空白 2 個は残します）。
2. `outputs:` の下の `cmd_vel` の行から、行頭の `# ` を外します。
3. 末尾の `model:` を、下のとおりに書き換えます。

編集後は、`# ` で始まらない行が次のようになります（行の右側の説明は省いています）。

```yaml
robot: s1

inputs:
  pose: /odom
  imu: /imu

outputs:
  cmd_vel: /cmd_vel

timers:
  control: 50

model:
  inputs: [pose.pose.pose.orientation.yaw, imu.angular_velocity.z]
  outputs: [cmd_vel.angular.z]
  timeout_ms: {pose: 200, imu: 200}
```

| 項目 | 書き方 |
|---|---|
| `model.inputs`、`model.outputs` | 「信号名.メッセージのフィールド」。ここに書いた順が、モデルの入力 `x` と出力 `y` の並びになります |
| 配列 | 最後に `.番号` を付けます（例 `wheel_rates.data.0`） |
| `orientation.yaw` | 四元数からヨー角 rad を SDK が計算して渡します（入力だけ） |
| `timeout_ms` | 書いた入力がこの時間より古いと、アプリは推論をやめて出力 0 を送ります |
| `timers` | アプリのタイマー。「関数名: 周期 ms」。学習済みモデルを使うアプリでは、最初の行の周期でモデルが呼ばれます（ここでは 50 ms）。学習には使いません。変更は不要です |

学習用のシミュレーターが値を作る入力は `pose` と `imu` です。そのほかの入力（たとえば目標点 `target`）は、train.py から `envs.set()` で与えます。学習用のシミュレーターを動かせる出力は `velocity`、`cmd_vel`、`wheel_rates` です。

### コードを生成する

```bash
s1 project generate myturn
```

```text
  x[0] pose.pose.pose.orientation.yaw
  x[1] imu.angular_velocity.z
  y[0] cmd_vel.angular.z
更新: model.py train.py
```

io.yaml を検査して `x` と `y` の並びを表示し、model.py と train.py を作ります。SDK が使うクラスと関数の名前と引数、入力を変数に取り出す行、出力を返す行は、io.yaml から自動生成されます。自分で書くのは、`USER CODE BEGIN` から `USER CODE END` までの区画の中だけです。

| ファイル | 自動生成される部分 | 自分で書く区画 |
|---|---|---|
| model.py | `class Model(torch.nn.Module)` と `forward(self, x)` の定義、`x` を変数に取り出す行、出力の変数をまとめて返す行 | `definitions`（import、定数）、`layers`（層を作る）、`compute`（計算の中身） |
| train.py | `train(run)` と `evaluate(model, run)` の定義 | `definitions`（課題、報酬、重みの探し方）、`train`、`evaluate`（それぞれの中身） |

入力と出力の変数名は、io.yaml の書き方から決まります。この例では、入力が `pose_yaw` と `imu_z`、出力が `cmd_vel_z` です。各ファイルの先頭に一覧が入ります。あとで io.yaml を変えて実行し直すと、自動生成の部分だけが作り直され、区画の中は残ります。

### モデルを書く

モデルは **model.py** に、PyTorch の `torch.nn.Module` として書きます。前処理、ネットワーク、後処理をすべて区画 `compute` に書き、層の数や形は自由です。ここに書いた計算が、そのままロボットで動きます。

**model.py** を開き、3 つの区画を次の内容に置き換えて保存します。区画の外（`class Model(torch.nn.Module):` の行など）は、そのままにします。

```python
# USER CODE BEGIN definitions
import math

HIDDEN = 4
TARGET = math.pi/2  # 向けたい向き rad。左 90 度
MAX_RATE = 0.35     # 旋回速度の上限 rad/s
# USER CODE END definitions
```

```python
        # USER CODE BEGIN layers
        self.hidden = torch.nn.Linear(2, HIDDEN, bias=False)  # 入力 2 → 隠れ層 4
        self.out = torch.nn.Linear(HIDDEN, 1, bias=False)     # 隠れ層 4 → 出力 1
        # USER CODE END layers
```

```python
        # USER CODE BEGIN compute
        # 前処理。目標の向きとの差を -π〜π にする
        error = torch.atan2(torch.sin(TARGET - pose_yaw), torch.cos(TARGET - pose_yaw))
        feature = torch.stack([error, imu_z], dim=1)  # 形 (N, 2)
        # ネットワーク
        out = torch.tanh(self.out(torch.tanh(self.hidden(feature))))  # 形 (N, 1)
        # 後処理。出力を ±MAX_RATE に収める
        cmd_vel_z = MAX_RATE*out[:, 0]
        # USER CODE END compute
```

書き終えると、`Model` は次の形になります。区画の前後の行が自動生成の部分です。

```text
class Model(torch.nn.Module):
    def __init__(self):
        super().__init__()
        # USER CODE BEGIN layers
        （自分の層）
        # USER CODE END layers

    def forward(self, x):                       ← x は形 (N, 2) のテンソル
        pose_yaw = x[:, 0]                      ← 自動生成。入力を変数に取り出す。形 (N,)
        imu_z = x[:, 1]
        cmd_vel_z = torch.zeros_like(x[:, 0])   ← 自動生成。出力の変数
        # USER CODE BEGIN compute
        （自分の計算。cmd_vel_z に結果を入れる）
        # USER CODE END compute
        return torch.stack([cmd_vel_z], dim=1)  ← 自動生成。出力をまとめて返す。形 (N, 1)
```

- N は、同時に計算する車体の数です（学習中は並列数、ロボットでは 1）。入力の変数と出力の変数は、形 `(N,)` のテンソルです。層に渡すときは `torch.stack([...], dim=1)` で形 `(N, 個数)` にまとめ、層の出力からは `[:, 番号]` で取り出します。
- 向きの差を先に計算してからネットワークに入れています。こうした前処理や、出力の上限を決める後処理も、モデルの一部として区画 `compute` に書きます。
- 学習する重みは、区画 `layers` で作った層が持っています（この例では 4×2 と 1×4 の 12 個）。

ロボットで動く C のコードは、このファイルから自動で作られます。そのために、区画 `compute` には次の決まりがあります。

| 決まり | 理由と書き方 |
|---|---|
| テンソルの値による `if` を書かない | ONNX への書き出しは `forward()` を 1 回実行して、通った計算だけを記録します。`if error > 0.1:` と書くと、その 1 回で通った側だけがロボットで動きます。値による分岐は `torch.where(条件, 真のときの値, 偽のときの値)` で書きます |
| 計算は `torch` の関数で書く | テンソルを `float()` や numpy に直すと、その値が定数として記録されます。`math.pi` のような定数は使えます |
| 前回の値を覚えない | 入力だけから出力が決まる計算にします（RNN などは使えません）。覚えたい値は入力に加えます |
| ONNX と onnx2c が扱える演算を使う | `Linear`、`tanh`、`relu`、`sigmoid`、`sin`、`cos`、`atan2`、`sqrt`、`abs`、`exp`、`clamp`、`where`、四則演算、`stack`、`cat` などは使えます。確認済みの一覧はプロジェクトの README.md にあります。使えない演算があると、`s1 train` の最後にエラーで知らされます |

### 学習の方法を書く

**train.py** に、課題（試行の条件）、報酬、重みの探し方を書きます。`s1 train` は `train(run)` を呼び、返された学習済みの `Model` を保存します。その前に `evaluate(model, run)` を呼び、返された成績を記録します。この 2 つの関数の定義は自動生成されていて、自分で書くのは中身と、そこから使う関数です。

**train.py** を開き、3 つの区画を次の内容に置き換えて保存します。生成されたままの内容との違いは、区画 `definitions` の先頭の import、`DURATION`、`heading_error()`、`reward()` と、区画 `evaluate` です。

学習は、複数の車体を同時に進めて行います。`run.envs()` が返す `envs` は、並列数（training.json の `parallel`。初期値は 16）ぶんの車体をまとめて扱う環境で、値はどれも「車体ごとに 1 行」の numpy の配列です。たとえば `envs.observe()` は形 (16, 2)、`envs.yaw` は長さ 16 の配列になります。報酬も、車体ごとの値を配列で計算します。区画 `train` は生成されたままで、変更は要りません（確認のために載せています）。

```python
# USER CODE BEGIN definitions
from model import TARGET

DT = 0.25        # モデルを呼ぶ間隔 s
DURATION = 12.0  # 1 試行の最長時間 s
torch.set_num_threads(1)  # 小さなモデルは 1 スレッドのほうが速い


def tasks(rng, count):
    """count 台ぶんの試行の条件を作ります。置く場所と、最初の向きを車体ごとに変えます。"""
    return dict(x=rng.uniform(-0.8, 0.8, count), y=rng.uniform(-0.8, 0.8, count),
                yaw=rng.uniform(-np.pi, np.pi, count))


def heading_error(envs):
    """目標の向きとの差 rad。-π〜π。車体ごとの値（長さ envs.count の配列）"""
    return np.arctan2(np.sin(TARGET - envs.yaw), np.cos(TARGET - envs.yaw))


def reward(envs, conditions):
    """1 ステップの報酬。向きの差が小さいほど高くなります。車体ごとの値（長さ envs.count の配列）を返します。"""
    return -np.abs(heading_error(envs))*DT


def infer(model, x):
    """入力 x（形 (車体の数, 入力数) の numpy）をモデルに通し、出力 y（形 (車体の数, 出力数) の numpy）を返します。"""
    with torch.no_grad():
        return model(torch.from_numpy(x)).numpy()


def episodes(model, envs, conditions):
    """全部の車体で同時に 1 試行ずつ走らせ、車体ごとの報酬の合計（長さ envs.count の配列）を返します。"""
    envs.reset(conditions['x'], conditions['y'], conditions['yaw'])
    total = np.zeros(envs.count)
    active = np.ones(envs.count, dtype=bool)  # まだ試行が続いている車体
    for _ in range(round(DURATION/DT)):
        # envs.set('target', x=..., y=...)  # 学習用 SIM が作らない入力はここで与える
        y = infer(model, envs.observe())
        y[~active] = 0.  # 試行が終わった車体は止めておく
        envs.act(y)
        envs.step(DT)
        total += reward(envs, conditions)*active
        active &= ~envs.contact  # 壁に当たった車体は、そこで試行を終える
        if not active.any():
            break
    envs.stop()
    return total


def search(run, model, envs, generations, population, sigma, rng):
    """交差エントロピー法。重みを少しずつ変えた候補を試し、成績が上位の候補の平均とばらつきから次の世代を作ります。
    候補 1 つにつき、envs.count 台の車体で、条件の違う試行を同時に走らせて平均を取ります。
    終わると、model の重みは見つけた平均になっています。勾配を使う方法（PPO など）に書き換えてもかまいません。"""
    parameters = list(model.parameters())
    mean = torch.nn.utils.parameters_to_vector(parameters).detach().numpy().astype(np.float64)
    sigma = np.full(len(mean), sigma)
    for generation in range(generations):
        conditions = tasks(rng, envs.count)  # どの候補も同じ条件で比べる
        candidates = rng.normal(mean, sigma, (population, len(mean))).astype(np.float32)
        candidates[0] = mean
        scores = []
        for candidate in candidates:
            torch.nn.utils.vector_to_parameters(torch.from_numpy(candidate), parameters)  # 候補の重みをモデルに入れる
            scores.append(episodes(model, envs, conditions).mean())
        scores = np.array(scores)
        elite = candidates[scores.argsort()[-max(2, population//5):]]
        mean, sigma = elite.mean(axis=0), np.maximum(0.02, elite.std(axis=0))
        run.log(generation=generation+1, engine=envs.engine, parallel=envs.count, mean_score=float(scores.mean()),
                best_score=float(scores.max()))
    torch.nn.utils.vector_to_parameters(torch.from_numpy(mean.astype(np.float32)), parameters)
# USER CODE END definitions
```

```python
    # USER CODE BEGIN train
    model = Model()
    rng = np.random.default_rng(run.seed)
    search(run, model, run.envs('planar'), generations=20, population=24, sigma=0.6, rng=rng)
    if run.engine != 'planar':  # 物理シミュレーターで仕上げる
        search(run, model, run.envs(), run.physics_generations, population=8, sigma=0.1, rng=rng)
    return model
    # USER CODE END train
```

```python
    # USER CODE BEGIN evaluate
    envs = run.envs('planar', 32)  # 平面シミュレーターの車体 32 台
    episodes(model, envs, tasks(np.random.default_rng(20261216), envs.count))
    errors = np.abs(heading_error(envs))  # 試行が終わったときの向きの差
    return dict(episodes=envs.count, successes=int((errors < 0.1).sum()), mean_error_rad=float(errors.mean()))
    # USER CODE END evaluate
```

`import numpy as np`、`import torch`、`from model import Model` は、区画の外に自動生成されています。

| 関数 | 内容 |
|---|---|
| `tasks()` | 車体の台数ぶんの試行の条件。ここでは、車体を置く場所と最初の向きを乱数で決めます |
| `reward()` | 1 ステップごとの報酬（車体ごとの配列）。目標の向きとの差に時間を掛けて引くので、速く向いて止まるほど合計が高くなります |
| `infer()` | 全部の車体の入力（numpy の配列）を PyTorch のテンソルにして、まとめてモデルに通し、出力を numpy に戻します |
| `episodes()` | 全部の車体で同時に 1 試行ずつ。入力を読み、モデルの出力を機体に与え、`DT` 秒進めることを繰り返します。壁に当たった車体は、そこで試行を終えます |
| `search()` | 重みの探し方。交差エントロピー法（勾配を使わず、重みを変えた候補を試して良いものを残す方法）です。候補 1 つにつき、全部の車体で条件の違う試行を同時に走らせて平均を取ります。モデルは PyTorch なので、勾配を使う方法に書き換えることもできます |
| `train()` | `Model` を作り、まず軽い平面シミュレーターで 20 世代探し、続けて物理シミュレーターで仕上げて、その `Model` を返します |
| `evaluate()` | 平面シミュレーターの車体 32 台で 1 回ずつ試して、最後の向きの差が 0.1 rad 未満だった台数を数えます |

報酬の決め方は、次の「報酬を設計する」で説明します。

train.py から使えるものは次のとおりです。`envs` の値は、どれも車体ごとに 1 行の配列です。

| 使えるもの | 内容 |
|---|---|
| `run.envs()`、`run.envs('planar')` | 選んだ物理シミュレーターの車体を並列数ぶん同時に進める環境、軽い平面シミュレーターの環境。`run.envs('planar', 32)` のように台数を指定することもできます |
| `run.parallel` | 並列数（training.json の `parallel`） |
| `envs.count` | 車体の数 |
| `envs.reset(x, y, yaw)` | 試行の開始位置 m と向き rad。数値 1 個か、長さ `envs.count` の配列 |
| `envs.set('target', x=..., y=...)` | 学習用のシミュレーターが作らない入力を与える（この例では使いません） |
| `envs.observe()`、`envs.act(y)`、`envs.step(dt)` | モデルの入力 `x`（形 (車体の数, 入力数)）を得る、出力 `y`（形 (車体の数, 出力数)）を機体に与える、全部の車体を `dt` 秒進める |
| `envs.x`、`envs.y`、`envs.yaw` | 車体の位置 m と向き rad（長さ `envs.count` の配列）。報酬に使えます |
| `envs.contact` | このステップで壁に当たった車体が `True` の配列 |
| `run.seed`、`run.physics_generations` | 乱数の初期値、training.json の値 |
| `run.log(...)` | metrics.jsonl に 1 行記録 |

車体を 1 台だけ動かす `run.env()` もあります（`env.reset()`、`env.observe()`、`env.act()`、`env.step()`、`env.sim.x` など。値は 1 台ぶん）。動きを 1 台で確かめたいときに使えます。

### 報酬を設計する

報酬は、「どの重みが良いか」を比べるための点数です。`search()` は、試行の報酬の合計が高い重みを残して次の世代を作るだけなので、モデルは報酬に書いたことしか学びません。次の順で決めます。

**1　成功の条件を先に数値で決める**　報酬より先に、「できた」と言える条件を決めて `evaluate()` に書きます。この例では「12 秒の試行が終わったときの向きの差が 0.1 rad 未満」です。報酬の合計は目安でしかないので、学習がうまくいったかどうかは、この成功数で判断します。

**2　報酬に使える量を確かめる**　報酬は、モデルの入力に限らず、シミュレーターが知っている値を使って構いません。

| 量 | 書き方 |
|---|---|
| 車体の位置 m、向き rad | `envs.x`、`envs.y`、`envs.yaw` |
| このステップで壁に当たったか | `envs.contact` |
| モデルが見ている入力 | `envs.observe()`（列は io.yaml の `model.inputs` の順） |
| モデルが出した指令 | `episodes()` の中の `y` |
| 経過時間 | `episodes()` のループの回数 × `DT` |

どれも車体ごとの配列なので、`if` の代わりに `np.where(条件, 真のときの値, 偽のときの値)` を使います。

**3　毎ステップ、目的までの「遠さ」を引く**　成功したときだけ加点する報酬（疎な報酬）にすると、学習の初めはどの重みも 0 点で差が付かず、探索が進みません。目的にどれだけ近いかを毎ステップ点数にします（密な報酬）。この例の `-np.abs(heading_error(envs))*DT` がそれで、向きの差が残っている間ずっと減点されるので、速く向いて、そのまま止まっている重みほど合計が高くなります。`DT` を掛けておくと、あとで `DT` を変えても合計の大きさが変わりません。

**4　してほしくないことは、小さな係数で減点する**　主目的の項だけで学習してから、動きを見て気になった点を 1 つずつ足します。係数は、主目的の項より 1 桁小さい値から始めます。大きすぎると、「動かないのが一番得」という重みが選ばれます。次は、目標の向きの近くで回り続けることを減点する例です。

```python
def reward(envs, conditions):
    error = np.abs(heading_error(envs))
    spin = np.where(error < 0.2, np.abs(envs.observe()[:, 1]), 0.)  # 目標の近くでの角速度 rad/s
    return -(error + 0.1*spin)*DT
```

**5　途中で打ち切るときは、得にならないようにする**　ひな形の `episodes()` は、壁に接触した車体の試行を、そこで打ち切ります。毎ステップの報酬が負のときは、早く打ち切られたほうが合計が高くなるので、「わざと壁に当たる」重みが選ばれてしまいます。車体が移動する課題では、打ち切るときに、残り時間ぶんより大きい減点を入れます（この例は、その場で回るだけなので接触しません）。

```python
        total += reward(envs, conditions)*active
        total -= 2*np.pi*DURATION*(envs.contact & active)  # 最後まで走った場合の最悪の合計より大きい減点
        active &= ~envs.contact  # 壁に当たった車体は、そこで試行を終える
```

**6　試行の条件を広く取る**　`tasks()` が作る条件の範囲でしか、モデルは試されません。この例では、最初の向きを -π〜π の全周から選んでいます。範囲を狭くすると学習は速く進みますが、範囲の外では動きが保証されません。1 世代の中では、すべての候補を同じ条件（`conditions`）で比べているので、条件の運で順位が変わることはありません。

**7　結果を見て直す**　学習のあと、次の 3 つを見ます。

| 見るもの | 場所 | 読み方 |
|---|---|---|
| 報酬の推移 | `metrics.jsonl` の `best_score` | 世代が進んでも上がらなければ、報酬に差が付いていません。3 の密な報酬になっているか、`search()` の `sigma`（探索の幅）が狭すぎないかを確かめます |
| 成功数 | `manifest.json` の `evaluation` | 報酬は上がるのに成功数が増えないときは、報酬が目的とずれています。1 の条件に直結する項を主にします |
| 実際の動き | `s1 sim アプリ名 --live` | 振動する、遠回りする、といった点数に表れない問題を見つけて、4 の減点を足します |

学習は乱数を使うので、`--seed` を変えて 2〜3 回試し、どの回でも成功数が揃うことも確かめてください。報酬を変えたら、新しい名前のプロジェクトにファイルをコピーして学習し直します。

### 学習する

**training.json** は、初回は初期値のまま進めてください。

| 設定 | 意味 | コマンドで指定する場合 |
|---|---|---|
| engine | 物理シミュレーター。mujoco または isaac | `--engine mujoco` |
| seed | 乱数の初期値。0 以上の整数 | `--seed 43` |
| physics_generations | train.py に `run.physics_generations` として渡る整数。この例では物理シミュレーターで学習する世代数 | `--physics-generations 3` |
| parallel | 並列数。`run.envs()` が同時に進める車体の数。1〜4096 の整数 | `--parallel 16` |
| device | Isaac の物理計算をする装置。cpu または gpu（NVIDIA GPU）。MuJoCo は常に CPU で計算します。使い分けは [04](04-isaac.md) にあります | `--device cpu` |

```bash
s1 train myturn
```

優先順位はコマンドのオプション、[s1 config の保存値](../config.md)、training.json の順です。選んだシミュレーターのコンテナの中で、このプロジェクトの train.py が実行されます。Isaac でも同じ train.py がそのまま動きます。Isaac を使う場合は、先に [04 の GPU と利用条件](04-isaac.md) を読んでください。この例を Isaac で学習する手順も 04 にあります。

並列数を増やすと、1 世代で試す条件が増えて成績のばらつきが減り、そのぶん計算は増えます。同時に進める方法は、シミュレーターごとに違います。

| シミュレーター | 同時に進める方法 | 並列数の目安 |
|---|---|---|
| 平面（`run.envs('planar')`） | 全部の車体を numpy の配列でまとめて計算 | 数千台でも軽い |
| MuJoCo | CPU のコアごとに別のプロセスで車体を進める | CPU のコア数まではほぼ台数に比例して速くなる。それより多いと、台数に比例して時間が延びる |
| Isaac | 1 つのシーンに全部の車体を置き、1 回の物理計算でまとめて進める（CPU または GPU） | 数百〜数千台 |

16 コアの PC で、サンプル（`--example goal`）を学習したときの所要時間は、MuJoCo の 16 台で約 35 秒、64 台で約 100 秒、Isaac（CPU）の 16 台で約 24 秒、256 台で約 28 秒、4096 台で約 87 秒でした（Isaac は起動の約 20 秒を含みます）。

学習は 30 秒ほどで終わり、最後に結果の内容と保存先が表示されます。`evaluation` の `successes` が `episodes` と同じ 32 になっていれば、すべての試行で目標の向きに止まれています。

```text
model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 ...）
学習結果: /robo-dev-env/workspace/s1/results/training/myturn
```

最後の 2 行は、学習したモデルを ONNX に書き出し、C のコードに変換できることまで確かめた、という表示です。初めて実行したときは、onnx2c のビルドに 1〜2 分かかります（インターネット接続が必要です）。model.py に ONNX や onnx2c が扱えない演算があると、ここでエラーになります。その場合は、表示に従って model.py を直し、もう一度 `s1 train myturn` を実行してください。

```bash
ls /robo-dev-env/workspace/s1/results/training/myturn
s1 project info myturn
```

`metrics.jsonl` に進捗、`manifest.json` に学習条件と成績が残ります。学習したモデルは `model.onnx`（アプリを作るときに使う ONNX 形式）と `model.pt`（PyTorch の重み。Python で読み直すときに使えます）に保存されます。`reference.npz` は検査用の入力 64 組と、そのときの PyTorch の出力です。学習時の io.yaml、model.py、train.py の写しも一緒に保存されます。同じ名前では学習し直せないので、やり直すときは新しい名前でプロジェクトを作り、ファイルをコピーします。コードの誤りなどで学習が途中で失敗した場合は、直してから同じ名前でもう一度実行できます。

### 学習したモデルを C++ アプリにする

```bash
s1 project new myturnapp --from myturn
```

```text
model.onnx を onnx2c で model.c に変換しました。学習時の PyTorch の出力と一致しています（最大差 ...）
/robo-dev-env/workspace/s1/app/myturnapp
```

SDK は、学習結果の `model.onnx` を onnx2c で C のコード `model.c` に変換します。次に、それを PC でコンパイルして、学習時に保存した入力 64 組を与え、PyTorch の出力との差が 1e-4 以内であることを確かめます。一致したら、学習時の io.yaml に合わせた C++ アプリを作ります。入出力は io.yaml で決まっているので、通信とモデル呼び出しのコードは生成済みで、何も書かなくても動きます。

| ファイル | 内容 |
|---|---|
| model.c | モデルの計算と重み。onnx2c が生成した C のコード。編集しません |
| model.hpp | model.c を C++ から呼ぶ `model::forward(x, y)`。自動生成。編集しません |
| policy.hpp | 受信した値を `x` に入れ、`model::forward()` を呼び、`y` を送信する。自動生成 |
| app.hpp | 自分の処理を書くファイル |

### SIM で動かす

ブラウザで KDE を開いてから実行します。

```bash
s1 sim myturnapp --live
```

仮想機体は前を向いた状態（ヨー角 0）から始まり、左に 90 度回って止まります。アプリは 10 秒（`--seconds` で変更）動いたところで `s1` コマンドに止められ、記録が `workspace/s1/results/sessions/myturnapp/sim-日時/` に残ります。記録の見方は [08](08-review.md) にあります。

### アプリに自分の処理を足す

モデルの出力をそのまま送る代わりに、アプリの側で加工できます。**workspace → s1 → app → myturnapp → app.hpp** を開き、2 つの区画を次のように書いて保存します。旋回速度を ±0.2 rad/s に制限する例です。

```cpp
// USER CODE BEGIN includes
#include <algorithm>
// USER CODE END includes
```

```cpp
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);  // 入力が揃わなければ y は 0 のまま
    y[0] = std::clamp(y[0], -0.2f, 0.2f);                 // 旋回速度を制限
    policy::publish(*this, policy::command(y));
    // USER CODE END control
```

```bash
s1 sim myturnapp --live --seconds 12
```

今度は、ゆっくり回って同じ向きで止まります（回り終えるまで 8 秒ほどかかるので、動かす時間を 12 秒にしています）。ここまでで、入出力の設定、コードの生成、モデルと学習の実装、学習、アプリへの組み込み、SIM での実行が一通り済みました。実機で動かすときは、手順 3 の myapp を myturnapp に置き換えます。この例の出力 `cmd_vel` は車体を直接動かすので、先に四輪を浮かせて `s1 bench myturnapp --raised` で試してください。

手順 5〜7 では、冒頭の「実機なしで一度通して試す」で作ったサンプル（mytraining と mycontroller）を例に、アプリの中身と目標到達試験を説明します。

## 5　学習結果から C++ アプリを作る

```bash
s1 project new mycontroller --from mytraining
s1 project info mycontroller
```

mycontroller は新しく作る C++ アプリの名前、`--from` の後の mytraining は学習済みのプロジェクトの名前です。入出力は学習時の io.yaml で決まっているので、コードの生成まで自動で終わります。`s1 project export mytraining mycontroller` も同じ処理です。

作成の前に、SDK は学習結果の model.onnx を onnx2c で C のコードに変換し、学習時に保存した入力 64 組で PyTorch の出力と比べます。差が 1e-4 を超えると、アプリを作らずに、違いが出た入力と両方の出力を表示します。その場合は model.py を直して（値による `if` を `torch.where` にするなど）、新しい名前で学習し直してください。

```text
/robo-dev-env/workspace/s1/app/mycontroller/
├── README.md         このフォルダの使い方と制約
├── app.hpp           自分の処理を書くファイル。区画 control は、最初は policy::step(*this); の 1 行
├── io.yaml           学習時の io.yaml の写し
├── CMakeLists.txt    ビルドの設定
├── node.hpp          アプリのノード（クラス App）。区画 includes、init、members
├── policy.hpp        全体が自動生成。受信した値 → x → model::forward() → y → 送信
├── main.cpp          全体が自動生成。App を作って rclcpp::spin() する
├── signals.cmake     全体が自動生成。メッセージパッケージ名と、モデルのソース名
├── model.c           学習したモデルの計算と重み。model.onnx から onnx2c が生成した C のコード
├── model.hpp         model.c を C++ から呼ぶ model::forward()
├── model.json        元の学習、入出力、model.c と model.hpp の識別値
└── project.json      種類の記録
```

トピック名だけを変えたい場合や、モデルが使わない信号を追加したい場合は、アプリの io.yaml を編集して `s1 project generate mycontroller` を実行します。作成時に別の YAML を使うには `--io ./custom.yaml` を付けます。どちらの場合も `model:` は学習時と同じでなければなりません。モデルそのものを変えるときは、学習用プロジェクトを直して学習し、新しい名前でアプリを作ります。model.c、model.hpp を書き換えるとビルドが止まります。

## 6　アプリの中身と、自分のコードを書く場所

### 受信からモデル、送信までを追う

1. **node.hpp** のクラス `App` が、io.yaml の信号を `create_subscription` で購読し、受信した最新のメッセージをメンバー（`pose`、`target`）に保存します。出力は `create_publisher` で作ったメンバー（`velocity`）です。io.yaml の `timers:` に書いたタイマー（`control: 50`）が、50 ms ごとに `App::control()` を呼びます。
2. **app.hpp** の `App::control()` が `policy::step(*this)` を呼びます。
3. **policy.hpp** の `step()` は、`observe()` で受信した値を `model.inputs` の順に配列 `x` へ入れ、`model::forward(x, y)` を呼び、`command()` で `y` をメッセージに入れて `publish()` で送ります。入力をまだ受信していない、`timeout_ms` より古い、値が数値でない、のどれかに当たるときは、モデルを呼ばずに 0 を送ります。
4. **model.hpp** の `forward()` が、**model.c** の関数を呼んで計算します。model.c は、学習結果の model.onnx から onnx2c が生成した C のコードで、モデルの計算と重みが入っています。build のときに実行ファイルへ組み込まれるので、S1 に Python や追加のライブラリは要りません。

サンプルでは、結果は `/rl/cmd_vel` に出力されます。これは試験側が受け取るための出力で、アプリを起動しただけでは車輪は動きません。車体を直接動かすモデルは、io.yaml の出力に `cmd_vel` を使います。

### 自分のコードを書く

モデルの出力を加工する、ほかの信号を使う、といった処理は **app.hpp** の区画 `control` に書きます。次は、左右の速度だけを ±0.02 m/s に制限する例です。`std::clamp` を使うので、区画 `includes` に `#include <algorithm>` を足します。

```cpp
// USER CODE BEGIN includes
#include <algorithm>
// USER CODE END includes

inline void App::control() {
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);
    y[1] = std::clamp(y[1], -0.02f, 0.02f);
    policy::publish(*this, policy::command(y));
    // USER CODE END control
}
```

学習し直した結果を同じアプリに入れ直すときは、`s1 project new mycontroller --from mytraining` をもう一度実行します。model.c、model.hpp と自動生成の部分が作り直され、区画の中の自分のコードは残ります。

```bash
s1 project build mycontroller --sim
```

### 自分の課題で入出力やモデルを変える場合

- 出力の使い方だけを変えるなら、アプリの app.hpp の区画 `control` を編集します。
- モデルを呼ぶ周期を変える、別の周期の処理を足すなら、アプリの io.yaml の `timers:` を書き換えて `s1 project generate` を実行します。モデルを呼ぶのは最初の行のタイマーです。
- モデルの入力や出力を変えるなら、学習用プロジェクトの io.yaml の `model:` を直して `s1 project generate` を実行し（入出力の変数の行が作り直されます）、model.py の区画 `compute` を新しい変数に合わせ、train.py の課題と報酬を見直して、新しい名前で学習します。
- ネットワークの形を変えるなら、model.py の区画 `layers` と `compute` を直して学習し直します。C のコードは学習結果から作り直されるので、ほかに直すファイルはありません。
- 学習用のシミュレーターが作らない入力（カメラ画像など）は、学習に使えません。

## 7　推論アプリを SIM に一時配置して走らせる

手順 5 で作った mycontroller を使います。常駐登録は不要です。

```bash
s1 sim mycontroller --live
```

1. PC 用に CMake でコンパイルし、実行用のコピーを一時配置します。実機用の ARM バイナリとは別のビルドです。
2. PC 内で ROS 2 通信、記録、MuJoCo と C++ アプリを起動します。試験の終了時に一時配置したファイルを撤去し、記録とビルド結果を残します。
3. モデルが `pose` と `target` を入力、`velocity` を出力に使う場合（サンプルはこれに当たります）は、目標到達試験になります。試験側が目標点を配信し、アプリが出した `/sim/rl/cmd_vel` で仮想機体を動かします。仮想機体は、原点から前方 20 cm、左 10 cm の位置にある目標へ進みます。試験の途中では `/sim/odom` をわざと一時的に止め、指令がゼロに戻ることも検査しています。画面に表示せず記録だけを取る場合は、`--live` を外します。
4. それ以外のモデルでは、アプリを 10 秒（`--seconds` で変更）動かして記録します。成否の判定はありません。
5. ターミナルの最後に **SIM OK** と report.json の場所が表示されたら、VS Code のエクスプローラーで次のファイルを開きます。

```text
/robo-dev-env/workspace/s1/results/sessions/mycontroller/
└── sil-日時/
    ├── report.json           目標、最終位置、判定
    ├── topics.json           各トピックの記録件数
    └── recording/            MCAP と metadata.yaml
```

目標到達試験では、report.json の success、reached、stale_odom_zero がすべて true で、distance_m が 0.05 以下になっていれば成功です。試験は数秒で終わるので、画面を見逃した場合は [08 の記録確認](08-review.md) に進んでください。もう一度試験するときは、次のように目標を変えられます。

```bash
s1 sim mycontroller --x 0.18 --y -0.08
```

x は前、y は左が正で、単位は m です。目標は、原点からの距離が 5 cm より大きく 30 cm 以下になるように指定します。目標を変えるだけなら、学習や配置をやり直す必要はありません。

実機へ転送する場合に限り、手順 3 の myapp を mycontroller に置き換えて実行します。

## 次回の再開とコマンドの仕組み

```bash
s1 project list
s1 project info myapp
```

次回は、上の 2 行で作成済みのプロジェクトを確かめてから再開します。ホストの `dev-env/artifacts/` とコンテナ内の `/robo-dev-env/dev-env/artifacts/` は、同じ保存先を指しています。この場所は標準では Git の管理対象外なので、別の PC に移す場合は、自作のソース、設定、学習結果も別に保存してください。

`s1` コマンドは、次の順に処理されます。

1. ターミナルから `s1` を起動します。
2. `s1 project build myapp` の場合、[プロジェクトを読み込むプログラム](../../../../sdk/tools/s1-project) が myapp の project.json を開き、生成されたファイルが io.yaml と一致するかを確かめてから、`s1-zenoh` のビルドを使います。
3. `s1 train mytraining` は training.json を読み、[学習の実行部](../../../../sdk/sim/learning/s1/s1_learning.py) がプロジェクトの train.py の `train(run)` を呼んで、返された重みを保存します。`s1 project start myapp` は、USB 接続中の機体が選択した機体と一致することを確認し、指定したアプリを起動します。

[技術資料でコマンドを調べる](../../Technical/RoboMaster-S1/03-s1-development.md)

次は [03　MuJoCo での学習](03-mujoco.md) または [04　Isaac Sim での学習](04-isaac.md) に進みます。次の章からは、SIL までを順に試す別の実験です。ここで使った mytraining とは違う実験名で始めてください。
