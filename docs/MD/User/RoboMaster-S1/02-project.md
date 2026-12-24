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

### 自分で学習コードを書く

`s1 project new ballvision --training` で始める [第 11 章](11-ball-training.md) では、球を見つける VISION（教師あり学習）と動きを決める PLAN（強化学習）を別々に学習し、1 つのプロジェクトの 2 つのノードとして結合して SIM で動かすまでを説明します。カメラ画像から動きまでを 1 個のモデルで強化学習する手順は [第 12 章](12-vision-plan.md) です。

### 実機なしで一度通して試す

[01](01-drive.md) の手順 1〜3 でデモまで終えたら、VS Code の統合ターミナルで次の 4 行を順に実行します。USB、機体の登録、Wi-Fi の設定は、どれも要りません。最後の行を実行する前に、ブラウザで KDE を開いておいてください。

```bash
s1 project new mytraining --training --example goal
s1 train mytraining
s1 project new mycontroller --from mytraining
s1 sim mycontroller --live
```

`--example goal` は、目標点へ向かうモデルのサンプル一式（入出力、モデル、報酬）を入れた学習用プロジェクトを作ります。この 4 行を実行済みなら、再生には最後の 1 行だけを使います。手順 4〜7 は同じ処理を工程別に説明します。新規作成と学習を繰り返す必要はありません。

**実機を使わない場合、手順 3 は省略できます。** `project deploy` と `project start` は `--sim` を省略すると実機が対象です。

## 1　プロジェクトの種類と進め方

| 種類 | 作るコマンド | 自分で書く場所 | 全体が自動生成のファイル |
|---|---|---|---|
| C++ アプリ | `s1 project new 名前` | io.yaml、app.hpp と node.hpp の USER CODE 区画 | main.cpp、signals.cmake |
| 学習 | `s1 project new 名前 --training` | io.yaml、training.json、model.py・train.py の USER CODE 区画 | なし |
| PPO の学習サンプル | `s1 project new 名前 --training --algorithm ppo` | 報酬は reward.py、課題（目標の置き方と終了条件）は task.py、training.json（model.py は大きさと速さの値だけ） | なし。train.py は変えない |
| 学習済みモデルを使う C++ アプリ | `s1 project new 名前 --from 学習名` | app.hpp と node.hpp の USER CODE 区画（そのままでも動きます） | policy.hpp、main.cpp、signals.cmake、model.c、model.hpp（学習結果から生成） |

どの種類も、次の順で進めます。

```text
s1 project new 名前          ひな形と io.yaml、README.md ができる
  ↓ io.yaml を編集            使う信号を選ぶ。学習ではモデルの入出力も書く
s1 project generate 名前     io.yaml からコードを生成
  ↓ 自分のコードを書く        アプリは app.hpp、学習は model.py・train.py の USER CODE 区画
s1 sim 名前 または s1 train 名前
```

学習済みモデルを使うアプリだけは、入出力が学習時の io.yaml で決まっているので、作成と同時にコードの生成まで終わります。

