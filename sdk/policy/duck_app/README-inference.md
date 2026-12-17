# NAME　学習済みモデルを使う C++ アプリ（Microduck）

このフォルダは、学習用プロジェクトの結果から `duck project new NAME --from 学習名`（または `duck project export 学習名 NAME`）で作られました。学習したモデル（`model.onnx`）は、OSS の onnx2c で C のコード（`model.c`）に変換して入れてあります。入出力は学習時の `io.yaml` で決まっているので、通信とモデル呼び出しのコードもすべて生成済みで、そのままビルドして動かせます。SIM と機体で同じソースを使います。

アプリが使うのは duck_bridge のトピック（`microduck/odom`、`microduck/goal`、`microduck/cmd_vel` など）だけです。robotd のソケットや関節を直接は触りません。モデルが出す速度、頭、口の指令は duck_bridge が制限してから robotd に渡し、関節は純正の歩行ポリシーが動かします。

場所: `FOLDER`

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
- 作成済みの名前で `duck project new NAME --from 学習名` をもう一度実行しても、同じように自動生成の部分だけが作り直される。`io.yaml` と区画の中は残る。
- `--from` を付けて作り直すと、`model.c`、`model.hpp`、`model_reference.hpp`、`model.json` も学習結果から作り直される。

## しくみ

アプリは `rclcpp::Node` を継承したクラス `App` 1 つです。`node.hpp`（生成）に、`io.yaml` で選んだ信号の購読、配信と、`io.yaml` の `timers:` に書いたタイマーが書かれています（学習のひな形では `control: 100`。train.py の `DT` と同じ 0.1 s）。モデルは、既定では `odom` を受信したときに `App::control()` から呼ばれます（`io.yaml` の `model.trigger`）。odom は 50 Hz で届くので、周期（100 ms）より短い間隔の受信は間引きます。odom が周期の 1.5 倍より長く届かない間は、タイマーが `App::control()` を呼びます。`model.trigger: timer` と書くと、タイマーだけで呼びます。

`policy.hpp`（生成）は、受信したメッセージから配列 `x` を作り、`model.hpp` の `model::forward(x, y)` を呼び、`y` をメッセージに入れて送る関数です。`model::forward()` の中身は `model.c` にあります。学習結果の `model.onnx` から onnx2c（https://github.com/kraiskil/onnx2c）が生成した C のコードで、モデルの計算と重みが入っています。使うのは C の数学関数だけなので、機体に追加のライブラリは要りません。`main.cpp`（生成）は `App` を作って `rclcpp::spin()` します。`--self-test` で起動すると、通信を始めずに `model.c` の計算を `model_reference.hpp`（学習時の PyTorch の入出力）と照合します。`duck sim` と `duck project build --sim` は ctest で、`duck project deploy` は機体の上で、この自己試験を行います。

## 自分のコードを書く場所

| ファイル | 区画名 | 書くもの |
|---|---|---|
| `app.hpp` | `control` など、`io.yaml` の `timers:` の関数名 | その関数の中身。最初の行の関数がモデルを呼ぶ |
| `app.hpp` | `includes` | 追加の `#include`、自分の関数や定数 |
| `node.hpp` | `members` | `App` に足す変数や関数 |
| `node.hpp` | `init` | コンストラクタの最後に行う初期化 |
| `node.hpp` | `includes` | `members` や `init` で使う型の `#include` |

`timers:` の最初の行の関数（最初は `control`）の区画は、最初は `policy::step(*this);` の 1 行で、入力を読み、モデルを計算し、出力を送ります。モデルの出力を加工する、ほかの信号を使う、といった処理はここに書きます。次は、前進の速度（`y[0]` が `velocity.linear.x` の場合）を 0.3 m/s までにする例です。`std::clamp` を使うので、区画 `includes` に `#include <algorithm>` を書きます。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (!bridge_blocked().empty() || !policy::observe(*this, x)) {
        policy::stop(*this);                                  // 止められている間や入力が古い間は速度 0
        return;
    }
    model::forward(x, y);
    y[0] = std::clamp(y[0], 0.0f, 0.3f);                      // 例: 前進を 0.3 m/s までにする
    policy::publish(*this, policy::command(y));
    // USER CODE END control
}
```

`policy::step()` は、duck_bridge が動作を止めている間（`bridge_blocked()` が空でない）は速度 0 だけを送り、入力が未受信か `timeout_ms` より古いときは速度 0 を 1 回送ってから送信をやめ、モデルの出力が数値でないときは 0 を送って回数を表示します。自分で書き換えるときも、同じように止まる場合を書いてください。

## タイマー（周期）

周期ごとに呼ばれる関数は、`io.yaml` の `timers:` で決めます。1 行が 1 つのタイマーで、「関数名: 周期 ms」と書きます。

```yaml
timers:
  control: 100    # モデルを呼ぶ関数。odom の受信で呼び、この周期で間引く
  slow: 1000      # 行を増やすとタイマーが増える。App::slow() を 1 秒ごとに呼ぶ
