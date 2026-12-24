# NAME　学習済みモデルを使う C++ アプリ（RoboMaster S1）

このフォルダは、学習用プロジェクトの結果から `s1 project new NAME --from 学習名` で作られました。学習したモデル（`model.onnx`）は、OSS の onnx2c で C のコード（`model.c`）に変換して入れてあります。入出力は学習時の `io.yaml` で決まっているので、通信とモデル呼び出しのコードもすべて生成済みで、そのままビルドして動かせます。SIM と実機で同じソースを使います。

場所: `FOLDER`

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
- 作成済みの名前で `s1 project new NAME --from 学習名` をもう一度実行しても、同じように自動生成の部分だけが作り直される。`io.yaml` と区画の中は残る。
- `--from` を付けて作り直すと、`model.c`、`model.hpp`、`model.json` も学習結果から作り直される。

## しくみ

アプリは `rclcpp::Node` を継承したクラス `App` 1 つです。`node.hpp`（生成）に、`io.yaml` で選んだ信号の購読、配信と、`io.yaml` の `timers:` に書いたタイマーが書かれています（最初は `control: 50`、つまり 50 ms ごとに `App::control()`）。タイマーが `App::control()` を呼びます。`policy.hpp`（生成）は、受信したメッセージから配列 `x` を作り、`model.hpp` の `model::forward(x, y)` を呼び、`y` をメッセージに入れて送る関数です。`model::forward()` の中身は `model.c` にあります。学習結果の `model.onnx` から onnx2c（https://github.com/kraiskil/onnx2c）が生成した C のコードで、モデルの計算と重みが入っています。使うのは C の数学関数だけなので、ロボットに追加のライブラリは要りません。`main.cpp`（生成）は `App` を作って `rclcpp::spin()` するだけです。

## 自分のコードを書く場所

| ファイル | 区画名 | 書くもの |
|---|---|---|
| `app.hpp` | `control` など、`io.yaml` の `timers:` の関数名 | その関数の中身。`timers:` に書いた周期で呼ばれる処理 |
| `app.hpp` | `includes` | 追加の `#include`、自分の関数や定数 |
| `node.hpp` | `members` | `App` に足す変数や関数 |
| `node.hpp` | `init` | コンストラクタの最後に行う初期化 |
| `node.hpp` | `includes` | `members` や `init` で使う型の `#include` |

`timers:` の最初の行の関数（最初は `control`）の区画は、最初は `policy::step(*this);` の 1 行で、入力を読み、モデルを計算し、出力を送ります。モデルの出力を加工する、ほかの信号を使う、といった処理はここに書きます。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);   // 入力が揃わなければ y は 0 のまま
    y[1] = std::clamp(y[1], -0.02f, 0.02f);                // 例: 2 番目の出力を制限
    policy::publish(*this, policy::command(y));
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
| `app.hpp` | 生成＋自分 | タイマーから呼ばれる関数（最初は `App::control()`）。タイマーの関数名の区画と `includes` が自分のコード |
| `io.yaml` | 自分 | 信号の選択。変えたら `s1 project generate NAME` |
| `CMakeLists.txt` | 自分 | ソースやライブラリを増やすときだけ編集。実行ターゲット名 `s1_app` と `${ROBOT_MODEL_SOURCES}` は変えない。1 行目の `# s1-app-template 番号` は消さない |
| `node.hpp` | 生成＋自分 | クラス `App`。選んだ信号の購読と配信、`timers:` のタイマー。区画 `members`、`init`、`includes` が自分のコード |
| `policy.hpp` | 生成 | 入力の取り出し `observe()`、出力の組み立て `command()`、送信 `publish()`、まとめて行う `step()` |
| `signals.cmake` | 生成 | 選んだ信号のメッセージパッケージ名と、モデルのソース名（`model.c`） |
| `main.cpp` | 生成 | `App` を作って `rclcpp::spin()` |
| `model.c` | 学習結果 | モデルの計算と重み。`model.onnx` から onnx2c が生成した C のコード |
| `model.hpp` | 学習結果 | `model.c` を C++ から呼ぶ `model::forward(x, y)` |
| `model.json` | SDK | 元の学習、入出力、`model.c` と `model.hpp` の識別値 |
| `project.json` | SDK | 種類の記録 |

「生成」のファイルに自分で書く場所はありません。「学習結果」のファイルも編集しません（モデルを変えるときは、学習用プロジェクトの `model.py` を直して学習し直します）。ビルド時に、自動生成の部分が `io.yaml` と、`model.c` と `model.hpp` が作成時の内容と一致するか検査されます。USER CODE の区画の中は検査の対象外です。

## app.hpp で使えるもの

`io.yaml` で選んだ信号の名前が、そのまま `App` のメンバーの名前になります。

| 書き方 | 内容 |
|---|---|
| `信号名`（入力） | 受信した最新のメッセージ（`SharedPtr`）。まだ届いていなければ `nullptr` |
| `信号名_age_ms()`（入力） | 最後に受信してからの時間 ms。未受信なら無限大 |
| `信号名->publish(msg)`（出力） | 送信。呼んだときだけ届く |
| `policy::observe(*this, x)` | 入力を `model.inputs` の順に `x` へ。揃わなければ `false` |
| `model::forward(x, y)` | 学習済みモデル。`x` は `policy::inputs` 個の `model::Input`（ふつうは `float`）、`y` は `policy::outputs` 個の `float` |
| `policy::command(y)` | `y` を出力メッセージに入れる。戻り値のメンバーは出力の信号名 |
| `policy::publish(*this, command)` | 出力を送る |
| `policy::step(*this)` | 上の 4 つをまとめて実行。入力が揃わない、または出力が数値でないときは 0 を送る。出力に `ball.action` があるモデル（球の検出）は、その場合 `ball.action` を 1（写っていない）にして送り、最初の入力が届くまでは何も送らない |

