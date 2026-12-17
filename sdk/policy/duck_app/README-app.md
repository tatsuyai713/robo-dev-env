# NAME　C++ アプリ（Microduck）

このフォルダは、Microduck の上で動く C++ アプリです。使う信号を `io.yaml` で選び、`duck project generate NAME` で通信のコードを作ってから、`app.hpp` に自分の処理を書きます。SIM と機体で同じソースを使います。

アプリが使うのは duck_bridge のトピック（`microduck/odom`、`microduck/cmd_vel` など）だけです。robotd のソケットや関節を直接は触りません。歩かせる指令は duck_bridge が制限してから robotd に渡し、関節は純正の歩行ポリシーが動かします。

場所: `FOLDER`

## 手順

1. `io.yaml` を編集する。使う信号の行の `# ` を外す（字下げの空白 2 個は残す）。周期を変える、タイマーを増やすときは `timers:` を書き換える。
2. `duck project generate NAME` を実行する。`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake` ができる。
3. `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に、自分のコードを書く（`control` は `timers:` に書いた関数名）。
4. `duck sim NAME --live` で、PC 用にビルドして robotd SIM（MuJoCo）と duck_bridge につないで動かす。
5. 信号やタイマーを変えるときは 1 に戻る。`duck project generate` をやり直しても、自分のコード（USER CODE の区画の中）は残る。

学習済みモデルを使うアプリは、このひな形ではなく `duck project new APP --from 学習名` で作ります。

## 自動生成の部分と、自分で書く部分

STM32CubeMX と同じ決まりです。生成されるファイルには、次の 2 行で挟まれた区画があります。

```cpp
// USER CODE BEGIN 区画名
（ここが自分のコード）
// USER CODE END 区画名
```

- 自分のコードは、この区画の中にだけ書く。Python のファイルでは `# USER CODE BEGIN 区画名` と `# USER CODE END 区画名`。
- `duck project generate NAME` を実行すると、区画の中はそのまま残り、区画の外は `io.yaml` から作り直される。区画の外に書いたものは消える。
- `USER CODE BEGIN` と `USER CODE END` の行は、消したり名前を変えたりしない。区画が見つからないファイルは、元の内容を `ファイル名.bak` に残して作り直される。
- 作成済みの名前で `duck project new NAME` をもう一度実行しても、同じように自動生成の部分だけが作り直される。`io.yaml` と区画の中は残る。

## しくみ

アプリは `rclcpp::Node` を継承したクラス `App` 1 つです。`node.hpp`（生成）に、`io.yaml` で選んだ信号の購読、配信と、`io.yaml` の `timers:` に書いたタイマーが書かれています（最初は `control: 50`、つまり 50 ms ごとに `App::control()`）。タイマーが呼ぶ関数の中身を、自分で `app.hpp` に書きます。`main.cpp`（生成）は `App` を作って `rclcpp::spin()` するだけです。

`node.hpp` は、選んだ信号のほかに duck_bridge の状態（`microduck/status`）をいつも購読し、`bridge_blocked()` で読めるようにしています。duck_bridge が動作の指令を止めている間（持ち上げ、転倒、脱力、robotd の状態が古いときなど）は、その理由（`picked_up`、`fallen`、`limp`、`hold_off`、`rearm` など）を返し、止めていなければ空の文字列を返します。

```text
robotd（SIM では MuJoCo、機体では純正の robotd）
  ↑↓
duck_bridge   microduck/odom などを配信。microduck/cmd_vel などを制限して robotd に渡す
  ↑↓ ROS 2（LWRCL、Zenoh）
このアプリ     io.yaml で選んだトピックだけを購読・配信
```

## 自分のコードを書く場所

| ファイル | 区画名 | 書くもの |
|---|---|---|
| `app.hpp` | `control` など、`io.yaml` の `timers:` の関数名 | その関数の中身。`timers:` に書いた周期で呼ばれる処理 |
| `app.hpp` | `includes` | 追加の `#include`、自分の関数や定数 |
| `node.hpp` | `members` | `App` に足す変数や関数（周期をまたいで覚えておく値など） |
| `node.hpp` | `init` | コンストラクタの最後に行う初期化（パラメータの宣言、追加の購読や配信など） |
| `node.hpp` | `includes` | `members` や `init` で使う型の `#include` |