```

- `duck project generate NAME` を実行すると、`node.hpp` に行ごとの `create_wall_timer` と関数の宣言が、`app.hpp` に同じ名前の関数と USER CODE 区画（上の例では `control` と `slow`）ができる。中身を区画に書く。
- 周期を変えるときは数値を直して `duck project generate NAME`。区画の中のコードは残る。モデルを呼ぶ周期は、学習の train.py の `DT` と同じにする。duck_bridge は速度が 300 ms 届かないと止めるので、それより十分短くする。
- 行を消すと、その関数と区画はなくなる。消える前の `app.hpp` は `app.hpp.bak` に残る。
- 関数名は英小文字、数字、`_`。信号名、C++ の予約語、`includes`、`init`、`members` は使えない。周期は 1〜60000 ms（小数可）。
- タイマーの関数はすべて同じスレッドで順に呼ばれる（`rclcpp::spin()`）。1 つの関数が長く止まると、ほかのタイマーと受信も遅れる。

## ファイル

| ファイル | 書く人 | 内容 |
|---|---|---|
| `app.hpp` | 生成＋自分 | タイマーから呼ばれる関数（最初は `App::control()`）。タイマーの関数名の区画と `includes` が自分のコード |
| `io.yaml` | 自分 | 信号の選択。変えたら `duck project generate NAME` |
| `CMakeLists.txt` | 自分 | ソースやライブラリを増やすときだけ編集。`add_executable` の行の実行ファイル名と `${ROBOT_MODEL_SOURCES}` は変えない。1 行目の `# duck-app-template 番号` は消さない（SDK のひな形が新しくなったら `duck project migrate NAME` で、自分の変更を残したまま更新できます） |
| `node.hpp` | 生成＋自分 | クラス `App`。選んだ信号の購読と配信、`timers:` のタイマー、`bridge_blocked()`。区画 `members`、`init`、`includes` が自分のコード |
| `policy.hpp` | 生成 | 入力の取り出し `observe()`、出力の組み立て `command()`、送信 `publish()`、速度 0 の送信 `stop()`、まとめて行う `step()` |
| `signals.cmake` | 生成 | 選んだ信号のメッセージパッケージ名と、モデルのソース名（`model.c`） |
| `main.cpp` | 生成 | `App` を作って `rclcpp::spin()`。`--self-test` と、止まったノードを終わらせる見張り |
| `model.c` | 学習結果 | モデルの計算と重み。`model.onnx` から onnx2c が生成した C のコード |
| `model.hpp` | 学習結果 | `model.c` を C++ から呼ぶ `model::forward(x, y)` |
| `model_reference.hpp` | 学習結果 | 自己試験で照合する、学習時の PyTorch の入力と出力 |
| `model.json` | SDK | 元の学習、入出力、`model.c` などの識別値 |
| `project.json` | SDK | 種類と、元の学習名の記録 |

「生成」のファイルに自分で書く場所はありません。「学習結果」のファイルも編集しません（モデルを変えるときは、学習用プロジェクトの `model.py` を直して学習し直します）。ビルド時に、自動生成の部分が `io.yaml` と、`model.c`、`model.hpp`、`model_reference.hpp` が作成時の内容と一致するか検査されます。USER CODE の区画の中は検査の対象外です。

## app.hpp で使えるもの

`io.yaml` で選んだ信号の名前が、そのまま `App` のメンバーの名前になります。

| 書き方 | 内容 |
|---|---|
| `信号名`（入力） | 受信した最新のメッセージ（`SharedPtr`）。まだ届いていなければ `nullptr` |
| `信号名_age_ms()`（入力） | 最後に受信してからの時間 ms。未受信なら無限大 |
| `信号名->publish(msg)`（出力） | 送信。呼んだときだけ届く |
| `bridge_blocked()` | duck_bridge が動作の指令を止めている理由（`picked_up`、`fallen`、`hold_off` など）。止めていなければ空 |
| `policy::observe(*this, x)` | 入力を `model.inputs` の順に `x` へ。未受信、`timeout_ms` より古い、数値でない入力があれば `false` |
| `model::forward(x, y)` | 学習済みモデル。`x` は `policy::inputs` 個、`y` は `policy::outputs` 個の `float` |
| `policy::command(y)` | `y` を出力メッセージに入れる。戻り値のメンバーは出力の信号名 |
| `policy::publish(*this, command)` | 出力を送る |
| `policy::stop(*this)` | 速度の出力に 0 を送る（頭と口はそのまま） |
| `policy::step(*this)` | 上をまとめて実行し、止まる場合も扱う |