`x` と `y` の並びは `policy.hpp` のコメントと `model.json` の `io` にあります。

## 画像を丸ごと入力にするモデル

`io.yaml` の `model.inputs` に `camera_yuy2.data.*` のように `.*` で終わるフィールドを書くと、その配列全体（カメラ画像ならバイト列そのまま）がモデルの入力になります。この形の入力は、`model.inputs` の 1 行だけにします。縮小や色の変換は ONNX のモデルの中に入れます。

- `model::Input` はモデルの入力の型です（onnx2c が ONNX から読み取る。画像のバイト列なら `uint8_t`）。`policy::inputs` は配列の要素数（640×360 YUY2 なら 460800）です。
- 大きいので、`x` はスタックではなく静的な領域に置きます（`static model::Input x[policy::inputs];`）。
- `policy::observe` は、入力の時刻が `timeout_ms` より古いとき、要素数が違うときに `false` を返します。
- `io.yaml` の `model.trigger: 信号名` を書くと、その信号が届くたびに `timers:` の最初の関数を呼びます（周期より早くは呼ばない）。タイマーは、入力が届かない間の見張りになります。

完成例は `sdk/examples/s1-ball-follow` の `vision`（カメラ画像 → ボールの検出 7 値）です。

## コードの決まり（rclcpp 準拠）

このフォルダの C++ は、rclcpp の API と C++ 標準ライブラリだけで書きます。S1 と SIM では rclcpp 互換の LWRCL でビルドし、同じソースを ROS 2 の rclcpp でもビルドできます（`CMakeLists.txt` が両方に対応）。

- 使ってよいもの: `rclcpp::Node` のメンバー（`create_subscription`、`create_publisher`、`create_wall_timer`、`now()`、`get_logger()`）、`RCLCPP_INFO` などのログ、ROS 2 標準のメッセージ型、C++17 の標準ライブラリ。
- 使わないもの: この SDK 独自のヘッダーやヘルパー（`sdk/` 以下の `.hpp`）、LWRCL だけにある API、Zenoh の API の直接呼び出し。
- 生成されるコード（`node.hpp`、`main.cpp`、`policy.hpp`）もこの決まりに従っています。`model.c` と `model.hpp` は通信をしない計算だけのコードで、C と C++ の標準ライブラリだけを使います。

## 手順

```bash
s1 sim NAME --live            # PC 用にビルドし、SIM に一時配置して実行
s1 project build NAME --sim   # コンパイルだけ確認
s1 project generate NAME      # io.yaml を変えたあとに実行
s1 project build NAME         # 実機用（ARMv7）にビルド。機体には書き込まない
s1 project deploy NAME        # 実機に常駐登録（--sim を付けると SIM）
```

## 制約

- モデルを変えたいとき（入出力、ネットワーク、重み）は、このフォルダではなく学習用プロジェクトを直して学習し、新しい名前で `s1 project new 新しい名前 --from 学習名` を実行する。`model.c`、`model.hpp`、`io.yaml` の `model:` を書き換えるとビルドが止まる。
- `io.yaml` で変えられるのは、トピック名、モデルが使わない追加の信号、`timers:`（モデルを呼ぶ周期と追加のタイマー）。タイマーは 1 つ以上要る。追加した信号は `app.hpp` から、メンバー `信号名`、`信号名->publish()` として使う。
- `s1 sim NAME` は、モデルが `pose` と `target` を入力、`velocity` を出力に使う場合、目標到達試験になる。試験側が目標点（既定は前 0.2 m、左 0.1 m。`--x`、`--y` で変更、原点から 5 cm より遠く 30 cm 以内）を配信し、`/rl/cmd_vel` で仮想機体を動かす。合格の条件は、5 cm 以内に入って停止することと、途中で `/odom` を止めたときに 0.3 秒以内に出力が 0 になること（`io.yaml` の `timeout_ms: {pose: 200}` がこれを保証する）。
- それ以外のモデルでは、`s1 sim NAME` はアプリを 10 秒（`--seconds` で変更）動かして記録するだけで、成否の判定はしない。
- `velocity`（`/rl/cmd_vel`）を送っても車輪は直接動かない。実機や常駐の SIM で車体を動かすには `cmd_vel`（`/cmd_vel`）へ送る。実機で動かす前に、四輪を浮かせて `s1 bench NAME --raised` で試す。
- タイマーの関数は、その周期より短い時間で戻る。待ち合わせや無限ループを書かない。
- トピック名は相対名で、名前空間が前に付く（SIM は `/sim`、実機は `/s1_シリアル番号`）。コードにトピック名を直接書かず、`io.yaml` の信号を使う。
- `robomaster_msgs`（`GimbalCommand` を除く）などの一部の型は、SIM では JSON 文字列（`std_msgs::msg::String`）で届く。型は `node.hpp` のコメントで確認する。この変換が動くのは `s1 sim` の実行中だけで、`s1 project deploy --sim` の常駐では届かない。
