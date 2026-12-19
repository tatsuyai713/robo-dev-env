# NAME　C++ アプリ（RoboMaster S1）

このフォルダは、S1 の上で動く C++ アプリです。使う信号を `io.yaml` で選び、`s1 project generate NAME` で通信のコードを作ってから、`app.hpp` に自分の処理を書きます。SIM と実機で同じソースを使います。

場所: `FOLDER`

## 手順

1. `io.yaml` を編集する。使う信号の行の `# ` を外す（字下げの空白 2 個は残す）。周期を変える、タイマーを増やすときは `timers:` を書き換える。
2. `s1 project generate NAME` を実行する。`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake` ができる。
3. `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に、自分のコードを書く（`control` は `timers:` に書いた関数名）。
4. `s1 sim NAME --live` で、PC 用にビルドして SIM で動かす。
5. 信号やタイマーを変えるときは 1 に戻る。`s1 project generate` をやり直しても、自分のコード（USER CODE の区画の中）は残る。

学習済みモデルを使うアプリは、このひな形ではなく `s1 project new APP --from 学習名` で作ります。

## 自動生成の部分と、自分で書く部分

STM32CubeMX と同じ決まりです。生成されるファイルには、次の 2 行で挟まれた区画があります。

```cpp
// USER CODE BEGIN 区画名
（ここが自分のコード）
// USER CODE END 区画名
```

- 自分のコードは、この区画の中にだけ書く。Python のファイルでは `# USER CODE BEGIN 区画名` と `# USER CODE END 区画名`。
- `s1 project generate NAME` を実行すると、区画の中はそのまま残り、区画の外は `io.yaml` から作り直される。区画の外に書いたものは消える。
- `USER CODE BEGIN` と `USER CODE END` の行は、消したり名前を変えたりしない。区画が見つからないファイルは、元の内容を `ファイル名.bak` に残して作り直される。
- 作成済みの名前で `s1 project new NAME` をもう一度実行しても、同じように自動生成の部分だけが作り直される。`io.yaml` と区画の中は残る。

## しくみ

アプリは `rclcpp::Node` を継承したクラス `App` 1 つです。`node.hpp`（生成）に、`io.yaml` で選んだ信号の購読、配信と、`io.yaml` の `timers:` に書いたタイマーが書かれています（最初は `control: 50`、つまり 50 ms ごとに `App::control()`）。タイマーが呼ぶ関数の中身を、自分で `app.hpp` に書きます。`main.cpp`（生成）は `App` を作って `rclcpp::spin()` するだけです。

## 自分のコードを書く場所

| ファイル | 区画名 | 書くもの |
|---|---|---|
| `app.hpp` | `control` など、`io.yaml` の `timers:` の関数名 | その関数の中身。`timers:` に書いた周期で呼ばれる処理 |
| `app.hpp` | `includes` | 追加の `#include`、自分の関数や定数 |
| `node.hpp` | `members` | `App` に足す変数や関数（周期をまたいで覚えておく値など） |
| `node.hpp` | `init` | コンストラクタの最後に行う初期化（パラメータの宣言、追加の購読や配信など） |
| `node.hpp` | `includes` | `members` や `init` で使う型の `#include` |

`App::control()` は `App` のメンバー関数なので、選んだ信号をメンバーとしてそのまま使えます。`app.hpp` の先頭に、選んだ信号と型の一覧がコメントで入ります。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    // io.yaml で imu と cmd_vel を選んだ場合
    if (!imu || imu_age_ms() >= 200) return;   // 未受信、または 200 ms より古い
    geometry_msgs::msg::Twist msg;
    msg.angular.z = -0.5 * imu->angular_velocity.z;
    cmd_vel->publish(msg);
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

- `s1 project generate NAME` を実行すると、`node.hpp` に行ごとの `create_wall_timer` と関数の宣言が、`app.hpp` に同じ名前の関数と USER CODE 区画（上の例では `control` と `slow`）ができる。中身を区画に書く。
- 周期を変えるときは数値を直して `s1 project generate NAME`。区画の中のコードは残る。
- 行を消すと、その関数と区画はなくなる。消える前の `app.hpp` は `app.hpp.bak` に残る。
- 関数名は英小文字、数字、`_`。信号名、C++ の予約語、`includes`、`init`、`members` は使えない。周期は 1〜60000 ms（小数可）。
- `timers:` のない `io.yaml`は、`control: 50` として扱われる。
- タイマーの関数はすべて同じスレッドで順に呼ばれる（`rclcpp::spin()`）。1 つの関数が長く止まると、ほかのタイマーと受信も遅れる。

## ファイル