`x` と `y` の並びは `policy.hpp` のコメントと `model.json` の `io` にあります。

## コードの決まり（rclcpp 準拠）

このフォルダの C++ は、rclcpp の API と C++ 標準ライブラリだけで書きます。SIM と機体では rclcpp 互換の LWRCL でビルドし、同じソースを ROS 2 の rclcpp でもビルドできます（`CMakeLists.txt` が両方に対応）。

- 使ってよいもの: `rclcpp::Node` のメンバー（`create_subscription`、`create_publisher`、`create_wall_timer`、`now()`、`get_logger()`）、`RCLCPP_INFO` などのログ、ROS 2 標準のメッセージ型、C++17 の標準ライブラリ。
- 使わないもの: この SDK 独自のヘッダーやヘルパー（`sdk/` 以下の `.hpp`）、LWRCL だけにある API、Zenoh の API の直接呼び出し、robotd のソケット。
- 生成されるコード（`node.hpp`、`main.cpp`、`policy.hpp`）もこの決まりに従っています。`model.c` と `model.hpp` は通信をしない計算だけのコードで、C と C++ の標準ライブラリだけを使います。

## 手順

```bash
duck sim NAME --x 1.0 --y 0.5 --live    # PC 用にビルドし、robotd SIM と duck_bridge につないで実行（目標は target を選んだアプリだけ）
duck project build NAME --sim           # SIM 用（x86_64、simapp_NAME）にビルドして自己試験
duck project generate NAME              # io.yaml を変えたあとに実行
duck project build NAME                 # 機体用（aarch64、app_NAME）にビルド。機体には書き込まない
duck project deploy NAME --sim          # SIM に常駐登録
duck project deploy NAME USER@HOST      # 機体に duck_bridge と一緒に常駐登録（USER@HOST を省くと duck select の機体）
```

機体で一度だけ試すときは、`duck project deploy NAME USER@HOST` → `duck project start NAME` → `duck record` → `duck project remove NAME` の順に使います。`duck bench` は以前の形式の CMake アプリ用で、このアプリには使えません。

## 制約

- モデルを変えたいとき（入出力、ネットワーク、重み）は、このフォルダではなく学習用プロジェクトを直して学習し、新しい名前で `duck project new 新しい名前 --from 学習名` を実行する。`model.c`、`model.hpp`、`model_reference.hpp`、`io.yaml` の `model:` を書き換えるとビルドが止まる。
- `io.yaml` で変えられるのは、トピック名、モデルが使わない追加の信号、`timers:`（モデルを呼ぶ周期と追加のタイマー）、`model.trigger`。タイマーは 1 つ以上要る。追加した信号は `app.hpp` から、メンバー `信号名`、`信号名->publish()` として使う。
- `timeout_ms` に書いた入力は、その時間より古いと推論をやめて速度 0 を送る。書かなかった入力は `default` の時間で、`default` もなければ 500 ms（学習のひな形の `timeout_ms: {default: 500}` と同じ）で同じように止まる。Microduck では、古い入力のまま推論を続ける設定はない。
- `duck sim NAME --x X --y Y` は、`io.yaml` で `target`（`microduck/goal`）を選んだアプリだけで使える。ダックが立ち上がってから、目標を 10 Hz で `microduck/goal` に配信し、終了時に真値で目標から 0.25 m 以内にいて転んでいなければ成功（`GOAL REPORT` の `"success": true`）。目標の距離に上限はない。目標のない実行は 10 秒（`--seconds` で変更）動かして記録するだけで、成否の判定はしない。
- 機体では、目標（`/duck_機体ID/microduck/goal`、`geometry_msgs/msg/Point`、odom 座標 m）を別のノードから配信する。
- duck_bridge は、速度を前後 ±0.4 m/s、左右 ±0.3 m/s、旋回 ±1.0 rad/s に制限し、指令が 300 ms 届かないと速度 0 を送る。持ち上げ、転倒、脱力の間は指令を転送しない。robotd を自分から有効にはしない。
- **機体ではダックが歩く。** 周囲を空け、持ち上げられる状態で試す。
- タイマーの関数は、その周期より短い時間で戻る。待ち合わせや無限ループを書かない。
- トピック名は相対名で、名前空間が前に付く（SIM は `/sim`、機体は `/duck_機体ID`）。コードにトピック名を直接書かず、`io.yaml` の信号を使う。
- io.yaml から作ったアプリは robotd SIM（MuJoCo）だけで動く。Isaac は使えない。
