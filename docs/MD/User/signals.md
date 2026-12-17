# YAML で信号を選ぶ

[VS Code から desktop に接続](../../../dev-env/VSCode-WSL.md) して、`/robo-dev-env` の統合ターミナルで実行します。

## 実機と SIM で同じ YAML を使う

`io.yaml` には共通名を書きます。生成した LWRCL コードは相対名で購読・配信し、SIM ではノードの Namespace が `/sim` になります。YAML に `/sim` を付けると生成時にエラーになります。実機のアプリでは S1 は `/s1_シリアル番号`、Microduck は `/duck_機体ID` を先頭に付けて観測します。機体固有の接頭辞も YAML に書き込みません。

| 信号 | YAML の共通名 | SIM での表示・記録名 |
|---|---|---|
| Microduck IMU | `/microduck/imu` | `/sim/microduck/imu` |
| Microduck オドメトリ（duck_bridge） | `/microduck/odom` | `/sim/microduck/odom` |
| Microduck 速度指令（duck_bridge） | `/microduck/cmd_vel` | `/sim/microduck/cmd_vel` |
| S1 オドメトリ | `/odom` | `/sim/odom` |
| S1 推論結果 | `/rl/cmd_vel` | `/sim/rl/cmd_vel` |
| S1 車体速度指令 | `/cmd_vel` | `/sim/cmd_vel` |
| S1 ジンバル速度指令 | `/cmd_gimbal` | `/sim/cmd_gimbal` |

手動で ROS CLI から SIM を操作する場合は右列の完全名を使います。Namespace はアクセス制御ではありません。独自コードで絶対名を指定したり、実機宛てにリマップしたりすると、この区別を迂回できます。独自の Publisher でも `cmd_vel` のように相対名を使ってください。

旧版の Microduck の `sim_velocity` は `sdk_velocity` に置き換えて再ビルドします。旧版の S1 のプロジェクトは、新しい名前で作り直し、独自の処理を `app.hpp` に移してください。

## 1　機種別の一覧を開く

| 機種 | 編集用の一覧ができる操作 | 編集するファイル |
|---|---|---|
| S1 のアプリ | `s1 project new myapp` | `workspace/s1/app/myapp/io.yaml` |
| S1 の学習 | `s1 project new mytraining --training` | `workspace/s1/training/mytraining/io.yaml` |
| Microduck のアプリ | `duck project new myduck` | `workspace/microduck/app/myduck/io.yaml` |
| Microduck の学習 | `duck project new ducktrain --training` | `workspace/microduck/training/ducktrain/io.yaml` |

一覧だけ見ることもできます。次のコマンドは標準出力に YAML を表示します。

```bash
duck io > duck-io.yaml
s1 io > s1-io.yaml
```

どちらの機種も、学習用プロジェクトの io.yaml が学習に使われ、学習結果から作る推論アプリ（`--from`）には、その写しが入ります。推論アプリに別の io.yaml を使うときは、作成時に `--io ファイル` を付けます（`model:` は学習時と同じにします）。

**以前の形式**　以前の形式の Microduck の学習パッケージ（`duck train 名前 --legacy-package` で作るもの）だけは、最初に使う信号の選択を `duck train walk00 --legacy-package --io duck-io.yaml` で指定し、既存の学習結果には `duck learn init walk00` で不足ファイルだけを追加できます。

## 2　使う行のコメントを外す

信号の各行はコメントになっています。必要な行の先頭の `# ` を取り除き、空白 2 個の字下げを残します。右側の型名と説明はそのまま残せます。`inputs` はアプリが受け取る信号、`outputs` はアプリから送る信号です。

Microduck で IMU と関節状態を受け取り、duck_bridge 経由の速度指令用 Publisher を用意する例です。

```yaml
robot: microduck
inputs:
  imu: /microduck/imu  # sensor_msgs/msg/Imu
  joints: /microduck/joint_states  # sensor_msgs/msg/JointState
  # pose: /microduck/base_pose  # geometry_msgs/msg/PoseStamped
outputs:
  velocity: /microduck/cmd_vel  # geometry_msgs/msg/Twist
```

S1 で IMU と車体状態を受け取り、文字列の出力先を用意する例です。

```yaml
robot: s1
inputs:
  imu: /imu
  state: /state
  # battery: /battery
outputs:
  hello: /user/hello
```

行の左側の識別子で [SDK の信号一覧](../../../sdk/policy/signals.yaml) から型を決めます。右側のトピックは絶対名で変更できます。配信元が起動していない信号は届きません。特に Isaac、MuJoCo、robotd、関節制御ノードは配信する信号が異なります。Microduck の `state` は JSON で、関節角、目標角、速度、電流、IMU、オドメトリなどを含みます。機体や配信元によって欠ける項目があります。

学習用プロジェクトでは、信号を選んだうえで、末尾の `model:` にモデルの入出力を書きます。書き方は [S1 の 02 の手順 4](RoboMaster-S1/02-project.md)、[Microduck の 02](Microduck/02-mujoco.md) と、プロジェクトの README.md にあります。以前の形式の Microduck の学習パッケージでは、追加の信号を選んでも、学習時の観測ベクトルやニューラルネットの次元は変わりません。

## 3　C++ を生成する

どちらの機種も、`io.yaml` を編集するたびに次を実行します。