| ファイル | 書く人 | 内容 |
|---|---|---|
| `io.yaml` | 自分 | 使う信号の選択 |
| `app.hpp` | 生成＋自分 | タイマーから呼ばれる関数（最初は `App::control()`）。タイマーの関数名の区画と `includes` が自分のコード |
| `CMakeLists.txt` | 自分 | ソースやライブラリを増やすときだけ編集。実行ターゲット名 `s1_app` は変えない。1 行目の `# s1-app-template 番号` は消さない |
| `node.hpp` | 生成＋自分 | クラス `App`。選んだ信号の購読と配信、`timers:` のタイマー。区画 `members`、`init`、`includes` が自分のコード |
| `signals.cmake` | 生成 | 選んだ信号のメッセージパッケージ名。自分で書く場所はない |
| `main.cpp` | 生成 | `App` を作って `rclcpp::spin()`。自分で書く場所はない |
| `project.json` | SDK | 種類の記録 |

## App のメンバー（app.hpp で使えるもの）

`io.yaml` で選んだ信号の名前が、そのままメンバーの名前になります。

| 書き方 | 内容 |
|---|---|
| `信号名`（入力） | 受信した最新のメッセージ（`SharedPtr`）。まだ届いていなければ `nullptr` |
| `信号名_age_ms()`（入力） | 最後に受信してからの時間 ms。未受信なら無限大 |
| `信号名->publish(msg)`（出力） | 送信。呼んだときだけ届く |
| `on_信号名_`（入力） | 受信したときに呼ぶ処理（任意）。どの入力でも、`node.hpp` の区画 `init` に `on_信号名_ = [this](const auto& msg) { … };` と書いて登録する |
| `now()`、`get_logger()` など | `rclcpp::Node` のメンバー |

各信号の型とトピック名は `node.hpp` のコメントにあります。値を次の周期まで覚えておくには、`node.hpp` の区画 `members`（`USER CODE BEGIN members` から `USER CODE END members` までの間）にメンバー変数を書きます（例 `int count_ = 0;`）。`app.hpp` の関数からは、その名前でそのまま使えます。

## コードの決まり（rclcpp 準拠）

このフォルダの C++ は、rclcpp の API と C++ 標準ライブラリだけで書きます。S1 と SIM では rclcpp 互換の LWRCL でビルドし、同じソースを ROS 2 の rclcpp でもビルドできます（`CMakeLists.txt` が両方に対応）。

- 使ってよいもの: `rclcpp::Node` のメンバー（`create_subscription`、`create_publisher`、`create_wall_timer`、`now()`、`get_logger()`）、`RCLCPP_INFO` などのログ、ROS 2 標準のメッセージ型、C++17 の標準ライブラリ。
- 使わないもの: この SDK 独自のヘッダーやヘルパー（`sdk/` 以下の `.hpp`）、LWRCL だけにある API、Zenoh の API の直接呼び出し。
- サービス（`create_service`、`create_client`）は、ROS 2 の `ros2 service call` や rclcpp・rclpy のノードとの間でも使えます。
- 生成されるコード（`node.hpp`、`main.cpp`、`policy.hpp`）もこの決まりに従っています。

## コマンド

```bash
s1 project generate NAME      # io.yaml からコードを生成
s1 sim NAME --live            # SIM で 10 秒動かして記録（--seconds で変更）
s1 project build NAME --sim   # コンパイルだけ確認
s1 project build NAME         # 実機用（ARMv7）にビルド。機体には書き込まない
s1 project deploy NAME --sim  # SIM に常駐登録。--sim を外すと実機
```

## 制約

- `io.yaml` に書けるのは一覧にある信号名だけ。右側のトピック名は変えられるが、`/sim` は付けない。同じトピックを 2 回使えない。
- `io.yaml` を変えたら、ビルドの前に `s1 project generate NAME` を実行する。実行しないとビルドが止まる。
- 生成されるファイル（`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake`）では、USER CODE の区画の外を編集しない（次の生成で作り直される）。
- タイマーの関数は、その周期より短い時間で戻る。待ち合わせや無限ループを書かない。
- トピック名は相対名で、名前空間が前に付く（SIM は `/sim`、実機は `/s1_シリアル番号`）。コードにトピック名を直接書かず、`io.yaml` の信号を使う。
- 車体を動かす出力は `cmd_vel`（m/s、rad/s）か `wheel_rates`（rad/s、±4 以内）。送信が途切れると機体は止まる（実機の `cmd_vel` は約 200 ms 後）ので、動かし続けるには毎周期送る。実機では、四輪を浮かせて `s1 bench NAME --raised` で先に試す。
- `robomaster_msgs`（`GimbalCommand` を除く）、`foxglove_msgs`、`ffmpeg_image_transport_msgs` の型の信号（io.yaml の一覧で「SIM 専用」と書いたもの）は、SIM 専用です。SIM がその値を JSON 文字列（`std_msgs::msg::String`）にして中継するので、アプリには JSON 文字列で届きます。実機にはこの中継がないため、実機では届かず、送っても機体には届きません。この中継が動くのは `s1 sim` の実行中だけで、`s1 project deploy --sim` の常駐でも届かない。型は `node.hpp` のコメントで確認する。
- `s1 sim NAME` と `s1 bench NAME --raised` は、アプリを決まった時間だけ動かして終了させる。時間を決めて止めるのは `s1` コマンドの側で、アプリのコードに時間の制限は入っていない。アプリは止められるまで動き続ける。常駐させるには `s1 project deploy NAME` を使う。
