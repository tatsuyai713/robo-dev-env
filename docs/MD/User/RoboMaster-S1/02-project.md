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

### SDK を更新したあとの CMakeLists.txt

CMakeLists.txt は自分のファイルなので、`s1 project generate` は書き換えません。1 行目の `# s1-app-template 2` はひな形の版です。この行は消さないでください。SDK を更新したあと、古い版のまま残っていると、`s1 project build`、`s1 project generate`、`s1 sim` と `s1 project new 名前 --from 学習名` で次のように扱います。

| CMakeLists.txt の状態 | 扱い |
|---|---|
| 古いひな形から一切変えていない | 自動で新しいひな形に置き換え、元の内容は `CMakeLists.txt.bak` に残す |
| 古いひな形に自分で書き足した | そのまま使い、警告を表示する。S1 と SIM のビルドはそのまま通る |
| 最新の版 | 何もしない |

古い版（2026 年 12 月 16 日より前に作ったアプリ）は、ROS 2（colcon build）でビルドするときに robomaster_msgs を探さないため、ジンバル（`GimbalCommand`）を使うコードがビルドできません。警告が出たら、次のコマンドで更新します。

```bash
s1 project migrate myapp --dry-run
s1 project migrate myapp
```

`--dry-run` は変更点を表示するだけです。`s1 project migrate` は自分で書き足した行を残したまま、必要な行だけを直し、元のファイルを `CMakeLists.txt.bak` に残します（すでにあれば `.bak2`、`.bak3` と番号を増やします）。直す行そのものを書き換えていて自動で直せないときは、直し方を表示して何も変えません。その場合は表示どおりに手で直すか、`s1 project migrate myapp --replace` で新しいひな形に置き換えてから、自分の変更を `.bak` から移します。