```bash
s1 project generate myapp
cat /robo-dev-env/workspace/s1/app/myapp/node.hpp
duck project generate myduck
cat /robo-dev-env/workspace/microduck/app/myduck/node.hpp
```

`node.hpp` に、アプリのノード（`rclcpp::Node` を継承したクラス `App`）が生成されます。選んだ信号の購読と配信、`io.yaml` の `timers:` に書いたタイマーが入っています。`timers:` は「関数名: 周期 ms」を 1 行ずつ書く欄で、最初は `control: 50`（50 ms ごとに `App::control()`）です。周期の数値を変える、行を増やす（例 `slow: 1000`）と、生成されるタイマーと `app.hpp` の関数が変わります。`signals.cmake` にはリンクするメッセージパッケージが入ります。自分の処理は `app.hpp` の `App::control()` に書きます。生成されるファイルでは、`// USER CODE BEGIN 区画名` から `// USER CODE END 区画名` までの間が自分のコードです。もう一度生成すると、区画の中はそのまま残り、区画の外は `io.yaml` から作り直されます。学習済みモデルを使うアプリ（`s1 project new mycontroller --from mytraining`、`duck project new mygoalapp --from mygoal`）は、作成と同時に生成まで終わります。Microduck の node.hpp は、選んだ信号のほかに duck_bridge の状態 `microduck/status` も購読し、`bridge_blocked()` で duck_bridge が指令を止めている理由を返します。

**以前の形式**　以前の形式の Microduck の学習パッケージ（`duck train 名前 --legacy-package` で作るもの）は、学習済みの結果からビルドするたびに生成します。

```bash
duck learn build walk00
cat /robo-dev-env/workspace/microduck/results/training/walk00/project/signals.hpp
```

この形式では `signals.hpp` に購読・配信のコードが入り、処理は `workspace/microduck/training/walk00/signal_control.hpp` の `on_signals` に書きます。次のビルド時に、結果フォルダの project にコピーされます。

## 4　受け取った値を使う

どちらの機種も、選んだ信号の名前がそのまま `App` のメンバーになります。入力は受信した最新のメッセージで、初回の受信までは `nullptr` です。`信号名_age_ms()` は最後に受信してからの時間（ms）を返すので、鮮度が必要な用途ではこれも確認します。上の S1 の例では、`app.hpp` を次のように書けます。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    if (!imu || !state) return;
    std_msgs::msg::String msg;
    msg.data = std::to_string(imu->angular_velocity.z);
    hello->publish(msg);
    // USER CODE END control
}
```

```bash
s1 sim myapp
```

`workspace/s1/results/sessions/myapp/sim-日時/report.json` の `counts` で `/sim/user/hello` の件数を確認できます。出力は `publish` を呼んだときだけ送信されます。Microduck の例は [05 の 4 章](Microduck/05-sil.md) にあります（`duck sim myduck` の記録は `workspace/microduck/results/recordings/robotd-sil-日時/`）。

S1 の `joints` は 6 関節です。先頭の 4 要素が左前、右前、左後、右後の車輪、続いて `gimbal_joint` と `blaster_joint` です。要素数を 4 と決めず、`name` で関節を探してください。以前の `joints_p` は削除しました。`io.yaml` で選んでいる場合は、その行を消して `joints` を使います。

S1 の出力 `gimbal` は、ジンバルの角速度（rad/s）を送ります。`yaw_speed` は左、`pitch_speed` は砲身が下がる側が正です。実機ではまだ試していないため、使う前に [最初に動かす手順](../Technical/RoboMaster-S1/06-s1-topics.md#ジンバルを動かす) を確認してください。この型は SIM でも実機と同じ形で送信します。

次は、`io.yaml` で入力の `joints` と出力の `gimbal` を選び、左へ約 0.3 rad 向いたところで止める例です。

```cpp
#pragma once
#include "node.hpp"
#include <algorithm>

inline void App::control() {
    if (!joints) return;
    const auto found = std::find(joints->name.begin(), joints->name.end(), "gimbal_joint");
    if (found == joints->name.end()) return;
    const double yaw = joints->position.at(found - joints->name.begin());

    robomaster_msgs::msg::GimbalCommand command;
    command.yaw_speed = yaw < 0.3 ? 0.2 : 0.0;  // rad/s、左が正
    gimbal->publish(command);
}
```

`control()` は 50 ms ごと（`timers:` の初期値）に呼ばれます。送信が 300 ms 途切れると、ジンバルは止まります。実機では `s1 bench` で実行している間だけ動きます。

以前の形式の Microduck の学習パッケージの `on_signals` では、`std::atomic_load(&signals.imu)` で入力を読み、`signals.sdk_velocity->publish(msg)` で出力を送ります。

SIM のほかの `robomaster_msgs`、`ffmpeg_image_transport_msgs`、`foxglove_msgs`（H.264 の `camera`）は `/sim/s1/io/識別子` に JSON（std_msgs/msg/String）で渡します。この変換が動くのは `s1 sim` の実行中です。画像の画素を実機と SIM の両方で使うアプリでは、標準型の `camera_raw`（NV12）を選んでください。実機は [標準トピック](../Technical/RoboMaster-S1/06-s1-topics.md) と追加ノードを使います。Microduck の stock ビルドにはこの機能はありません。
