# NODE　プロジェクト NAME のノード（RoboMaster S1）

このフォルダは、プロジェクト NAME のノードの 1 つです。中身はふつうの C++ アプリと同じで、`main.cpp` がこのノード（`node.hpp` のクラス `App`）を作って `rclcpp::spin()` します。機体には `NAME-NODE` の名前で登録されます。

場所: `FOLDER`

## 手順

1. `io.yaml` で使う信号を選ぶ（使う行の `# ` を外す）。ノード同士のトピックは 2 通りです。(a) `s1 io` の一覧で inputs と outputs の両方にある信号（いまは `ball` だけ）は、送る側の `outputs` と受ける側の `inputs` に同じ名前で書く。(b) それ以外のデータは、`node.hpp` の `USER CODE BEGIN init` に rclcpp の `create_publisher` と `create_subscription` を自分で書く（トピック名は `local/my_topic` のような相対名にする）。型のヘッダーは区画 `includes` に `#include <sensor_msgs/msg/imu.hpp>` のように書くだけでよい。そのパッケージはビルドのたびに自動でリンクされる（`io.yaml` で選んでいなくてよい）。
2. `s1 project generate NAME` を実行する（プロジェクトの全ノードを生成する）。`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake` ができる。
3. `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に処理を書く。受信のたびに処理するには、`node.hpp` の `USER CODE BEGIN init` に書く。どの入力でも `on_信号名_ = [this](const auto&) { … };` で受信時の処理を登録できる（届いたメッセージは、信号名と同じ名前のメンバーに入っている）。
4. PC の SIM で確かめる: `s1 sim NAME --live`（プロジェクトの全ノードが SIM の上で動き、ログが表示される）。
5. 実機で動かす（実機）: `s1 project deploy NAME` → `s1 project start NAME`。このノードだけを操作するときは `NAME-NODE` を指定する。SIM の常駐で試すときは `--sim` を付ける。

`USER CODE BEGIN` と `USER CODE END` の間は、`s1 project generate` をやり直しても残ります。それ以外は `io.yaml` から作り直されます。

## ball（ImageMarker）を送る・読む

`ball` は、画像の上で見つけた 1 個の物体（中心、直径、色）を送る信号で、型は ROS 2 の標準メッセージ `visualization_msgs/msg/ImageMarker` です。rclcpp と標準メッセージだけで書けます。

```cpp
// 送るノード（io.yaml の outputs に ball）。app.hpp の区画 control などで
visualization_msgs::msg::ImageMarker msg;
msg.header.stamp.sec = camera_yuy2->header.stamp.sec;       // もとにした画像の撮影時刻
msg.header.stamp.nanosec = camera_yuy2->header.stamp.nanosec;
msg.ns = "ball";
msg.action = visualization_msgs::msg::ImageMarker::ADD;   // 0 = 見えている、REMOVE（1）= 見えていない
msg.position.x = 412;                  // 中心（画素。640×360 の画像で、左上が 0, 0）
msg.position.y = 231;
msg.scale = 52;                        // 見かけの直径（画素）
msg.fill_color.r = 0.87f;              // 色（0〜1）
msg.fill_color.g = 0.16f;
msg.fill_color.b = 0.15f;
msg.fill_color.a = 1;
ball->publish(msg);
```

```cpp
// 受け取るノード（io.yaml の inputs に ball）
if (!ball || ball->ns != "ball") return;
const bool seen = ball->action == visualization_msgs::msg::ImageMarker::ADD;
const int64_t taken = int64_t(ball->header.stamp.sec) * 1000000000 + ball->header.stamp.nanosec;  // 撮影時刻
const double age_s = (now().nanoseconds() - taken) / 1e9;  // 古さ（秒）
```

`header.stamp` には、もとにしたカメラ画像の撮影時刻を入れます。受け取る側は、この時刻で古さと重複を確かめられます。

モデルの入力と出力に `ball` のフィールドを使う場合は、`io.yaml` の `model:` に `ball.action`、`ball.position.x` のように書けば、`policy::observe` と `policy::command` が詰め替えます（`README-inference.md`）。

1 つのノードでは、`ball` を `inputs` か `outputs` の片方だけで選びます。完成例は `sdk/examples/s1-ball-follow` の `vision/vision.hpp`（送る側）と `plan/plan.hpp`（受け取る側）です。