学習済みモデルを使うアプリが、モデルをタイマーだけで呼ぶひな形で作られている場合は、build と sim のときに「以前のひな形で、モデルをタイマーだけで呼びます」というメモが出ます。受信で呼ぶひな形（[io.yaml の `model.trigger`](#モデルの入出力を決める)）にするときも `s1 project migrate myapp` を使います。生成されたファイル（node.hpp と app.hpp）だけを作り直し、`USER CODE` の区画は残します。`--dry-run` で何が変わるかを先に確かめられます。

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
  s1 project new mystopapp --from mystop
    ↓ model.onnx を onnx2c で C のコードに変換し、PyTorch と出力が一致するか検査してから生成
  node.hpp     io.yaml の信号を購読・配信するノード
  policy.hpp   受信した値 → x → model::forward() → y → 送信
  model.c      モデルの計算と重み（onnx2c が生成した C のコード）
  model.hpp    model.c を C++ から呼ぶ model::forward()
```

S1 の上では Python も PyTorch も動きません。そこで、学習したモデルを ONNX（モデルの計算と重みを 1 つのファイルにまとめる標準形式）に書き出し、PC の上で OSS の [onnx2c](https://github.com/kraiskil/onnx2c) を使って C のコードに変換します。変換後のコードが使うのは C の数学関数だけなので、ロボットに追加のライブラリは要りません。

この手順では、空のひな形から始めて、次のモデルを自分で書き、学習し、C++ アプリにして SIM で動かすところまでを通します。車輪、ジンバル、LED の 3 つを 1 つのモデルで同時に動かす例です。書くコードはすべてこの手順に載せてあるので、そのまま写せば最後まで進めます。途中でうまくいかなかった点と、その直し方も「うまくいかなかった点と直し方」にまとめてあります。

| 項目 | この手順で作るもの |
|---|---|
| 課題 | 出発点の 1.5 m 前まで走って止まる。その間、ジンバルは止まる位置（ゴール）の床に向け続ける。LED は、動き出しは緑、走っている間は青、止まったら赤にする |
| モデルの入力（5 個） | 車体の位置 x、y と向き（`/odom`）、ジンバルのヨー角とピッチ角（`/joint_states` の 5 番目と 6 番目） |
| モデルの出力（9 個） | 車輪 4 個の角速度（`/sdk/cmd_wheels`）、ジンバルのヨーとピッチの角速度（`/cmd_gimbal`）、LED の赤・緑・青（`/leds/color`） |
| モデルの形 | 特徴 8 → 隠れ層 24（tanh）→ 隠れ層 24（tanh）→ 車輪 4、ジンバル 2、LED 3 の 3 つの出力層。重みは 1,041 個 |
| 学習の方法 | PPO（勾配を使う強化学習の方法）。平面シミュレーターで 300 回、続けて物理シミュレーターで仕上げ |
| 名前 | 学習用プロジェクト `mystop`、C++ アプリ `mystopapp` |

LED の規則は、ゴールまでの距離で決めています。出発点はゴールから 1.5 m なので、1.3 m より遠い間（最初の 0.2 m）が「動き出し」、0.05 m 以内が「止まった」です。

自分の課題に取り組むときは、同じ順で、入出力、モデル、報酬を自分のものに置き換えます。

### ひな形を作る

```bash
s1 project new mystop --training
```

```text
/robo-dev-env/workspace/s1/training/mystop/
├── README.md        このフォルダの使い方と制約
├── io.yaml          使う信号と、モデルの入出力
├── training.json    学習の設定
└── project.json     種類の記録
```

この時点では、モデルや学習のコードはまだありません。動くサンプル一式から始めたい場合は、`s1 project new 名前 --training --example goal` で作ると、目標点へ向かう小さなモデルの io.yaml、model.py、train.py が入っていて、そのまま `s1 train` できます。

### モデルの入出力を決める

VS Code で **workspace → s1 → training → mystop → io.yaml** を開き、3 か所を編集して保存します。

1. `inputs:` の下の `pose` と `joints` の行から、行頭の `# ` を外します（字下げの空白 2 個は残します）。
2. `outputs:` の下の `wheel_rates`、`gimbal`、`led_color` の行から、行頭の `# ` を外します。
3. 末尾の `model:` を、下のとおりに書き換えます。

編集後は、`# ` で始まらない行が次のようになります（行の右側の説明は省いています）。

```yaml
robot: s1

inputs:
  pose: /odom
  joints: /joint_states

outputs:
  wheel_rates: /sdk/cmd_wheels
  gimbal: /cmd_gimbal
  led_color: /leds/color

timers:
  control: 50

model:
  inputs:
    - pose.pose.pose.position.x
    - pose.pose.pose.position.y
    - pose.pose.pose.orientation.yaw
    - joints.position.4
    - joints.position.5
  outputs:
    - wheel_rates.data.0
    - wheel_rates.data.1
    - wheel_rates.data.2
    - wheel_rates.data.3
    - gimbal.yaw_speed
    - gimbal.pitch_speed
    - led_color.r
    - led_color.g
    - led_color.b
  timeout_ms: {pose: 200, joints: 200}
```

| 項目 | 書き方 |
|---|---|
| `model.inputs`、`model.outputs` | 「信号名.メッセージのフィールド」。ここに書いた順が、モデルの入力 `x` と出力 `y` の並びになります。1 行に `[a, b]` と並べても、この例のように 1 個ずつ `- ` で書いても同じです |
| 配列 | 最後に `.番号` を付けます（例 `wheel_rates.data.0`） |
| `orientation.yaw` | 四元数からヨー角 rad を SDK が計算して渡します（入力だけ） |
| `timeout_ms` | 書いた入力がこの時間より古いと、アプリは推論をやめて速度 0 を 1 回送り、送信をやめます。`default` はほかの入力すべての既定値です。`s1 project new 名前 --training` のひな形は `timeout_ms: {default: 200}` で、どの入力も 200 ms より古いか未受信なら止まります。200 ms なのは、S1 の SIM の目標到達試験（`s1 sim`）が、オドメトリが止まってから 300 ms 以内に速度 0 になることを求めるためです（500 ms では不合格）。目標（`target`）などの入力も同じ時間で止まるので、配信元はくり返し送ります（試験側は 50 ms ごとに送ります）。`timeout_ms` を書かなかった入力（`default` もない場合）は、最後に届いた値を使い続けます。Microduck のひな形は `default: 500` です |
| `timers` | アプリのタイマー。「関数名: 周期 ms」。学習済みモデルを使うアプリでは、最初の行の関数がモデルを呼び、その周期（ここでは 50 ms）がモデルを呼ぶ最短の間隔になります。学習には使いません。変更は不要です |
| `model.trigger` | モデルを呼ぶきっかけ（省略可）。省略すると `model.inputs` の最初の `pose` か `odom` を受信したときに呼びます。受信が周期より短い間隔で届くときは間引き、受信が周期の 1.5 倍より遅れている間はタイマーが呼びます（`timeout_ms` の判定はそのままです）。`trigger: timer` と書くと、以前のようにタイマーだけで呼びます |

学習用のシミュレーターで使える信号は、次のとおりです。それ以外の入力（たとえば目標点 `target`）は、train.py から `envs.set()` で与えます。

| 向き | 信号 | 学習用のシミュレーターでの扱い |
|---|---|---|
| 入力 | `pose` | 車体の位置 m、向き、速度 |
| 入力 | `imu` | 角速度 rad/s、加速度 |
| 入力 | `joints` | `position.4` がジンバルのヨー角 rad（左が正）、`position.5` がピッチ角 rad（下が正）。`velocity.4`、`velocity.5` はその角速度。0〜3 番（車輪）は使えません |
| 出力 | `velocity`、`cmd_vel`、`wheel_rates` | 車体を動かします。使えるのはどれか 1 つです。S1 の車輪は ±4 rad/s まで（車輪の半径 0.05 m、車体の前後の長さの半分と左右の幅の半分の和 k = 0.20 m）です。`velocity` と `cmd_vel` では、単独なら `linear.x` と `linear.y` は ±0.2 m/s、`angular.z` は ±1.0 rad/s、組み合わせると \|linear.x\| + \|linear.y\| + 0.2×\|angular.z\| ≤ 0.2 です。`wheel_rates` は ±4 rad/s です。これを超える出力では学習が止まる（`expected four wheel rates in [-4, 4] rad/s`）ので、model.py の区画 `compute` で出力を範囲に収めます（例 `torch.tanh(…) * 0.2`） |
| 出力 | `gimbal` | `yaw_speed`、`pitch_speed`（rad/s）。実機と同じく、合成した速さは 180 度/s まで、ヨーは ±250 度、ピッチは上 35 度から下 20 度までで止まり、指令が 0.3 秒届かないと止まります |
| 出力 | `led_color` | `r`、`g`、`b`（0〜1）。最後に指令した色を `envs.led` で読めます。実機と同じく、0〜1 の外の値を含む指令は無視されます |

### コードを生成する

```bash
s1 project generate mystop
```

```text
  x[0] pose.pose.pose.position.x
  x[1] pose.pose.pose.position.y
  x[2] pose.pose.pose.orientation.yaw
  x[3] joints.position.4
  x[4] joints.position.5
  y[0] wheel_rates.data.0
  y[1] wheel_rates.data.1
  y[2] wheel_rates.data.2
  y[3] wheel_rates.data.3
  y[4] gimbal.yaw_speed
  y[5] gimbal.pitch_speed
  y[6] led_color.r
  y[7] led_color.g
  y[8] led_color.b
更新: model.py train.py
```

io.yaml を検査して `x` と `y` の並びを表示し、model.py と train.py を作ります。SDK が使うクラスと関数の名前と引数、入力を変数に取り出す行、出力を返す行は、io.yaml から自動生成されます。自分で書くのは、`USER CODE BEGIN` から `USER CODE END` までの区画の中だけです。

| ファイル | 自動生成される部分 | 自分で書く区画 |
|---|---|---|
| model.py | `class Model(torch.nn.Module)` と `forward(self, x)` の定義、`x` を変数に取り出す行、出力の変数をまとめて返す行 | `definitions`（import、定数）、`layers`（層を作る）、`compute`（計算の中身） |
| train.py | `train(run)` と `evaluate(model, run)` の定義 | `definitions`（課題、報酬、重みの探し方）、`train`、`evaluate`（それぞれの中身） |

入力と出力の変数名は、io.yaml の書き方から決まります。この例では、入力が `pose_x`、`pose_y`、`pose_yaw`、`joints_position_4`、`joints_position_5`、出力が `wheel_rates_data_0`〜`wheel_rates_data_3`、`gimbal_yaw_speed`、`gimbal_pitch_speed`、`led_color_r`、`led_color_g`、`led_color_b` です。各ファイルの先頭に一覧が入ります。あとで io.yaml を変えて実行し直すと、自動生成の部分だけが作り直され、区画の中は残ります。

### モデルを書く

モデルは **model.py** に、PyTorch の `torch.nn.Module` として書きます。前処理、ネットワーク、後処理をすべて区画 `compute` に書き、層の数や形は自由です。ここに書いた計算が、そのままロボットで動きます。

**model.py** を開き、3 つの区画を次の内容に置き換えて保存します。区画の外（`class Model(torch.nn.Module):` の行など）は、そのままにします。

```python
# USER CODE BEGIN definitions
import math

HIDDEN = 24                 # 隠れ層の大きさ
GOAL_X, GOAL_Y = 1.5, 0.0   # 止まる位置 m。odom 座標（出発点の 1.5 m 前）
START = 1.3                 # ゴールまでの距離がこれより遠い間を「動き出し」とする m
STOP = 0.05                 # ゴールからこの距離 m 以内に入ったら車輪を止める
CAMERA = 0.25               # ジンバルの高さ m。床のゴールを見下ろす角度に使う
PITCH_MAX = math.radians(20)  # ジンバルを下に向けられる限界 rad
WHEEL_RATE = 4.0            # 車輪の角速度の上限 rad/s
GIMBAL_RATE = 1.0           # ジンバルの角速度の上限 rad/s
# USER CODE END definitions
```

```python
        # USER CODE BEGIN layers
        self.hidden1 = torch.nn.Linear(8, HIDDEN)       # 特徴 8 → 隠れ層
        self.hidden2 = torch.nn.Linear(HIDDEN, HIDDEN)  # 隠れ層 → 隠れ層
        self.wheels = torch.nn.Linear(HIDDEN, 4)        # 車輪 4 個の角速度
        self.gimbal = torch.nn.Linear(HIDDEN, 2)        # ジンバルのヨーとピッチの角速度
        self.led = torch.nn.Linear(HIDDEN, 3)           # LED の赤・緑・青
        # USER CODE END layers
```

```python
        # USER CODE BEGIN compute
        gimbal_yaw, gimbal_pitch = joints_position_4, joints_position_5
        # 前処理。ゴールを車体から見た位置（前が bx、左が by）と距離にする
        dx, dy = GOAL_X - pose_x, GOAL_Y - pose_y
        c, s = torch.cos(pose_yaw), torch.sin(pose_yaw)
        bx, by = c*dx + s*dy, c*dy - s*dx
        distance = torch.sqrt(bx*bx + by*by + 1e-12)
        scale = torch.clamp(distance, min=0.2)
        look = torch.atan2(by, bx) - gimbal_yaw  # ジンバルから見たゴールの方向 rad（ヨー）
        zero = torch.zeros_like(distance)
        down = torch.clamp(torch.atan2(zero + CAMERA, distance), max=PITCH_MAX)  # 床のゴールを見下ろす角度 rad
        aim = down - gimbal_pitch                # ジンバルのピッチをあとどれだけ下げるか rad
        starting = distance > START  # 動き出し。LED の緑と青の境目
        moving = distance > STOP     # ゴールに着いたら車輪を止める。LED の青と赤の境目
        feature = torch.stack([bx/scale, by/scale, distance/1.5, torch.sin(look), torch.cos(look), aim/PITCH_MAX,
                               torch.where(starting, zero + 1., zero), torch.where(moving, zero + 1., zero)],
                              dim=1)  # 形 (N, 8)
        # ネットワーク。隠れ層 2 段を 3 つの出力の層が共有する
        h = torch.tanh(self.hidden2(torch.tanh(self.hidden1(feature))))
        # 後処理。出力を使える範囲に収める
        wheels = WHEEL_RATE*torch.tanh(self.wheels(h))    # 形 (N, 4)。±4 rad/s
        gimbal = GIMBAL_RATE*torch.tanh(self.gimbal(h))   # 形 (N, 2)。±1 rad/s
        led = torch.sigmoid(self.led(h))                  # 形 (N, 3)。0〜1
        wheel_rates_data_0 = torch.where(moving, wheels[:, 0], zero)
        wheel_rates_data_1 = torch.where(moving, wheels[:, 1], zero)
        wheel_rates_data_2 = torch.where(moving, wheels[:, 2], zero)
        wheel_rates_data_3 = torch.where(moving, wheels[:, 3], zero)
        gimbal_yaw_speed, gimbal_pitch_speed = gimbal[:, 0], gimbal[:, 1]
        led_color_r, led_color_g, led_color_b = led[:, 0], led[:, 1], led[:, 2]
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

    def forward(self, x):                           ← x は形 (N, 5) のテンソル
        pose_x = x[:, 0]                            ← 自動生成。入力を変数に取り出す。形 (N,)
        （残りの入力 4 個も同じ）
        wheel_rates_data_0 = torch.zeros_like(x[:, 0])   ← 自動生成。出力の変数
        （残りの出力 8 個も同じ）
        # USER CODE BEGIN compute
        （自分の計算。出力の変数に結果を入れる）
        # USER CODE END compute
        return torch.stack([wheel_rates_data_0, ...], dim=1)   ← 自動生成。出力をまとめて返す。形 (N, 9)
```

- N は、同時に計算する車体の数です（学習中は並列数、ロボットでは 1）。入力の変数と出力の変数は、形 `(N,)` のテンソルです。層に渡すときは `torch.stack([...], dim=1)` で形 `(N, 個数)` にまとめ、層の出力からは `[:, 番号]` で取り出します。
- 学習する重みは、区画 `layers` で作った層が持っています。この例では 8×24+24、24×24+24、24×4+4、24×2+2、24×3+3 の合計 1,041 個です。隠れ層 2 段は 3 つの出力層が共有しているので、「ゴールまでの距離」のような途中の計算を、車輪、ジンバル、LED のどれもが使えます。

この例のモデルで工夫している点は、次の 3 つです。どれも、ネットワークが学ぶことを減らすためのものです。

| 工夫 | 内容と理由 |
|---|---|
| 前処理で、課題に合った特徴にする | 位置と向きをそのまま入れず、「車体から見たゴールの方向と距離」「ジンバルから見たゴールの方向」に直してから入れています。座標の変換はネットワークに学ばせるより、式で書くほうが確実です。角度は `sin` と `cos` にして、-π と π の境目で値が飛ばないようにしています |
| 規則の境目を特徴に入れる | LED の色は「動き出しの間」「止まったら」という条件で変わります。動き出しかどうか（`starting`）と、止まったかどうか（`moving`）を 0 か 1 の特徴として入れておくと、ネットワークは距離の細かい値から境目を探さなくて済みます |
| 目標との差を特徴に入れる | ジンバルは、ヨーは `look`（ゴールの方向との差）、ピッチは `aim`（見下ろす角度との差）を特徴にしています。差が入力にあれば、ネットワークは「差に応じた速さで動かす」ことだけを学べば済みます |
| 確実に守らせたいことは後処理に書く | 「ゴールに着いたら車輪を止める」は、`torch.where(moving, ..., zero)` で後処理に書いています。学習に任せると、止まる位置の近くで小さく動き続けることがあります。必ず守らせたい決まりは式で書き、学習には「どう近づくか」だけを任せます。出力の範囲（車輪 ±4 rad/s、ジンバル ±1 rad/s、LED 0〜1）も、`tanh` と `sigmoid` で後処理として収めています |

ロボットで動く C のコードは、このファイルから自動で作られます。そのために、区画 `compute` には次の決まりがあります。

| 決まり | 理由と書き方 |
|---|---|
| テンソルの値による `if` を書かない | ONNX への書き出しは `forward()` を 1 回実行して、通った計算だけを記録します。`if distance > 0.05:` と書くと、その 1 回で通った側だけがロボットで動きます。値による分岐は `torch.where(条件, 真のときの値, 偽のときの値)` で書きます |
| 計算は `torch` の関数で書く | テンソルを `float()` や numpy に直すと、その値が定数として記録されます。`math.pi` のような定数は使えます |
| 前回の値を覚えない | 入力だけから出力が決まる計算にします（RNN などは使えません）。覚えたい値は入力に加えます。この例の LED の規則を「時間」ではなく「ゴールまでの距離」で決めているのは、このためです |
| ONNX と onnx2c が扱える演算を使う | `Linear`、`tanh`、`relu`、`sigmoid`、`sin`、`cos`、`atan2`、`sqrt`、`abs`、`exp`、`clamp`、`where`、四則演算、`stack`、`cat` などは使えます。確認済みの一覧はプロジェクトの README.md にあります。使えない演算があると、`s1 train` の最後にエラーで知らされます |

### 学習の方法を書く

**train.py** に、課題（試行の条件）、報酬、重みの探し方を書きます。`s1 train` は `train(run)` を呼び、返された学習済みの `Model` を保存します。その前に `evaluate(model, run)` を呼び、返された成績を記録します。この 2 つの関数の定義は自動生成されていて、自分で書くのは中身と、そこから使う関数です。

学習は、複数の車体を同時に進めて行います。`run.envs()` が返す `envs` は、並列数（training.json の `parallel`。初期値は 16）ぶんの車体をまとめて扱う環境で、値はどれも「車体ごとに 1 行」の numpy の配列です。たとえば `envs.observe()` は形 (16, 5)、`envs.x` は長さ 16 の配列、`envs.led` は形 (16, 3) になります。報酬も、車体ごとの値を配列で計算します。`run.envs(tensors=True)` で作ると、同じ値が PyTorch のテンソル（`run.torch_device` の上）になります（使い分けは [04 の GPU と CPU を選ぶ](04-isaac.md#gpu-と-cpu-を選ぶ)。この章の例とサンプルは numpy の配列で書いています）。

生成された train.py には、重みの数が少ないモデル向けの探し方（交差エントロピー法）が入っています。この例のモデルは重みが約 1,000 個あり、その方法では学習しきれなかったので、勾配を使う PPO に書き換えます（経緯は「うまくいかなかった点と直し方」にあります）。**train.py** を開き、3 つの区画を、生成された内容ごと次の内容に置き換えて保存します。

```python
# USER CODE BEGIN definitions
from model import GOAL_X, GOAL_Y, START, STOP, CAMERA, PITCH_MAX, WHEEL_RATE, GIMBAL_RATE

DT = 0.2         # モデルを呼ぶ間隔 s
DURATION = 14.0  # 1 試行の最長時間 s
STEPS = round(DURATION/DT)
TURN = 2.0       # 車体が 1 rad 回るごとの減点
AIM = 2.0        # 評価では、出発からこの時間まではジンバルを向ける時間として誤差を数えない s
MARGIN = 0.05    # 学習では、ジンバルのずれがこの値 rad（合格の 0.1 rad の半分）を超えたぶんを重く減点する
EVALUATION_ENGINE = None  # 評価に使うシミュレーター。None は学習したもの（training.json の engine）、'planar' は平面
GREEN, BLUE, RED = np.array([0., 1., 0.]), np.array([0., 0., 1.]), np.array([1., 0., 0.])
# 出力 9 個（車輪 4、ジンバル 2、LED 3）の大きさを ±1 程度にそろえる係数と、機体に渡せる範囲
SCALE = np.array([WHEEL_RATE]*4 + [GIMBAL_RATE]*2 + [1.]*3, dtype=np.float32)
LOW = np.array([-WHEEL_RATE]*4 + [-GIMBAL_RATE]*2 + [0.]*3, dtype=np.float32)
HIGH = np.array([WHEEL_RATE]*4 + [GIMBAL_RATE]*2 + [1.]*3, dtype=np.float32)
torch.set_num_threads(1)  # CPU で計算するとき、小さなモデルは 1 スレッドのほうが速い


def tasks(rng, count):
    """count 台ぶんの試行の条件。出発点を少しずらし、車体の向きも変える。
    半分の車体は道の途中から始めて、ゴールの近くと止まったあとの場面を増やす。"""
    x = np.where(rng.random(count) < 0.5, rng.uniform(-0.1, 0.1, count), rng.uniform(0.1, 1.4, count))
    return dict(x=x, y=rng.uniform(-0.1, 0.1, count), yaw=rng.uniform(-0.6, 0.6, count))


def distance(envs):
    """ゴールまでの距離 m。"""
    return np.hypot(GOAL_X - envs.x, GOAL_Y - envs.y)


def led_target(d):
    """LED の規則。動き出しは緑、走っている間は青、止まったら赤。形 (車体の数, 3)。"""
    d = d[:, None]
    return np.where(d > START, GREEN, np.where(d > STOP, BLUE, RED))


def gimbal_error(envs):
    """ジンバルがゴールを向く角度からのずれ rad（ヨーとピッチの合計）。"""
    d = distance(envs)
    bearing = np.arctan2(GOAL_Y - envs.y, GOAL_X - envs.x) - envs.yaw   # 車体から見たゴールの方向
    yaw = bearing - envs.gimbal_yaw
    yaw = np.abs(np.arctan2(np.sin(yaw), np.cos(yaw)))*(d > 0.1)        # ゴールの上では方向が決まらない
    pitch = np.minimum(np.arctan2(CAMERA, d), PITCH_MAX)          # 床のゴールを見下ろす角度（下が正）
    return yaw + np.abs(pitch - envs.gimbal_pitch)


def turned(envs, conditions):
    """車体の向きが、出発のときからどれだけ変わったか rad。"""
    turn = envs.yaw - conditions['yaw']
    return np.abs(np.arctan2(np.sin(turn), np.cos(turn)))


def reward(envs, previous, previous_yaw):
    """1 ステップの報酬。previous は 1 ステップ前のゴールまでの距離、previous_yaw は 1 ステップ前の車体の向き。"""
    d = distance(envs)
    step = DT/DURATION
    move = (previous - d)/1.5 - step*np.minimum(d/1.5, 1.)          # 近づいたぶん。遠いままなら減点
    error = gimbal_error(envs)
    look = -2.*step*(error + 4.*np.maximum(error - MARGIN, 0.))      # ジンバルのずれを減点。MARGIN を超えたぶんは 5 倍
    light = -4.*step*np.abs(envs.led - led_target(d)).mean(axis=1)  # LED の色が規則と違うと減点
    turn = envs.yaw - previous_yaw
    turn = -TURN*np.abs(np.arctan2(np.sin(turn), np.cos(turn)))        # このステップで車体が回ったぶんを減点
    return move + look + light + turn


class Critic(torch.nn.Module):
    """学習のときだけ使う。いまの状態から、このあと得られる報酬の合計を予想する（ロボットには載らない）。"""
    def __init__(self):
        super().__init__()
        self.net = torch.nn.Sequential(torch.nn.Linear(7, 64), torch.nn.Tanh(), torch.nn.Linear(64, 64),
                                       torch.nn.Tanh(), torch.nn.Linear(64, 1))

    def forward(self, x, time):
        # モデルの入力 5 個（位置は m、角度は rad）に、sin と cos に直した向きと経過時間を足す
        feature = torch.stack([x[:, 0], x[:, 1], torch.sin(x[:, 2]), torch.cos(x[:, 2]), x[:, 3], x[:, 4], time], dim=1)
        return self.net(feature)[:, 0]


def rollout(model, envs, conditions, noise=None, rng=None):
    """全部の車体で同時に 1 試行ずつ走らせ、記録を返します。
    noise（出力ごとの標準偏差）を渡すと、モデルの出力にばらつきを足して、いろいろな動きを試します。"""
    envs.reset(conditions['x'], conditions['y'], conditions['yaw'])
    count = envs.count
    device = next(model.parameters()).device   # モデルが置かれている装置（CPU か GPU）
    active = np.ones(count, dtype=bool)    # 壁に当たっていない車体
    arrived = np.zeros(count, dtype=bool)
    xs, actions, rewards, alive = [], [], [], []
    light, look = np.zeros(count), np.zeros(count)
    first, first_steps = 0., 0   # 動き出しの間だけの LED の色の差
    previous, previous_yaw = distance(envs), envs.yaw.copy()
    for index in range(STEPS):
        x = envs.observe()
        with torch.no_grad():
            action = model(torch.from_numpy(x).to(device)).cpu().numpy()/SCALE   # ±1 程度にそろえた出力
        if noise is not None:
            action = action + noise*rng.standard_normal(action.shape).astype(np.float32)
            action[:, :4] *= (previous > STOP)[:, None]         # 止まったあとの車輪は揺らさない
        command = np.clip(action*SCALE, LOW, HIGH)              # 機体に渡せる範囲に収める
        command[~active] = 0.
        envs.act(command)
        envs.step(DT)
        d = distance(envs)
        r = reward(envs, previous, previous_yaw)
        r += 1.*(~arrived & (d <= STOP))   # 到着の加点（1 回だけ）
        r -= 2.*envs.contact               # 壁に当たったら減点して、その車体の試行を終える
        xs.append(x); actions.append(action); rewards.append(r*active); alive.append(active.copy())
        arrived |= active & (d <= STOP)
        active &= ~envs.contact
        wrong = np.abs(envs.led - led_target(d)).mean(axis=1)
        light += wrong
        first, first_steps = first + wrong[d > START].sum(), first_steps + int((d > START).sum())
        if index*DT >= AIM:
            look += gimbal_error(envs)
        previous, previous_yaw = d, envs.yaw.copy()
    envs.stop()
    return dict(x=np.stack(xs), action=np.stack(actions), reward=np.stack(rewards).astype(np.float32),
                alive=np.stack(alive), arrived=arrived & active, distance=distance(envs),
                light=light/STEPS, look=look/(STEPS - round(AIM/DT)),
                turn=turned(envs, conditions), first=first/max(1, first_steps))


def improve(model, critic, optimizer, data, noise, rng, epochs=8, batch=512, gamma=0.99, lam=0.95, clip=0.2, limit=0.02):
    """PPO。rollout の記録から、よかった動きの確率を上げる向きにモデルの重みを少し動かします。"""
    steps, count = data['reward'].shape
    device = next(model.parameters()).device                # 記録を、モデルと同じ装置（CPU か GPU）に置く
    x = torch.from_numpy(data['x']).to(device)              # 形 (ステップ数, 車体の数, 入力数)
    action = torch.from_numpy(data['action']).to(device)
    alive = torch.from_numpy(data['alive']).to(device)
    time = (torch.arange(steps, dtype=torch.float32, device=device)/steps)[:, None].expand(steps, count)
    scale = torch.from_numpy(SCALE).to(device)
    with torch.no_grad():
        value = critic(x.reshape(-1, x.shape[-1]), time.reshape(-1)).reshape(steps, count)
        old = torch.distributions.Normal(model(x.reshape(-1, x.shape[-1]))/scale, noise)
        old_logp = old.log_prob(action.reshape(-1, action.shape[-1])).sum(dim=1)
    # 実際に得た報酬が critic の予想よりどれだけよかったか（advantage）を、後ろのステップから求める（GAE）
    reward = torch.from_numpy(data['reward']).to(device)
    advantage = torch.zeros(steps, count, device=device)
    following, next_value = torch.zeros(count, device=device), torch.zeros(count, device=device)
    for t in reversed(range(steps)):
        delta = reward[t] + gamma*next_value - value[t]
        following = delta + gamma*lam*following
        following, next_value = following*alive[t], value[t]*alive[t]   # 試行が終わった車体は 0
        advantage[t] = following
    target = (advantage + value).reshape(-1)
    keep = alive.reshape(-1).nonzero()[:, 0]                # 試行が続いていたステップだけを使う
    flat_x, flat_time, flat_action = x.reshape(-1, x.shape[-1]), time.reshape(-1), action.reshape(-1, action.shape[-1])
    advantage = advantage.reshape(-1)
    advantage = (advantage - advantage[keep].mean())/(advantage[keep].std() + 1e-8)
    for _ in range(epochs):
        order = keep[torch.from_numpy(rng.permutation(len(keep))).to(device)]
        for start in range(0, len(order), batch):
            rows = order[start:start+batch]
            now = torch.distributions.Normal(model(flat_x[rows])/scale, noise)
            # モデルの出力が、ばらつきの幅に比べて大きく変わったら、この回の更新を終える（変えすぎを防ぐ）
            if ((now.mean - old.mean[rows])**2).sum(dim=1).mean()/(2*noise**2) > limit:
                return
            ratio = (now.log_prob(flat_action[rows]).sum(dim=1) - old_logp[rows]).exp()
            gain = torch.minimum(ratio*advantage[rows], ratio.clamp(1-clip, 1+clip)*advantage[rows]).mean()
            error = (critic(flat_x[rows], flat_time[rows]) - target[rows]).pow(2).mean()
            optimizer.zero_grad()
            (-gain + 0.5*error).backward()
            optimizer.step()


def learn(run, model, critic, envs, iterations, rate, noise, rng):
    """rollout と improve をくり返します。1 回ごとに、条件の違う試行を envs.count 台で同時に走らせます。
    noise は出力に足すばらつきの大きさ（最初, 最後）。はじめは大きく試し、だんだん小さくします。"""
    optimizer = torch.optim.Adam([*model.parameters(), *critic.parameters()], lr=rate)
    for iteration in range(iterations):
        spread = noise[0] + (noise[1] - noise[0])*iteration/max(1, iterations - 1)
        for group in optimizer.param_groups:
            group['lr'] = rate*spread/noise[0]  # ばらつきを小さくするのに合わせて、重みを動かす幅も小さくする
        data = rollout(model, envs, tasks(rng, envs.count), noise=spread, rng=rng)
        improve(model, critic, optimizer, data, spread, rng)
        run.log(iteration=iteration+1, engine=envs.engine, parallel=envs.count,
                mean_return=float(data['reward'].sum(axis=0).mean()), arrived=int(data['arrived'].sum()),
                noise=round(spread, 3), led_error=float(data['light'].mean()), gimbal_error=float(data['look'].mean()))
# USER CODE END definitions
```

```python
    # USER CODE BEGIN train
    torch.manual_seed(run.seed)
    rng = np.random.default_rng(run.seed)
    model, critic = Model().to(run.torch_device), Critic().to(run.torch_device)  # device が gpu なら GPU に置く
    learn(run, model, critic, run.envs('planar', 64), iterations=300, rate=1e-3, noise=(0.3, 0.05), rng=rng)
    if run.engine != 'planar':  # 物理シミュレーターで仕上げる
        learn(run, model, critic, run.envs(), run.physics_generations, rate=2e-4, noise=(0.05, 0.05), rng=rng)
    return model
    # USER CODE END train
```

```python
    # USER CODE BEGIN evaluate
    engine = EVALUATION_ENGINE or run.engine   # 学習したシミュレーターの車体 32 台で試す
    envs = run.envs(engine, 32)
    result = rollout(model, envs, tasks(np.random.default_rng(20261216), envs.count))
    good = result['arrived'] & (result['light'] < 0.1) & (result['look'] < 0.1)
    return dict(engine=engine, episodes=envs.count, successes=int(good.sum()), arrived=int(result['arrived'].sum()),
                mean_distance_m=float(result['distance'].mean()), mean_led_error=float(result['light'].mean()),
                start_led_error=float(result['first']),
                mean_gimbal_error_rad=float(result['look'].mean()),
                mean_turn_rad=float(result['turn'].mean()))
    # USER CODE END evaluate
```

`import numpy as np`、`import torch`、`from model import Model` は、区画の外に自動生成されています。

| 関数 | 内容 |
|---|---|
| `tasks()` | 車体の台数ぶんの試行の条件。出発点と最初の向きを乱数で決めます。半分の車体は道の途中から始めます |
| `led_target()`、`gimbal_error()`、`turned()` | 報酬と評価に使う量。LED の規則どおりの色、ジンバルの向きのずれ、車体の向きの変化 |
| `reward()` | 1 ステップごとの報酬（車体ごとの配列）。決め方は次の「報酬を設計する」で説明します |
| `Critic` | 学習のときだけ使う、もう 1 つの小さなネットワーク。いまの状態から、このあと得られる報酬の合計を予想します。ロボットには載りません |
| `rollout()` | 全部の車体で同時に 1 試行ずつ走らせて、入力、出力、報酬を記録します。`noise` を渡すと、モデルの出力にばらつきを足して、少しずつ違う動きを試します |
| `improve()` | PPO の計算。`rollout()` の記録から、モデルと `Critic` の重みを少し動かします |
| `learn()` | `rollout()` と `improve()` を決めた回数くり返します |
| `train()` | `Model` と `Critic` を作って `run.torch_device`（training.json の device で決まる装置）に置き、まず軽い平面シミュレーターの 64 台で 300 回、続けて物理シミュレーターで `physics_generations` 回学習して、その `Model` を返します |
| `evaluate()` | 学習したシミュレーター（training.json の engine）の車体 32 台で、ばらつきを足さずに 1 回ずつ試し、成功の条件を満たした台数を数えます。`EVALUATION_ENGINE = 'planar'` にすると、速い平面シミュレーターで数えます |

PPO は、次の考え方で重みを動かします。

1. モデルの出力にばらつき（正規分布の乱数）を足して走らせます。同じ状態でも、少しずつ違う動きが試されます。
2. `Critic` の予想より報酬が多かった動きは「よかった動き」、少なかった動きは「悪かった動き」です。この差を advantage と呼びます。
3. よかった動きが出やすく、悪かった動きが出にくくなる向きに、モデルの重みを勾配で動かします。同時に、`Critic` の予想を実際の報酬に近づけます。
4. 1 回の更新でモデルを変えすぎると、せっかく覚えた動きが壊れます。PPO は、更新の前後で動きの出やすさの比が 0.8〜1.2 倍を超えるぶんを、得として数えません（`clip=0.2`）。この例ではさらに、モデルの出力がばらつきの幅に比べて大きく変わったら、その回の更新を打ち切ります（`limit=0.02`）。

ばらつきの大きさ（`noise`）は、学習の初めは 0.3、終わりは 0.05 と、回を追って小さくしています。初めは大きく試して良い動きを探し、終わりは小さくして動きを仕上げます。重みを動かす幅（学習率）も、ばらつきに合わせて小さくしています。値は、出力を ±1 の範囲にそろえた単位（`SCALE` で割った値）です。車輪なら 0.3 は 1.2 rad/s に当たります。

train.py から使えるものは次のとおりです。`envs` の値は、どれも車体ごとに 1 行の配列です。

| 使えるもの | 内容 |
|---|---|
| `run.envs()`、`run.envs('planar')` | 選んだ物理シミュレーターの車体を並列数ぶん同時に進める環境、軽い平面シミュレーターの環境。`run.envs('planar', 64)` のように台数を指定することもできます |
| `run.parallel` | 並列数（training.json の `parallel`） |
| `envs.count` | 車体の数 |
| `envs.reset(x, y, yaw)` | 試行の開始位置 m と向き rad。数値 1 個か、長さ `envs.count` の配列。ジンバルは正面に戻り、LED は起動時の色に戻ります |
| `envs.set('target', x=..., y=...)` | 学習用のシミュレーターが作らない入力を与える（この例では使いません） |
| `envs.observe()`、`envs.act(y)`、`envs.step(dt)` | モデルの入力 `x`（形 (車体の数, 入力数)）を得る、出力 `y`（形 (車体の数, 出力数)）を機体に与える、全部の車体を `dt` 秒進める |
| `envs.x`、`envs.y`、`envs.yaw` | 車体の位置 m と向き rad（長さ `envs.count` の配列）。報酬に使えます |
| `envs.gimbal_yaw`、`envs.gimbal_pitch` | ジンバルのヨー角（左が正）とピッチ角（下が正）rad |
| `envs.led` | 最後に指令した LED の色。形 (車体の数, 3)。赤・緑・青の順で 0〜1 |
| `envs.contact` | このステップで壁に当たった車体が `True` の配列 |
| `run.envs(tensors=True)` | 値が PyTorch のテンソル（`run.torch_device` の上）の環境。`envs.observe()` が float32 のテンソルを返し、`envs.act()` はテンソルを受け取り、`envs.x` などもテンソルです。`envs.device` が装置です |
| `run.randomize(...)`、`run.envs(randomize=...)` | 観測の雑音、出力の遅れ、摩擦・質量・駆動力のばらつきを入れる（「ばらつきを入れて学習する」）。`randomize=False` の環境には入りません |
| `run.torch_device` | モデルを置く装置（`torch.device`）。`Model().to(run.torch_device)` のように使います。実際に使う装置（`run.device`）が gpu のとき GPU、cpu のとき CPU です |
| `run.seed`、`run.physics_generations` | 乱数の初期値、training.json の値 |
| `run.log(...)` | metrics.jsonl に 1 行記録 |

ジンバルと LED は、どのシミュレーターでも同じ計算（指令された角速度を足していく、指令された色を覚える）で動きます。車体を 1 台だけ動かす `run.env()` もありますが、ジンバルと LED を使うモデルは `run.envs()` で学習します。

### 報酬を設計する

報酬は、「どの動きが良いか」を比べるための点数です。PPO は、報酬の合計が増える向きにモデルを変えるだけなので、モデルは報酬に書いたことしか学びません。次の順で決めます。

**1　成功の条件を先に数値で決める**　報酬より先に、「できた」と言える条件を決めて `evaluate()` に書きます。この例では、次の 3 つをすべて満たすことです。報酬の合計は目安でしかないので、学習がうまくいったかどうかは、この成功数で判断します。

| 条件 | 数値 |
|---|---|
| ゴールに着いて止まる | 壁に当たらず、ゴールから 0.05 m 以内に入る |
| LED が規則どおり | 規則の色との差（赤・緑・青の差の平均）の、1 試行の平均が 0.1 未満。動き出しの間だけの差（`start_led_error`）も別に記録します |
| ジンバルがゴールを向く | 向きのずれ（ヨーとピッチの合計）の平均が 0.1 rad 未満。出発から 2 秒は、ジンバルを向ける時間として数えません |

**2　報酬に使える量を確かめる**　報酬は、モデルの入力に限らず、シミュレーターが知っている値を使って構いません。

| 量 | 書き方 |
|---|---|
| 車体の位置 m、向き rad | `envs.x`、`envs.y`、`envs.yaw` |
| ジンバルの角度 rad | `envs.gimbal_yaw`、`envs.gimbal_pitch` |
| LED の色 | `envs.led` |
| このステップで壁に当たったか | `envs.contact` |
| モデルが見ている入力 | `envs.observe()`（列は io.yaml の `model.inputs` の順） |
| モデルが出した指令 | `rollout()` の中の `command` |
| 経過時間 | `rollout()` のループの回数 × `DT` |

どれも車体ごとの配列なので、`if` の代わりに `np.where(条件, 真のときの値, 偽のときの値)` を使います。

**3　主目的は、毎ステップの「近づいたぶん」で与える**　成功したときだけ加点する報酬（疎な報酬）にすると、学習の初めはどの動きも 0 点で差が付かず、学習が進みません。目的にどれだけ近づいたかを毎ステップ点数にします（密な報酬）。この例の `move` がそれで、1 ステップでゴールに近づいた距離を 1.5 m で割って足します。出発点からゴールまで進むと、合計がちょうど 1 になります。さらに、ゴールから遠い間は毎ステップ少し減点しているので、速く着くほど合計が高くなります。

**4　ほかの目的は、同じ物差しにそろえて足す**　この例の報酬は、4 つの項の合計です。どの項も、係数を掛ける前の 1 試行の合計が ±1 程度になるようにしてあります。毎ステップ引く項には `step = DT/DURATION` を掛けて、「1 試行のあいだずっと最悪だったら −1」にしています。物差しがそろっていると、係数がそのまま「どれを重く見るか」になります。

| 項 | 式 | 1 試行の合計の目安 | 係数と理由 |
|---|---|---|---|
| `move` | 近づいた距離 / 1.5 − `step` × 残りの距離 / 1.5 | ゴールまで進むと +1 | 1。主目的 |
| `look` | −`step` ×（ジンバルの向きのずれ rad ＋ 4 × `MARGIN` を超えたぶん） | ずっと 1 rad ずれていると約 −4.8 | 2。1 では、乱数によってジンバルの精度が揃わなかったため。`MARGIN`（0.05 rad）を超えたぶんを重くするのは、合格の基準 0.1 rad より厳しい目標で学習させるため（「うまくいかなかった点と直し方」の 9） |
| `light` | −`step` × LED の色の差（0〜1） | ずっと違う色だと −1 | 4。色の差は、灰色のような中間の色でも 0.5 程度にしかならず、他の項より小さくなりやすいため |
| `turn` | −このステップで車体が回った角度 rad | 合計 1 rad 回ると −1 | 2（`TURN`）。回ったぶんだけ、その場で減点します |

**5　報酬は、そのステップの状態と動きだけで決まる量にする**　`turn` は「出発のときの向きからの変化」ではなく、「このステップで回った角度」で減点しています。モデルも `Critic` も、入力に出発のときの向きを持っていません。出発のときの向きで報酬を決めると、同じ入力でも車体によって報酬が違うことになり、`Critic` が予想を立てられず、学習が不安定になります（「うまくいかなかった点と直し方」の 6）。1 ステップ前の値との差は、`rollout()` で覚えておいて `reward()` に渡します。

**6　1 回きりの出来事は、その場で加点・減点する**　ゴールに初めて入ったステップで +1、壁に当たったステップで −2 を足し、壁に当たった車体の試行はそこで打ち切ります。毎ステップの報酬が負のときは、早く打ち切られたほうが合計が高くなるので、打ち切りに減点がないと「わざと壁に当たる」動きを覚えてしまいます。減点は、進まずに最後まで過ごした場合の `move` の合計（−1）より大きくします。

**7　試行の条件を広く取る**　`tasks()` が作る条件の範囲でしか、モデルは試されません。この例では、出発点を ±0.1 m、最初の向きを ±0.6 rad の範囲でずらしています。また、半分の車体は道の途中（ゴールの 0.1〜1.4 m 手前）から始めます。出発点からだけ始めると、ゴールの近くや止まったあとの場面は 1 試行の最後にしか現れず、そこでの動き（LED を赤にする、ジンバルを真下近くに向ける）を学ぶ機会が少なくなるためです。

**8　報酬に書いていないことは、守られないと考える**　学習のあとは、成功数だけでなく、実際の動きを見ます。この例では、最初は `turn` の項がなく、成功数は 32 台すべてでしたが、車体が走りながら平均 1.8 rad（約 100 度）回っていました。ゴールに着くこと、ジンバルを向けること、LED の色は報酬にあっても、「まっすぐ走る」はどこにも書いていなかったからです。気になった点は、1 つずつ項を足して直します。

学習のあと、次の 3 つを見ます。

| 見るもの | 場所 | 読み方 |
|---|---|---|
| 学習の推移 | `metrics.jsonl` の `mean_return`、`arrived`、`led_error`、`gimbal_error` | `mean_return`（報酬の合計の平均）が回を追って上がり、`arrived`（着いた台数）が車体の数に近づけば進んでいます。途中で `arrived` が大きく減るときは、ばらつき（`noise`）が大きすぎます |
| 成功数 | `manifest.json` の `evaluation` | 報酬は上がるのに成功数が増えないときは、報酬が目的とずれています。どの条件で落ちているかを `mean_led_error` などで確かめ、その項の係数を上げます |
| 実際の動き | `s1 sim アプリ名 --live` | 回る、振動する、遠回りする、といった成功数に表れない問題を見つけて、項を足します |

学習は乱数を使うので、`--seed` を変えて 3 回以上試し、どの回でも成功数が揃うことを必ず確かめてください。この例も、最初に試した乱数ではすべて成功していたのに、乱数を変えると成功数が 8 台まで落ちました。報酬を変えたら、新しい名前のプロジェクトにファイルをコピーして学習し直します。

### 学習する

**training.json** は、初回は初期値のまま進めてください。

| 設定 | 意味 | コマンドで指定する場合 |
|---|---|---|
| engine | 物理シミュレーター。mujoco、isaac、または planar（平面シミュレーターだけで学習） | `--engine mujoco` |
| seed | 乱数の初期値。0 以上の整数 | `--seed 43` |
| physics_generations | train.py に `run.physics_generations` として渡る整数。この例では物理シミュレーターで学習する回数 | `--physics-generations 3` |
| parallel | 並列数。`run.envs()` が同時に進める車体の数。mujoco と isaac は 1〜4096、planar は 1〜1048576 の整数 | `--parallel 16` |
| device | 計算に使う装置。auto（初期値）、cpu、gpu（NVIDIA GPU）。auto は、シミュレーターと並列数から速いほうを選び、選んだ装置と理由を最初に表示します（測った結果、いまの例題ではほぼ CPU になります）。gpu のときは、Isaac の物理計算と、`run.torch_device` に置いたモデルの計算を GPU で行います。GPU が使えない環境では自動で CPU に切り替わり、その旨が表示されます。MuJoCo の物理計算は常に CPU です。詳しくは [04](04-isaac.md) にあります | `--device cpu` |
| randomize | 省略可。学習の環境に入れるばらつき（次の「ばらつきを入れて学習する」）。書かなければ、ばらつきのない今までどおりの学習です | なし（training.json に書く） |
| pass | 省略可。合格の条件。`evaluate()` が返す dict のキーと、その下限 `min` または上限 `max`（例 `{"min": {"successes": 30}}`）。満たさない学習結果は `.failed-日時` を付けた名前（`mystop.failed-日時`）に移され、そこからはアプリを作れません（`--from` が断ります）。中身を確かめてから、同じ名前で学習し直せます | なし（training.json に書く） |

```bash
s1 train mystop
```

優先順位はコマンドのオプション、[s1 config の保存値](../config.md)、training.json の順です。選んだシミュレーターのコンテナの中で、このプロジェクトの train.py が実行されます。Isaac でも同じ train.py がそのまま動きます。Isaac を使う場合は、先に [04 の GPU と利用条件](04-isaac.md) を読んでください。この例を Isaac で学習する手順も 04 にあります。

並列数を増やすと、1 回の更新に使う試行が増えて学習が安定し、そのぶん計算は増えます。同時に進める方法は、シミュレーターごとに違います。

| シミュレーター | 同時に進める方法 | 並列数の目安 |
|---|---|---|
| 平面（`run.envs('planar')`） | 全部の車体を numpy の配列でまとめて計算。device が gpu で、`tensors=True` か 16384 台以上のときは、PyTorch で GPU の上でまとめて計算 | 数千台でも軽い。GPU なら 100 万台まで |
| MuJoCo | CPU のコアごとに別のプロセスで車体を進める | CPU のコア数まではほぼ台数に比例して速くなる。それより多いと、台数に比例して時間が延びる |
| Isaac | 1 つのシーンに全部の車体を置き、1 回の物理計算でまとめて進める（CPU または GPU） | 数百〜数千台 |

Intel Core i7-14700K の PC では、この例の学習は約 52 秒で終わりました（平面シミュレーターでの 300 回の更新のあと、MuJoCo の 16 台での仕上げと保存）。最初に「計算に使う装置: cpu（device: auto。…）」のように、使う装置とその理由が表示されます。最後に結果の内容と保存先が表示されます。`evaluation` の `successes` が `episodes` と同じ 32 になっていれば、すべての試行で 3 つの条件を満たしています。

```text
  "evaluation": {
    "episodes": 32,
    "successes": 32,
    "arrived": 32,
    "mean_distance_m": 0.039,
    "mean_led_error": 0.020,
    "start_led_error": 0.058,
    "mean_gimbal_error_rad": 0.011,
    "mean_turn_rad": 0.036
  },
  ...
model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 ...）
学習結果: /robo-dev-env/workspace/s1/results/training/mystop
```

数値は実行のたびに少し変わります。最後の 2 行は、学習したモデルを ONNX に書き出し、C のコードに変換できることまで確かめた、という表示です。初めて実行したときは、onnx2c のビルドに 1〜2 分かかります（インターネット接続が必要です）。model.py に ONNX や onnx2c が扱えない演算があると、ここでエラーになります。その場合は、表示に従って model.py を直し、もう一度 `s1 train mystop` を実行してください。train.py や model.py の誤りで止まったときは、自分のコードの Traceback のあとに「train.py の N 行目（自分のコード）でエラーになりました: …」と表示されるので、その行を直してから、もう一度 `s1 train mystop` を実行します。Ctrl+C で止めると「中断しました」と表示し（終了コード 130）、学習のコンテナも止まります。Docker そのものに接続できないときは「Docker デーモンに接続できません（…）」と表示されます。

```bash
ls /robo-dev-env/workspace/s1/results/training/mystop
s1 project info mystop
```

`metrics.jsonl` に進捗、`manifest.json` に学習条件と成績が残ります。学習したモデルは `model.onnx`（アプリを作るときに使う ONNX 形式）と `model.pt`（PyTorch の重み。Python で読み直すときに使えます）に保存されます。`reference.npz` は検査用の入力 64 組と、そのときの PyTorch の出力です。学習時の io.yaml、model.py、train.py の写しも一緒に保存されます。同じ名前では学習し直せないので、やり直すときは新しい名前でプロジェクトを作り、ファイルをコピーします。コードの誤りなどで学習が途中で失敗した場合は、直してから同じ名前でもう一度実行できます。

### ばらつきを入れて学習する

シミュレーターの車体は、実機より素直です。実機では、床で車輪が滑り、指令は少し遅れて届き、自己位置には誤差があります。学習のときに、こうしたばらつきを車体ごとに乱数で入れておくと、乱れに強いモデルになりやすくなります（ドメインランダム化）。初期設定では何も入れません。そのとき、平面と MuJoCo の学習結果は、この機能を入れる前と 1 ビットも変わりません（Isaac は、壁で止まるように直したぶん動きが変わっています。[04](04-isaac.md)）。

training.json に `randomize` を書くと、`run.envs()` で作るすべての環境に入ります。

```json
{
  "engine": "mujoco",
  "randomize": {
    "observation_noise": 0.02,
    "action_delay": [0, 3],
    "friction": [0.3, 1.0],
    "mass": [0.8, 1.5],
    "drive_force": [0.3, 1.0]
  }
}
```

| 項目 | 意味 | 書き方 |
|---|---|---|
| `observation_noise` | モデルの入力 `x` に足す正規分布の雑音の標準偏差（入力の単位。m や rad）。報酬に使う `envs.x` などには入りません | 0 以上の数値 1 個か、入力ごとのリスト |
| `action_delay` | `envs.act()` で渡した出力が機体に届くまでの遅れ（`envs.act()` の回数）。最初の指令が届くまで、車体とジンバルは止まり、LED は元の色のままです | 0〜50 の整数か `[最小, 最大]` |
| `friction` | 車輪の滑りにくさの倍率。小さいほど、同じ力を出すのに車輪が多く滑ります | 0 より大きく 10 以下の数値か `[最小, 最大]` |
| `mass` | 車体の質量と慣性モーメントの倍率 | 同上 |
| `drive_force` | 車輪 1 個が出せる力（4 N）の倍率 | 同上 |

`[最小, 最大]` は、`envs.reset()` のたびに車体ごとに一様乱数で選びます。乱数は `run.seed` から決まるので、同じ seed なら同じ学習になります。train.py の中で変えることもできます。

| 書き方 | 意味 |
|---|---|
| `run.randomize(friction=[0.5, 1.0])` | これから作る環境のばらつきを、training.json の代わりにこの内容にする。引数なしで呼ぶと、ばらつきなし |
| `run.envs(randomize=False)` | この環境だけ、ばらつきなし（評価などに） |
| `run.envs(randomize=dict(action_delay=2))` | この環境だけ、この内容 |

| シミュレーター | 雑音と遅れ | 摩擦・質量・駆動力 |
|---|---|---|
| 平面 | 使える | 使える。このどれかを書くと、平面シミュレーターは理想の動き（指令した速度にすぐなる）をやめ、Isaac と同じ車輪の力の式（100 ms で指令に近づき、1 輪 4 N まで）で動きます。計算は 0.025 秒刻みになり、学習は数倍遅くなります |
| MuJoCo | 使える | 使える。車輪の滑りの式（滑り 1 m/s あたり 80 N、1 輪 4 N まで）と、全部の部品の質量に倍率を掛けます |
| Isaac | 使える | 使える。車輪の力の式に倍率を掛けます |

目標点のサンプル（`--example goal`）の `evaluate()` は、ばらつきのない機体での成績（`successes`）と、乱れのある機体（train.py の `STRESS`。上の training.json と同じ内容）での成績（`stress_successes`）を記録します。ばらつきなしと、上の `randomize` ありで学習し、さらに強い乱れ（雑音 0.05、遅れ 0〜5 回、`friction`・`drive_force` 0.1〜1.0、`mass` 0.8〜2.0）で 64 回ずつ試した成功数です。

| 学習 | 評価の乱れ | ばらつきなしで学習 | ばらつきありで学習 |
|---|---|---:|---:|
| 平面、seed 1〜4 | なし | 256 / 256 | 256 / 256 |
| 平面、seed 1〜4 | 雑音だけ、遅れだけ | 256 / 256 | 256 / 256 |
| 平面、seed 1〜4 | 摩擦・質量・駆動力だけ | 244 / 256 | 247 / 256 |
| 平面、seed 1〜4 | 全部 | 247 / 256 | 249 / 256 |
| MuJoCo、seed 1、2 | なし | 128 / 128 | 128 / 128 |
| MuJoCo、seed 1、2 | 雑音だけ | 128 / 128 | 127 / 128 |
| MuJoCo、seed 1、2 | 摩擦・質量・駆動力だけ | 128 / 128 | 128 / 128 |
| MuJoCo、seed 1、2 | 全部 | 127 / 128 | 124 / 128 |

平面では、ばらつきありで学習したモデルのほうがわずかに多く着きましたが、MuJoCo では逆になり、どちらも試行の数から見て差と言えるほどではありません。このサンプルの課題は時間に余裕があり（16 秒で最長 0.85 m）、ばらつきなしで学習したモデルでも乱れに強いので、差が出にくくなっています。`evaluate()` の `stress_successes`（上の training.json と同じ乱れ）は、どのモデルも 64 / 64 でした。ばらつきありの学習は、平面で約 3 倍（約 8 秒が約 25 秒）、MuJoCo で約 2 倍（約 38 秒が約 81 秒）の時間がかかりました（どちらも 8 本または 4 本を同時に学習したときの時間）。Isaac でのばらつきありの学習と、その成績は測っていません。

### うまくいかなかった点と直し方

上のコードは、一度で出来たものではありません。この例を作ったときに実際に起きた問題と、原因の調べ方、直し方を、起きた順に記録します。自分の課題で同じ症状が出たときの手がかりにしてください。数値は、16 コアの PC で測った値です。

**1　交差エントロピー法では、LED の規則を学習しきれなかった**

| | |
|---|---|
| やったこと | 生成された train.py の `search()`（交差エントロピー法）のまま、候補 48 個、60 世代で学習 |
| 結果 | 125 秒。到着は 32 台すべて、ジンバルのずれは 0.06 rad。LED の色の差が 0.155 で、成功は 32 台中 10 台 |
| 調べたこと | 世代を増やしても、止まったかどうかの特徴を入力に足しても、LED の色の差は下がらなかった（0.176） |
| 原因 | 交差エントロピー法は、重みを乱数で変えた候補を試して良いものを残す方法で、重みが数十個までのモデルに向いています。約 1,000 個の重みを同時に良くするには、試す候補が足りません |
| 直し方 | 勾配を使う PPO に書き換えた。1 回の `rollout()` の記録から、すべての重みについて「どちらへ動かせばよいか」が分かるので、重みが多くても進みます |

**2　ばらつきの大きさを学習させたら、途中で崩れた**

| | |
|---|---|
| やったこと | PPO の一般的な書き方に従って、出力に足すばらつきの大きさも、学習する値にした |
| 結果 | 80 回（18 秒）で到着は 32 台すべてになったが、LED の色の差は 0.276（止まったあとが赤にならない）。200 回に延ばすと、学習中に着く車体が 7 割ほどに減った。条件を変えて試すと、64 台中 5 台前後まで落ち、報酬の合計も下がり続けた |
| 調べたこと | ばらつきの大きさを毎回 `run.log()` で記録すると、回を追って大きくなっていた |
| 原因 | ばらつきが学習中に大きくなっていました。この課題は、ゴールから壁まで 0.25 m しかなく、ばらつきが大きいと壁に当たって −2 点になります。当たる車体が増えると、「進まないほうが得」という向きに学習が進みます |
| 直し方 | ばらつきは学習させず、0.3 から 0.05 まで回を追って下げる予定表にした（`learn()` の `noise`）。学習中も 64 台すべてが着くようになった |

**3　止まったあとの LED が、赤になりきらなかった**

| | |
|---|---|
| 結果 | 2 の直しのあと、200 回の学習で LED の色の差は 0.13。止まったあとの色が (0.78, 0.02, 0.31) で、赤に青が混ざっていた |
| 原因 | 学習の終わりまでばらつきが大きく、色を仕上げる時間が足りなかった。また、止まったあとの場面は 1 試行の最後にしか現れず、学ぶ機会が少なかった |
| 直し方 | 学習を 300 回にした（色の差 0.13 → 0.03）。さらに、半分の車体を道の途中から出発させ、`light` の係数を 2 から 4 にした（0.034 → 0.026） |

**4　成功数は満点なのに、車体が回りながら走っていた**

| | |
|---|---|
| 結果 | 成功は 32 台すべて。ところが、車体の向きの変化を数えると、平均 1.8 rad（約 100 度）、最大 2.4 rad 回っていた |
| 調べたこと | 学習結果を読み込み、1 試行ぶん走らせて、出発のときと終わりの `envs.yaw` の差を出した |
| 原因 | メカナムホイールの車体は、回りながらでもゴールへ進めます。「まっすぐ走る」は、成功の条件にも報酬にも書いていませんでした |
| 直し方 | 報酬に、車体の向きが出発のときから変わったぶんを毎ステップ減点する項を足した。係数 1 では平均 0.49 rad 残り、3 で 0.03 rad になった。評価にも `mean_turn_rad` を足して、数字で見えるようにした（この項は 6 で書き直します） |

**5　車体が回らなくなったら、ジンバルの条件で落ちる車体が出た**

| | |
|---|---|
| 結果 | 4 の直しのあと、成功が 32 台中 27 台に減った。落ちた理由は、どれもジンバルのずれ（平均 0.1 rad 以上） |
| 調べたこと | 落ちた車体は、すべて出発のときの向きが 0.4 rad 以上ずれていた。ずれを時間ごとに見ると、最初の 1〜2 秒に集中していた |
| 原因 | 車体が回らなくなったぶん、ジンバルが自分で回す角度が増えました。ジンバルの速さには上限（このモデルでは 1 rad/s）があるので、向き終わるまでのずれは、どう学習しても残ります |
| 直し方 | 報酬ではなく、成功の条件のほうを直した。「出発から 2 秒は、ジンバルを向ける時間として数えない」とした（`AIM`）。成功は 32 台すべてに戻った |

5 のように成功の条件をゆるめる直しは、「機体の制約で、どう動いても満たせない」と説明できるときに限ります。学習が足りないだけのときに条件をゆるめると、できていないことを見逃します。

**6　乱数を変えたら、成功数が揃わなかった**

ここまでは、乱数の初期値を training.json の初期値（43）のまま試していました。`--seed` を 1、2、3 に変えて学習し直すと、成功は 32 台中 8 台、13 台、28 台でした。うまくいっていたのは、たまたまでした。原因は 3 つ重なっていて、1 つずつ直しました。

| | |
|---|---|
| 調べたこと | 成功 8 台だった回の `metrics.jsonl` を見ると、`mean_return` は 100 回目あたりの 0.31 が最高で、そのあと −0.68 まで下がり続けていた。`arrived` は 64 台のままで、`gimbal_error` が 0.07 から 0.19 に増え、車体の回転も 0.63 rad に戻っていた。学習が進むほど悪くなっている |
| 原因 1 | 学習の終わりは、ばらつきが小さい。ばらつきが小さいと、重みを同じ幅だけ動かしても、動きの出やすさは大きく変わる。終盤の更新が、PPO が想定している範囲を超えて大きくなっていた |
| 直し方 1 | 学習率をばらつきに合わせて下げた。これだけでは足りず（成功 4、26、8、32 台）、モデルの出力がばらつきの幅に比べて大きく変わったら更新を打ち切る処理を足した（`improve()` の `limit`）。成功は 13、32、32、32 台 |
| 原因 2 | 残った 1 回は、まだ `mean_return` が下がり続け、車体が 1.0 rad 回っていた。4 で足した項は「出発のときの向きからの変化」で減点していたが、モデルも `Critic` も、出発のときの向きを入力に持っていない。同じ入力なのに報酬が違うので、`Critic` の予想が当たらず、どの動きがよかったのかを正しく判断できなかった |
| 直し方 2 | 「このステップで回った角度」を減点する式に書き直した（`reward()` の `turn`）。どの乱数でも、車体の回転は 0.02〜0.06 rad になり、`mean_return` は最後まで上がり続けるようになった |
| 原因 3 | それでも成功は 3〜32 台とばらついた。落ちた理由は、どれもジンバルのずれ（0.04〜0.25 rad）。300 回の時点で `mean_return` はまだ上がっている途中で、ジンバルの学習が終わっていなかった |
| 直し方 3 | `look` の係数を 1 から 2 にした |

直したあと、`--seed` を 1、2、3、4、5、43 に変えた 6 回すべてで、成功は 32 台中 32 台になりました（平面シミュレーターでの学習。LED の色の差 0.031〜0.039、ジンバルのずれ 0.013〜0.030 rad、車体の回転 0.02〜0.05 rad）。

**7　SIM で動かしたら、動き出しの LED が緑ではなく水色だった**

| | |
|---|---|
| 結果 | 6 のモデルをアプリにして `s1 sim` で動かし、記録を見ると、動き出しの LED が (0.00, 0.76, 0.68) だった。緑と青が混ざっている |
| 原因 | 動き出しの区間は最初の 0.2 m だけで、1 試行の 1 割にも満たない。色の差を 1 試行で平均した `mean_led_error` には、ほとんど表れていなかった。また、緑と青の境目（ゴールまで 1.3 m）を、ネットワークが距離の値から探す必要があった |
| 直し方 | モデルの特徴に、動き出しかどうか（`starting`）を足した。評価に、動き出しの間だけの色の差（`start_led_error`）を足した。直したあとは 0.015〜0.034 で、SIM でも (0.00, 0.98, 0.10) になった |

平均の成績に表れない短い場面は、その場面だけの成績を別に記録します。

**8　回数を増やしても、ときどきジンバルの条件で落ちた**

| | |
|---|---|
| 結果 | 7 のあと、6 回のうち 1 回は成功が 30 台だった。学習を 400 回に増やすと、その回は 32 台になったが、別の回が 21 台に落ちた |
| 調べたこと | 落ちた回のジンバルのずれを、ヨーとピッチに分け、時間ごとに見た。止まったあともピッチが約 0.1 rad ずれたままだった |
| 原因 | 見下ろす角度は、ゴールまでの距離から `atan2` で決まり、近づくと下向きの限界（20 度）で頭打ちになる。ネットワークは、この式を距離の値から自分で作る必要があった |
| 直し方 | 見下ろす角度との差（`aim`）を前処理で計算し、特徴として入れた。ヨーで `look` を入れているのと同じ考え方 |

直したあと、`--seed` を 1〜7 と 43 に変えた 8 回のうち、7 回は成功が 32 台中 32 台、1 回は 30 台でした（ジンバルのずれは 0.012〜0.051 rad）。回数を増やして直らない問題は、学習の量ではなく、モデルに渡している情報が足りないことを疑います。

**9　合格の基準ぎりぎりで学習が止まっていた**

| | |
|---|---|
| 結果 | 8 のあと、`--seed` を 1〜7 と 43 に変えた 8 回のうち 1 回（seed 5）は成功が 30 台。落ちた 2 台は、どちらもジンバルのずれの平均が 0.1 rad をわずかに超えていた。さらに seed 8〜15 で試すと 8 回とも 32 台だったが、seed 9 のずれの平均は 0.076 rad で、基準に近かった |
| 原因 | `look` はずれに比例して減点するだけなので、ずれが 0.1 rad 未満でも 0.1 rad を少し超えても、報酬はほとんど変わらない。学習には、合格の基準を越えないようにする理由がなかった |
| 直し方 | 学習の目標を合格の基準より厳しくした。ずれが `MARGIN`（0.05 rad。基準の半分）を超えたぶんは 5 倍に減点する（`reward()` の `look`）。合格の基準（`evaluate()` の 0.1 rad）は変えていない |

直したあと、`--seed` を 1〜15 と 43 に変えた 16 回すべてで、成功は 32 台中 32 台になりました（平面シミュレーターでの学習。ジンバルのずれの平均は 0.004〜0.010 rad、LED の色の差 0.018〜0.028、車体の回転 0.015〜0.044 rad）。直す前の同じ 16 回では、15 回が 32 台、1 回が 30 台でした。学習の目標は、合格の基準より厳しくしておきます。基準ちょうどを目標にすると、乱数によっては基準のすぐ外で止まります。

ここまでの直しを、原因の種類で分けると次のようになります。自分の課題でも、この順に疑うと早く見つかります。

| 原因の種類 | この例での直し |
|---|---|
| 探し方がモデルの大きさに合っていない | 1（交差エントロピー法から PPO へ） |
| 更新が大きすぎる、ばらつきが大きすぎる | 2、6 の原因 1 |
| 報酬に書いていない、係数が足りない | 3、4、6 の原因 3 |
| 報酬が、モデルの入力から予想できない量で決まっている | 6 の原因 2 |
| モデルに渡している特徴が足りない | 7、8 |
| 成功の条件が、機体の制約と合っていない | 5 |
| 学習の目標が、合格の基準と同じで余裕がない | 9 |
| 平均に隠れて見えていない | 4、7 |

### 学習したモデルを C++ アプリにする

```bash
s1 project new mystopapp --from mystop
```

```text
model.onnx を onnx2c で model.c に変換しました。学習時の PyTorch の出力と一致しています（最大差 ...）
/robo-dev-env/workspace/s1/app/mystopapp
```

SDK は、学習結果の `model.onnx` を onnx2c で C のコード `model.c` に変換します。次に、それを PC でコンパイルして、学習時に保存した入力 64 組を与え、PyTorch の出力との差が 1e-4 以内であることを確かめます。一致したら、学習時の io.yaml に合わせた C++ アプリを作ります。入出力は io.yaml で決まっているので、通信とモデル呼び出しのコードは生成済みで、何も書かなくても動きます。

| ファイル | 内容 |
|---|---|
| model.c | モデルの計算と重み。onnx2c が生成した C のコード。編集しません |
| model.hpp | model.c を C++ から呼ぶ `model::forward(x, y)`。自動生成。編集しません |
| policy.hpp | 受信した値を `x` に入れ、`model::forward()` を呼び、`y` を送信する。自動生成 |
| app.hpp | 自分の処理を書くファイル |

アプリは 50 ms ごと（io.yaml の `timers`）にモデルを呼び、`/sdk/cmd_wheels`、`/cmd_gimbal`、`/leds/color` の 3 つを毎回送信します。学習のときは 0.2 秒ごとに呼んでいましたが、このモデルは前回の値を覚えず、いまの入力だけから出力を決めるので、呼ぶ間隔が変わっても同じように動きます。

### SIM で動かす

ブラウザで KDE を開いてから実行します。

```bash
s1 sim mystopapp --live --seconds 16
```

仮想機体は原点から前へ走り、1.5 m 先で止まります。ジンバルはゴールの床を見下ろし続け、LED は緑、青、赤の順に変わります。アプリは 16 秒動いたところで `s1` コマンドに止められ、記録が `workspace/s1/results/sessions/mystopapp/sim-日時/` に残ります。記録の見方は [08](08-review.md) にあります。

この例を MuJoCo の SIM で動かしたときの記録は、次のとおりでした。時刻は、アプリが最初の指令を送ってからの秒数です。

| 時刻 s | 車体の位置 x m | ジンバルのピッチ rad | LED（赤, 緑, 青） | 状態 |
|---|---|---|---|---|
| 1.0 | 0.00 | 0.05 | (0.00, 0.98, 0.10) | 動き出し。緑 |
| 2.0 | 0.17 | 0.19 | (0.00, 0.99, 0.15) | 動き出し。緑（ゴールまで 1.33 m） |
| 3.0 | 0.37 | 0.25 | (0.00, 0.00, 1.00) | 走行中。青 |
| 6.0 | 0.96 | 0.35 | (0.00, 0.00, 1.00) | 走行中。ジンバルは下向きの限界（20 度） |
| 8.0 | 1.36 | 0.35 | (0.00, 0.01, 0.99) | ゴールの手前 |
| 9.0 以降 | 1.47 | 0.35 | (1.00, 0.00, 0.00) | 停止。赤。ゴールとの差は 0.03 m |

最初の 0.7 秒ほどは、アプリが `/odom` と `/joint_states` を受信するまで出力 0 を送るので、機体は動かず、LED も変わりません。

### アプリに自分の処理を足す

モデルの出力をそのまま送る代わりに、アプリの側で加工できます。**workspace → s1 → app → mystopapp → app.hpp** を開き、2 つの区画を次のように書いて保存します。車輪の角速度を ±2 rad/s に制限して、半分の速さで走らせる例です。

```cpp
// USER CODE BEGIN includes
#include <algorithm>
// USER CODE END includes
```

```cpp
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);  // 入力が揃わなければ y は 0 のまま
    for (int i = 0; i < 4; ++i)
        y[i] = std::clamp(y[i], -2.0f, 2.0f);             // y[0]〜y[3] は車輪の角速度 rad/s
    policy::publish(*this, policy::command(y));
    // USER CODE END control
```

```bash
s1 sim mystopapp --live --seconds 30
```

車輪が半分の速さになり、約 16 秒かけて同じ位置に止まります（MuJoCo の SIM での記録では、ゴールとの差は 0.04 m）。モデルは毎回、いまの位置から出力を決めるので、速さを変えても止まる位置は変わりません。LED とジンバルの動きも同じです。ここまでで、入出力の設定、コードの生成、モデルと学習の実装、学習、アプリへの組み込み、SIM での実行が一通り済みました。実機で動かすときは、手順 3 の myapp を mystopapp に置き換えます。この例の出力 `wheel_rates` は車輪を直接動かすので、先に四輪を浮かせて `s1 bench mystopapp --raised` で試してください。床で走らせるときは、前方に 2 m 以上の空きを取ります。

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

1. **node.hpp** のクラス `App` が、io.yaml の信号を `create_subscription` で購読し、受信した最新のメッセージをメンバー（`pose`、`target`）に保存します。出力は `create_publisher` で作ったメンバー（`velocity`）です。`pose` を受信すると、そのコールバックが `App::control()` を呼びます。前に呼んでから 50 ms（io.yaml の `timers:` の `control: 50`）たっていない受信は間引きます。io.yaml の `timers:` に書いたタイマーは、`pose` が 75 ms（周期の 1.5 倍）より長く届かない間だけ `App::control()` を呼び、`timeout_ms` による停止を確実にします。受信の直後に推論するので、モデルが見る位置は受信から 1 ms 以内のものです（タイマーで呼んでいた以前の版では、平均で約 1 周期古い位置でした）。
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
3. モデルが `pose` と `target` を入力、`velocity` を出力に使う場合（サンプルはこれに当たります）は、目標到達試験になります。試験側が目標点を配信し、アプリが出した `/sim/rl/cmd_vel` で仮想機体を動かします。仮想機体は、原点から前方 20 cm、左 10 cm の位置にある目標へ進みます（`--x`、`--y` で変えられます。目標は出発点から 5 cm より遠く 30 cm 以内で、S1 の目標追従の学習と試験の範囲です。範囲の外は、何も起動する前に「--x と --y の目標点は、出発点から 5 cm より遠く 30 cm 以内にしてください（指定は … cm）。… 例 --x 0.2 --y 0.1」と表示して止まります。Microduck の `duck sim` にはこの範囲はありません）。試験の途中では `/sim/odom` をわざと一時的に止め、指令がゼロに戻ることも検査しています。画面に表示せず記録だけを取る場合は、`--live` を外します。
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