`App::control()` は `App` のメンバー関数なので、選んだ信号をメンバーとしてそのまま使えます。`app.hpp` の先頭に、選んだ信号と型の一覧がコメントで入ります。次は、`io.yaml` で入力 `odom` と出力 `velocity` を選び、odom で 0.5 m 進むまで前へ歩く例です。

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

## タイマー（周期）

周期ごとに呼ばれる関数は、`io.yaml` の `timers:` で決めます。1 行が 1 つのタイマーで、「関数名: 周期 ms」と書きます。

```yaml
timers:
  control: 50     # App::control() を 50 ms ごとに呼ぶ
  slow: 1000      # 行を増やすとタイマーが増える。App::slow() を 1 秒ごとに呼ぶ
```

- `duck project generate NAME` を実行すると、`node.hpp` に行ごとの `create_wall_timer` と関数の宣言が、`app.hpp` に同じ名前の関数と USER CODE 区画（上の例では `control` と `slow`）ができる。中身を区画に書く。
- 周期を変えるときは数値を直して `duck project generate NAME`。区画の中のコードは残る。
- 行を消すと、その関数と区画はなくなる。消える前の `app.hpp` は `app.hpp.bak` に残る。
- 関数名は英小文字、数字、`_`。信号名、C++ の予約語、`includes`、`init`、`members` は使えない。周期は 1〜60000 ms（小数可）。
- 速度を送るタイマーの周期は 300 ms より十分短くする。duck_bridge は `microduck/cmd_vel` が 300 ms 届かないと速度 0 を送る。
- タイマーの関数はすべて同じスレッドで順に呼ばれる（`rclcpp::spin()`）。1 つの関数が長く止まると、ほかのタイマーと受信も遅れる。

## ファイル

| ファイル | 書く人 | 内容 |
|---|---|---|
| `io.yaml` | 自分 | 使う信号の選択とタイマー |
| `app.hpp` | 生成＋自分 | タイマーから呼ばれる関数（最初は `App::control()`）。タイマーの関数名の区画と `includes` が自分のコード |
| `CMakeLists.txt` | 自分 | ソースやライブラリを増やすときだけ編集。`add_executable` の 1 つ目の引数（実行ファイル名。SIM 用は `simapp_NAME`、機体用は `app_NAME` を `duck` コマンドが指定する）は変えない。1 行目の `# duck-app-template 番号` は消さない（SDK のひな形が新しくなったら `duck project migrate NAME` で、自分の変更を残したまま更新できます） |
| `node.hpp` | 生成＋自分 | クラス `App`。選んだ信号の購読と配信、`timers:` のタイマー、`bridge_blocked()`。区画 `members`、`init`、`includes` が自分のコード |
| `signals.cmake` | 生成 | 選んだ信号のメッセージパッケージ名。自分で書く場所はない |
| `main.cpp` | 生成 | `App` を作って `rclcpp::spin()`。機体で使う自己試験（`--self-test`）と、止まったノードを終わらせる見張りも入っている。自分で書く場所はない |
| `project.json` | SDK | 種類の記録 |

## App のメンバー（app.hpp で使えるもの）

`io.yaml` で選んだ信号の名前が、そのままメンバーの名前になります。

| 書き方 | 内容 |
|---|---|
| `信号名`（入力） | 受信した最新のメッセージ（`SharedPtr`）。まだ届いていなければ `nullptr` |
| `信号名_age_ms()`（入力） | 最後に受信してからの時間 ms。未受信なら無限大 |
| `信号名->publish(msg)`（出力） | 送信。呼んだときだけ届く |
| `bridge_blocked()` | duck_bridge が動作の指令を止めている理由。止めていなければ空 |
| `now()`、`get_logger()` など | `rclcpp::Node` のメンバー |