**自動生成の部分と自分のコードの区別**　STM32CubeMX と同じ決まりです。生成されるファイルには、`// USER CODE BEGIN 区画名` と `// USER CODE END 区画名`（Python では `#`）で挟まれた区画があります。自分のコードはこの区画の中にだけ書きます。`s1 project generate` を実行すると、区画の中はそのまま残り、区画の外は io.yaml から作り直されます。区画の外に書いたものは消えます。`USER CODE` の行そのものは消さないでください。区画が見つからないファイルは、元の内容を `ファイル名.bak` に残して作り直されます。作成済みの名前で `s1 project new` をもう一度実行しても、失敗せず、同じように自動生成の部分だけが作り直されます。ノードを持つプロジェクト（[複数のノードに分ける](#複数のノードに分ける)）では、各ノードの自動生成の部分が作り直されます。

C++ のコードは、生成されるものも含めて rclcpp の API と C++ 標準ライブラリだけで書きます。S1 と SIM では rclcpp 互換の LWRCL でビルドし、同じソースを ROS 2 の rclcpp でもビルドできます。

学習用プロジェクトは `s1 project list --training`、C++ アプリは `s1 project list --app` に表示されます。名前は英小文字で始め、英小文字、数字、ハイフン、下線だけを使って 49 文字以内にします。01 の `smooth-01` は組み込みの往復サンプルで、こうした組み込みの名前や、既存のプロジェクト名は使えません。

## 2　C++ アプリを作ってビルドする

### ひな形を作る

VS Code の統合ターミナルに次の行を貼り付けて、Enter を押します。ターミナルへの貼り付けは Ctrl+Shift+V です。

```bash
s1 project new myapp
```

`myapp` は自分で決めた名前です。すでに作成済みなら、`s1 project list` と `s1 project info myapp` で確認して再開します。作成済みの名前でもう一度実行すると、io.yaml と自分のコードを残して、自動生成の部分だけが作り直されます。ノードを持つプロジェクトでは、ふだんは `s1 project generate 名前` を使います。この時点でできるのは次のファイルで、C++ のコードはまだありません。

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
s1 sim myapp --seconds 20
```

このコマンドは、アプリを PC 用にコンパイルし、一時配置して、仮想機体に接続します。アプリを 20 秒（`--seconds` で指定）動かしたところで `s1` コマンドが止め、記録を残します。動かす時間を決めるのは `s1` コマンドで、アプリのコードに時間の制限は入っていません。`/sim/user/hello` が何件記録されたかは、`workspace/s1/results/sessions/myapp/sim-日時/report.json` の `counts` で分かります。件数が 0 または項目がないときは、起動時間と入力 `/sim/sdk/raw` の受信も確認します。この試験で調べるのは、プロセスが正常に終了したかどうかと、シミュレーターと通信できたかどうかです。

#### 端末の表示とログファイル

端末に出るのは、ビルドの結果、`s1` コマンドの進み具合、アプリのログ、最後の結果（report.json の中身と `SIM OK report.json の場所`）だけです。SIM、記録、Lichtblick の中継の出力は端末に出さず、`sim.log` に保存します。SIM の起動や記録が失敗して `s1` コマンドが止まったときは、`sim.log` の最後の 30 行が端末に表示されます。すべてを端末に出したいときは `--verbose` を付けます（`s1 sim myapp --seconds 20 --verbose`。環境変数 `S1_VERBOSE=1` でも同じです）。

ファイルは、実行ごとに次のフォルダーに残ります。

```text
/robo-dev-env/workspace/s1/results/sessions/myapp/
├── sim.json                  最後に成功した実行の report.json の写し
└── sim-日時/
    ├── report.json           結果。counts はトピックごとの記録件数
    ├── app.log               アプリの出力（終了時に端末にも表示）
    ├── sim.log               SIM、記録、Lichtblick の中継の出力（--verbose のときはできない）
    └── recording/            MCAP と metadata.yaml
```

ノードを持つプロジェクト（[複数のノードに分ける](#複数のノードに分ける)）では、`app.log` の代わりに、ノードごとの `プロジェクト名-ノード名.log` ができます。終了時には、ノードごとに `===== ノード 名前（登録名）のログ =====` で始まる区切りを付けて端末にも表示します。どれか 1 つのノードがエラーで終わると、その時点で全ノードを止めます。

学習済みモデルを使うアプリで目標到達試験になる場合（[手順 7](#7推論アプリを-sim-に一時配置して走らせる)）は、フォルダー名が `sil-日時` になり、中身も違います。

### 実機用の実行ファイルを作る

```bash
s1 project build myapp
```

実機向けには Android NDK のコンテナで ARMv7（armeabi-v7a、API 19）用の実行ファイルとライブラリを用意します。ここまでの操作では、機体には何も書き込まれません。`s1 project build myapp --sim` は PC 用のコンパイルだけを行います。ソースファイル（.cpp）を増やしたときは、CMakeLists.txt の `add_executable(s1_app main.cpp ${ROBOT_MODEL_SOURCES})` の行の最後にファイル名を書き足します。ヘッダー（.hpp）だけなら書き足す必要はありません。

### CMakeLists.txt を確認する

`s1 project generate` は自分で編集した CMakeLists.txt を保持します。1 行目の `# s1-app-template 2` はひな形の版を示すので残してください。ROS 2（colcon build）でジンバル（`GimbalCommand`）を使う場合は robomaster_msgs が必要です。

モデルを呼ぶタイミングは [io.yaml の `model.trigger`](../../Technical/RoboMaster-S1/13-training.md#モデルの入出力を決める) で指定します。

### 複数のノードに分ける

1 つのプロジェクトを、複数のノード（それぞれ `main.cpp` を持つ別々のプログラム）に分けられます。ノードは、`s1 project new` で作った直後、`io.yaml` を編集する前に追加します。

```bash
s1 project new myproj
s1 project node add myproj sensor
s1 project generate myproj
```

2 行目の `sensor` はノード名です。ノードを増やすときは、2 行目を名前を変えて繰り返します。各ノードの `io.yaml`（`workspace/s1/app/myproj/ノード名/io.yaml`）で信号を選んでから、3 行目を実行します。ノードの間のトピックの作り方は [信号の選択の 6 章](../signals.md#6ノードの間で信号をやり取りする) にあります。

ノード名は英小文字で始まる 1〜16 文字で、英小文字、数字、`_` を使えます。ノードを持つプロジェクトの名前は 32 文字までです。機体には、ノードごとに `プロジェクト名-ノード名` の名前で登録されます。`s1 project deploy myproj` と `s1 project start myproj` は、全ノードをまとめて扱います。

ノードを持つプロジェクトでは、`io.yaml` を変えたら `s1 project generate プロジェクト名` で全ノードを生成し直します。`s1 project new プロジェクト名` をもう一度実行しても安全で、各ノードの自動生成の部分だけが作り直されます。2 つのノードを使う完成例は [10　認識と行動計画を 2 つのノードで動かす](10-ball-pair.md) にあります。

### 通信方式（バックエンド）を選ぶ

実機用のビルドと配布では、通信方式を `--backend zenoh` か `--backend native` で選びます。ソースは、どちらの方式でも同じです。

```bash
s1 project build myapp --backend zenoh
```

Zenoh は、アプリが機体の Zenoh で直接通信する方式で、どの信号でも使えます。この章の `myapp` は `raw` を使うので、Zenoh だけで動きます。

Native は、機体の中の共有メモリで通信する方式です。機体の信号は、機体内の中継（`relay`）を通して届きます。中継できる入力は `pose`、`imu`、`joints`、`camera_yuy2` などに限られ、`raw` は中継できません。Native で使うアプリの `io.yaml` には、たとえば次のように中継を書きます（入力 `joints`、出力 `led_color` を選んだ場合）。

```yaml
relay:
  zenoh_to_native: [joints]       # 機体 → アプリ
  native_to_zenoh: [led_color]    # アプリ → 機体
```

```bash
s1 project build NAME --backend native
```

`relay` に書いていない入力や、中継できない入力（`raw` など）を選ぶと、ビルドの前に理由を表示して止まります。`native_to_zenoh` に書いていない出力は、機体のほかのプログラムや PC に届かないので注意が表示されます。`--backend` を省略すると、`s1 config` の `lwrcl.backend`（初期値 `zenoh`）を使います。決まりの詳細は [信号の選択の 5 章](../signals.md#5s1-の通信方式を選びrelay-と-runtime-を書く) にあります。

## 3　アプリを登録して継続運転する

### まず SIM で試す

ブラウザの開発デスクトップでターミナルを開きます。常駐アプリと仮想機体は開発デスクトップ内で動くため、登録や起動、停止はこの端末で行います。ここでは 2 章で作成した `myapp` を使います。実機の接続は不要です。

```bash
s1 project deploy myapp --sim
s1 project start myapp --sim
s1 project installed --sim
s1 project status myapp --sim
ros2 topic echo /sim/user/hello --once
```

deploy は停止状態で登録します。start で起動すると `active disabled` になります。初回は MuJoCo の起動を待ちます。2 章のアプリなら `Hello from myapp!` が届きます。

常駐の SIM は、実機と同じ決まりで動きます。車輪とジンバルの指令（`cmd_vel` など）は、監視付きの起動（`s1 project start myapp --supervised --sim`）の間だけ実行されます。監視付きの起動は端末の前面で動き、アプリが終わるか、Ctrl+C を押すか、端末を閉じると止まります。`--seconds 30` を付けると 30 秒で止まります。止まったあとも登録は残ります（停止状態）。普通の `start --sim` で起動したアプリが指令を送ると、応答（`sdk/ack`）に `resident app: motion needs s1 project start NAME --supervised` が返り、ほかのアプリの監視付きの起動中でも車体は動きません。車体を動かすアプリを SIM で試すときは、`s1 sim myapp`（時間を区切って動かし、記録する）か `--supervised --sim` を使います。

ノードを持つプロジェクト（[複数のノードに分ける](#複数のノードに分ける)）も、同じコマンドで SIM に登録できます。`s1 sim プロジェクト名` は全ノードをまとめて動かします。

```bash
s1 project new second
s1 project generate second
s1 project deploy second --sim
s1 project start second --sim
s1 project stop myapp --sim
s1 project installed --sim
s1 project start myapp --sim
s1 project restart second --sim
```

`second` は信号を何も選んでいない、何もしないアプリです。名前の違うプロジェクトは別々のプロセスです。停止後の一覧で myapp が inactive、second が active なら、片方だけ停止できています。

登録済みの全アプリをまとめて操作するには、名前の位置に予約語 `all` を指定します。例として `s1 project status all --sim` は SIM の登録一覧を表示します。[一括操作の一覧](07-deploy.md) を参照してください。

| コマンド | 現在のプロセス | 次回の自動起動 |
|---|---|---|
| start / stop / restart | 起動 / 停止 / 再起動 | 維持 |
| enable / disable | 維持 | 有効 / 無効 |
| enable --now / disable --now | 起動 / 停止 | 有効 / 無効 |
| deploy（更新） | 置き換えて停止 | 無効 |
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

### プロジェクトを消す

使わなくなったプロジェクトは `s1 project delete` で消します（Microduck の `duck project delete` と同じ動き方です）。消すものの一覧を表示し、`Yes` と入力したときだけ消します。Enter だけなら何も消しません。

```bash
s1 project delete myapp
s1 project delete mytraining --results
```

| 指定 | 消すもの |
|---|---|
| アプリ（`myapp` など） | `workspace/s1/app/名前/`、SIM 用にビルドしたプログラム（`dev-env/artifacts/s1-sim/名前/host`、`deployed`）、機体用にビルドしたプログラム（`dev-env/artifacts/bin/s1/zenoh-api19/…`）、Native 用にビルドしたプログラム（`dev-env/artifacts/bin/native/s1/名前/`。ノードは `プロジェクト名-ノード名`）と、それらのビルドの途中のファイル（`dev-env/artifacts/cmake/…`）。ノードを持つプロジェクトは、全ノードの分を消します |
| 学習用プロジェクト（`mytraining` など） | `workspace/s1/training/名前/`、学習結果 `workspace/s1/results/training/名前/`（`.failed-日時` を含む）と評価の記録 `workspace/s1/results/evaluation/名前/` |
| `--results` を付けた学習用プロジェクト | 学習結果だけ。プロジェクトは残るので、同じ名前で `s1 train` をやり直せます |

- SIM に常駐登録しているアプリは消せません。先に `s1 project remove 名前 --sim` で登録を消します。
- 機体に配布したアプリは、先に `s1 project remove 名前` で機体から消します。S1 では、どの機体に配布したかの記録が PC にないので、`s1 project delete` はこれを確かめられません（確認の前に注意を表示します）。機体の電源を入れて `s1 project installed` で確かめてください。
- `s1 train` の実行中の学習用プロジェクトは消せません。
- SDK に入っているパッケージ（`smooth-01`）と、`s1 project new` で作っていないフォルダーは消せません。
- SIM の記録と試験結果（`workspace/s1/results/sessions/名前/`、`dev-env/artifacts/s1-sim/名前/sil-…`）は残します。
- 機体用のビルドの途中のファイルは、いま入っているビルド用イメージで作ったものだけを見つけられます。イメージを入れ替える前のものは残ることがあります（`dev-env/artifacts/cmake/` の下。消しても次のビルドで作り直されます）。
- Native のビルドは、登録名ごとのフォルダー（`dev-env/artifacts/bin/native/s1/登録名/`。ノードは `プロジェクト名-ノード名`）に作り、成功するたびに前回のビルドのフォルダーを消して、最新の 1 つだけを残します。ノード名だけのフォルダー（`dev-env/artifacts/bin/native/s1/ノード名/`）と、1 本のアプリと同じ名前のノードがほかのプロジェクトにあるときのそのアプリのフォルダーは、ほかのプロジェクトのものかもしれないので、`s1 project delete` は消さずに場所と大きさを表示します。中身を確かめてから自分で消してください。
- 学習結果から作った推論アプリは、学習結果を消してもそのまま動きます（モデルはアプリの中にあります）。

### 自作アプリを実機で一度だけ動かす

[01](01-drive.md) で登録した S1 を選び、Wi-Fi 接続を維持します。**編集内容によっては車輪が回ります。** 四輪を浮かせて機体を固定し、周囲を空けてください。2 章のアプリは車輪を動かしません。

```bash
s1 id
s1 bench myapp --raised --live
```

`s1 id` で選択したシリアル番号を確認してから、2 行目を実行します。Android 用にビルドしたアプリを S1 に転送し、機体内で起動します。表示と記録は PC が担当します。終了処理が済むまで Wi-Fi を切らないでください。

### 実機での通信

S1 本体の Launcher が機体内の Zenoh と自動起動を有効にしたアプリを起動します。アプリは PC や外部ルーターなしで機体内の `sdk/raw` などを受信できます。開発デスクトップが Wi-Fi で機体を購読し、同じ ROS 2 既定ドメイン（0） に接続します。Zenoh にアクセスできる端末が通信に参加できるため、信頼できるネットワークで使ってください。

```bash
s1 topic list
ros2 node list
ros2 topic list -t
```

実機の名前空間は `/s1_シリアル番号` です。複数の機体はそれぞれ独立し、SIM の名前空間は `/sim` です。IMU とオドメトリは機体の `s1_telemetry` が配信するため、PC 切断後も機体内で購読できます。PC から目標点を送るアプリでは、入力が途切れたときの動作を決めてください。

### 機体を選ぶ

[01 の手順 4](01-drive.md) で登録した S1 と PC を同じ Wi-Fi に接続し、登録一覧から機体を選びます。

```bash
s1 list
# 「シリアル番号」を一覧に表示された値に置き換える
s1 select シリアル番号
s1 id
s1 info
```

登録が 1 台だけなら自動で選ばれます。`s1 list` の `*` は選択中の機体です。`s1 select` の選択はワークスペースのほかの端末にも反映されます。環境変数 `S1_ID` が設定されていればそちらが優先されます。切り替える前に `unset S1_ID` を実行してください。

`s1 info シリアル番号` は選択を変えずに照会します。表示される ROS 2 ノードは PC の Zenoh ピアから見える範囲です。`s1 shell` は Wi-Fi 診断コンソールです。`installed`、`status myapp`、`logs myapp` などを使い、`exit` で終了します。

### 実機でアプリを管理する

**注意**　start でアプリが実行されます。動作を確認し、機体を固定してから操作します。

```bash
s1 project deploy myapp
s1 project start myapp
s1 project installed
s1 project status myapp
s1 project stop myapp
s1 project start myapp
```

実機では `--sim` を外します。ビルド先は Android ARMv7 API 19 です。登録情報は機体の `/data/s1-launcher/work/projects/myapp/unit.json`、現在のバイナリは `current/bin/`、ログは `app.log` にあります。別名で deploy すれば複数登録できます。同じ名前で deploy するとそのアプリだけを更新します。更新後は start で起動します。

起動後に PC を切断しても実行は続きます。実機のアプリを登録から外すときは Wi-Fi で機体に接続し、`s1 project remove myapp` を実行します。PC のプロジェクトは残ります。`s1 project list` は PC のソース一覧、`s1 project installed` は機体の登録一覧です。

## 4　目標へ向かうモデルを学習する

初回は入出力、モデル、報酬がそろったサンプルを使います。ブラウザの KDE または開発コンテナの端末で、リポジトリ直下から実行してください。

```bash
s1 project new mytraining --training --example goal
s1 project info mytraining
s1 train mytraining
```

`workspace/s1/training/mytraining/` が編集するソースです。結果は `workspace/s1/results/training/mytraining/` に保存されます。`manifest.json` と `model.onnx` を確認してから次に進みます。同じ名前の結果がある場合は、学習済みのものを使うか、別名で実験します。

| やりたいこと | 次に読む場所 |
|---|---|
| 目標に近づくか SIM で見る | 続く手順 5〜7 |
| 学習エンジンを指定する | [MuJoCo](03-mujoco.md)・[Isaac Lab](04-isaac.md) |
| PPO で学習して別の SIM で評価する | [PPO 実習](../ppo.md) |
| 観測、モデル、報酬を自分で実装する | [停止課題 mystop の実装例](../../Technical/RoboMaster-S1/13-training.md) |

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

1. **node.hpp** のクラス `App` が、io.yaml の信号を `create_subscription` で購読し、受信した最新のメッセージをメンバー（`pose`、`target`）に保存します。出力は `create_publisher` で作ったメンバー（`velocity`）です。`pose` を受信すると、そのコールバックが `App::control()` を呼びます。前に呼んでから 50 ms（io.yaml の `timers:` の `control: 50`）たっていない受信は間引きます。io.yaml の `timers:` に書いたタイマーは、`pose` が 75 ms（周期の 1.5 倍）より長く届かない間だけ `App::control()` を呼び、`timeout_ms` による停止を確実にします。S1 SIM で目標 (0.2, 0.15) m への走行を各 10 回記録し、直近の odom から速度指令までの MCAP 記録時刻の差を調べました。各回の中央値は受信時に呼ぶと 0.13〜0.26 ms、50 ms のタイマーだけで呼ぶと 3.05〜49.10 ms でした。この測定は、試験が odom を 20 Hz で送る設定で行いました。試験は実機と同じ約 50 Hz で odom を送ります。50 Hz の設定では測っていません。受信時に呼ぶ場合の差は odom の周期によらず、タイマーだけで呼ぶ場合の差は 0〜50 ms（タイマーの周期）の範囲に入ります。受信が途切れている間は差が大きくなります。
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
3. モデルが `pose` と `target` を入力、`velocity` を出力に使う場合（サンプルはこれに当たります）は、目標到達試験になります。試験側が目標点を配信し、アプリが出した `/sim/rl/cmd_vel` で仮想機体を動かします。試験は実時間で進み、実機と同じように `/sim/odom` を約 50 Hz、カメラ画像を最大 30 Hz で送ります。仮想機体は、原点から前方 20 cm、左 10 cm の位置にある目標へ進みます（`--x`、`--y` で変えられます。目標は出発点から 5 cm より遠く 30 cm 以内で、S1 の目標追従の学習と試験の範囲です。範囲の外は、何も起動する前に「--x と --y の目標点は、出発点から 5 cm より遠く 30 cm 以内にしてください（指定は … cm）。… 例 --x 0.2 --y 0.1」と表示して止まります。Microduck の `duck sim` にはこの範囲はありません）。試験の途中では `/sim/odom` をわざと一時的に止め、指令がゼロに戻ることも検査しています。画面に表示せず記録だけを取る場合は、`--live` を外します。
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
3. `s1 train mytraining` は training.json を読み、[学習の実行部](../../../../sdk/sim/learning/s1/s1_learning.py) がプロジェクトの train.py の `train(run)` を呼んで、返された重みを保存します。`s1 project start myapp` は、選択した機体を Wi-Fi で認証し、指定したアプリを起動します。

[技術資料でコマンドを調べる](../../Technical/RoboMaster-S1/03-s1-development.md)

次は [03　MuJoCo での学習](03-mujoco.md) または [04　Isaac Sim での学習](04-isaac.md) に進みます。次の章からは、SIL までを順に試す別の実験です。ここで使った mytraining とは違う実験名で始めてください。