各信号の型とトピック名は `node.hpp` のコメントにあります。値を次の周期まで覚えておくには、区画 `members` に変数を書くか、`control()` の中の `static` 変数を使います。

## コードの決まり（rclcpp 準拠）

このフォルダの C++ は、rclcpp の API と C++ 標準ライブラリだけで書きます。SIM と機体では rclcpp 互換の LWRCL でビルドし、同じソースを ROS 2 の rclcpp でもビルドできます（`CMakeLists.txt` が両方に対応）。

- 使ってよいもの: `rclcpp::Node` のメンバー（`create_subscription`、`create_publisher`、`create_wall_timer`、`now()`、`get_logger()`）、`RCLCPP_INFO` などのログ、ROS 2 標準のメッセージ型、C++17 の標準ライブラリ。
- 使わないもの: この SDK 独自のヘッダーやヘルパー（`sdk/` 以下の `.hpp`）、LWRCL だけにある API、Zenoh の API の直接呼び出し、robotd のソケット。
- 生成されるコード（`node.hpp`、`main.cpp`）もこの決まりに従っています。

## コマンド

```bash
duck project generate NAME             # io.yaml からコードを生成
duck sim NAME --live                   # SIM で 10 秒動かして記録（--seconds で変更）
duck project build NAME --sim          # SIM 用（x86_64、simapp_NAME）にビルドだけ
duck project build NAME                # 機体用（aarch64、app_NAME）にビルドだけ。機体には書き込まない
duck project deploy NAME --sim         # SIM に常駐登録
duck project deploy NAME USER@HOST     # 機体に duck_bridge と一緒に常駐登録（USER@HOST を省くと duck select の機体）
```

機体で一度だけ試すときは、`duck project deploy NAME USER@HOST` → `duck project start NAME` → `duck record` → `duck project remove NAME` の順に使います。`duck bench` は以前の形式の CMake アプリ用で、このアプリには使えません。このアプリは duck_bridge のトピックを使うので、機体では duck_bridge と一緒に常駐登録して動かします。

## 制約

- `io.yaml` に書けるのは一覧にある信号名だけ。右側のトピック名は変えられるが、`/sim` は付けない。同じトピックを 2 回使えない。
- `io.yaml` を変えたら、ビルドの前に `duck project generate NAME` を実行する。実行しないとビルドが止まる。
- 生成されるファイル（`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake`）では、USER CODE の区画の外を編集しない（次の生成で作り直される）。
- タイマーの関数は、その周期より短い時間で戻る。待ち合わせや無限ループを書かない。
- トピック名は相対名で、名前空間が前に付く（SIM は `/sim`、機体は `/duck_機体ID`）。コードにトピック名を直接書かず、`io.yaml` の信号を使う。
- 歩かせる出力は `velocity`（`microduck/cmd_vel`、m/s と rad/s）。duck_bridge が前後 ±0.4 m/s、左右 ±0.3 m/s、旋回 ±1.0 rad/s に制限し、NaN を含む指令は捨てる。純正の歩行ポリシーは、前進の指令がおよそ 0.17 m/s 未満だと歩き出さない。
- 速度は毎周期送る。300 ms 届かないと duck_bridge が速度 0 を送る。
- 持ち上げ、転倒、脱力の間、duck_bridge は速度、頭、口、スキルの指令を転送しない。止まったあとは原因が消えてから 2 秒待ち、速度 0 を 1 回受け取るか、速度の送信が 300 ms 止まると再開する。`bridge_blocked()` が空でない間は速度 0 を送るようにすると、自動で再開できる（上の例）。
- duck_bridge は robotd を自分から有効にしない。機体で歩かせる前に、純正の操作か `microduck/cmd_enable` で有効にする。
- **機体ではアプリの内容によってダックが歩く。** 周囲を空け、持ち上げられる状態で、低い速度から試す。
- `duck sim NAME` は、アプリを決まった時間だけ動かして終了させる。時間を決めて止めるのは `duck` コマンドの側で、アプリのコードに時間の制限は入っていない。アプリは止められるまで動き続ける。常駐させるには `duck project deploy NAME` を使う。
