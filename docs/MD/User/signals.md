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

### Microduck の似た名前の信号

| やりたいこと | 選ぶ信号 | 選ばない信号 |
|---|---|---|
| 歩かせる（速度指令を送る） | outputs の `velocity`（`/microduck/cmd_vel`） | `sdk_velocity`（`/microduck/sdk/cmd_vel`）は互換用の速度指令で、新しいアプリでは使いません。両方から送ると、duck_bridge は先に送っている方だけを使い、もう片方は送信が止まるまで受け付けません |
| duck_bridge の状態（持ち上げ、転倒、指令を止めている理由）を見る | inputs の `robot_status`（`/microduck/status`）。アプリは選ばなくても自動で購読し、`bridge_blocked()` で理由を返します | `status`（`/microduck/lwrcl_status`）は PC の観測ノードが SIM の受信数を数えるための開発用です |

io.yaml の末尾のコメントにある `relay:` は、上級者向けの Native 方式（`--backend native`）だけで使います。Microduck のユーザーガイドの手順（Zenoh）では書きません。書き方は 5 章と同じで、Microduck の `zenoh_to_native` に書けるのは `odom`、`pose`、`imu` だけです。

字下げを忘れて信号の行を行の先頭から書くと（例 `odom:` が `inputs:` と同じ位置）、`project generate` が「odom は信号名ですが、字下げがありません」と表示し、正しい形を示します。

S1 で IMU と関節状態を受け取り、文字列の出力先を用意する例です。

```yaml
robot: s1
inputs:
  imu: /imu
  joints: /joint_states
  # battery: /battery
outputs:
  hello: /user/hello
```

S1 の一覧で「SIM 専用（アプリには JSON 文字列で届く）」や「SIM 専用（JSON 文字列で送る）」とある信号（`state`、`chassis`、`speeds`、`cmd_wheels` など）は、`s1 sim` の中でだけ使えます。選んだアプリを実機用にビルドすると（`s1 project build`、`s1 project deploy`、`s1 bench`）、「… は SIM 専用の信号です」と表示して止まります。実機でも使うアプリでは、説明に SIM 専用と書いていない信号を選びます。

行の左側の識別子で [SDK の信号一覧](../../../sdk/policy/signals.yaml) から型を決めます。右側のトピックは絶対名で変更できます。配信元が起動していない信号は届きません。特に Isaac、MuJoCo、robotd、関節制御ノードは配信する信号が異なります。Microduck の `state` は JSON で、関節角、目標角、速度、電流、IMU、オドメトリなどを含みます。機体や配信元によって欠ける項目があります。

学習用プロジェクトでは、信号を選んだうえで、末尾の `model:` にモデルの入出力を書きます。書き方は [S1 の学習 API](../Technical/RoboMaster-S1/13-training.md)、[Microduck の 02](Microduck/02-mujoco.md) と、プロジェクトの README.md にあります。

## 3　C++ を生成する

どちらの機種も、`io.yaml` を編集するたびに次を実行します。

```bash
s1 project generate myapp
cat /robo-dev-env/workspace/s1/app/myapp/node.hpp
duck project generate myduck
cat /robo-dev-env/workspace/microduck/app/myduck/node.hpp
```

`node.hpp` に、アプリのノード（`rclcpp::Node` を継承したクラス `App`）が生成されます。選んだ信号の購読と配信、`io.yaml` の `timers:` に書いたタイマーが入っています。`timers:` は「関数名: 周期 ms」を 1 行ずつ書く欄で、最初は `control: 50`（50 ms ごとに `App::control()`）です。周期の数値を変える、行を増やす（例 `slow: 1000`）と、生成されるタイマーと `app.hpp` の関数が変わります。`signals.cmake` には、選んだ信号のメッセージパッケージが入ります（ソースで `#include` したほかのメッセージパッケージは、ビルドのときに自動でリンクされます。6 章）。自分の処理は `app.hpp` の `App::control()` に書きます。生成されるファイルでは、`// USER CODE BEGIN 区画名` から `// USER CODE END 区画名` までの間が自分のコードです。もう一度生成すると、区画の中はそのまま残り、区画の外は `io.yaml` から作り直されます。学習済みモデルを使うアプリ（`s1 project new mycontroller --from mytraining`、`duck project new mygoalapp --from mygoal`）は、作成と同時に生成まで終わります。Microduck の node.hpp は、選んだ信号のほかに duck_bridge の状態 `microduck/status` も購読し、`bridge_blocked()` で duck_bridge が指令を止めている理由を返します。

## 4　受け取った値を使う

どちらの機種も、選んだ信号の名前がそのまま `App` のメンバーになります。入力は受信した最新のメッセージで、初回の受信までは `nullptr` です。`信号名_age_ms()` は最後に受信してからの時間（ms）を返すので、鮮度が必要な用途ではこれも確認します。上の S1 の例では、`app.hpp` を次のように書けます。

```cpp
inline void App::control() {
    // USER CODE BEGIN control
    if (!imu || !joints) return;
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

S1 の `joints` は 6 関節です。先頭の 4 要素が左前、右前、左後、右後の車輪、続いて `gimbal_joint` と `blaster_joint` です。要素数を 4 と決めず、`name` で関節を探してください。

S1 の出力 `gimbal` は、ジンバルの角速度（rad/s）を送ります。`yaw_speed` は左、`pitch_speed` は砲身が下がる側が正です。実機ではまだ試していないため、使う前に [最初に動かす手順](../Technical/RoboMaster-S1/06-s1-topics.md#ジンバルを動かす) を確認してください。この型は SIM でも実機と同じ形で送信します。

次は、`io.yaml` で入力の `joints` と出力の `gimbal` を選び、左へ約 0.3 rad 向いたところで止める例です。`s1 project generate` の後に、`app.hpp` の区画 `includes` に次の 1 行を書きます。

```cpp
// USER CODE BEGIN includes
#include <algorithm>
// USER CODE END includes
```

同じ `app.hpp` の `App::control()` の中の、`// USER CODE BEGIN control` と `// USER CODE END control` の間に次を書きます。区画の外の行は生成されたまま残します。

```cpp
    // USER CODE BEGIN control
    if (!joints) return;
    const auto found = std::find(joints->name.begin(), joints->name.end(), "gimbal_joint");
    if (found == joints->name.end()) return;
    const double yaw = joints->position.at(found - joints->name.begin());

    robomaster_msgs::msg::GimbalCommand command;
    command.yaw_speed = yaw < 0.3 ? 0.2 : 0.0;  // rad/s、左が正
    gimbal->publish(command);
    // USER CODE END control
```

`control()` は 50 ms ごと（`timers:` の初期値）に呼ばれます。送信が 300 ms 途切れると、ジンバルは止まります。実機と常駐の SIM では、監視付きの実行の間だけ動きます。監視付きの実行は、`s1 bench`（一時実行）と `s1 project start 名前 --supervised`（登録したアプリ。SIM では `--sim` も付ける）の 2 つです。`s1 sim` の一時実行では、そのまま動きます。

SIM のほかの `robomaster_msgs`、`ffmpeg_image_transport_msgs`、`foxglove_msgs`（H.264 の `camera`）は `/sim/s1/io/識別子` に JSON（std_msgs/msg/String）で渡します。この変換が動くのは `s1 sim` の実行中です。画像の画素を実機と SIM の両方で使うアプリでは、標準型の `camera_raw`（NV12）を選んでください。実機は [標準トピック](../Technical/RoboMaster-S1/06-s1-topics.md) と追加ノードを使います。Microduck の stock ビルドにはこの機能はありません。

## 5　S1 の通信方式を選び、relay と runtime を書く

S1 の実機用アプリは、配布するときに通信方式（LWRCL のバックエンド）を選びます。ソースと `io.yaml` は同じままで、コマンドの `--backend` だけを変えます。

```bash
s1 project build myapp --backend zenoh
s1 project build myled --backend native
```

ここで `myled` は、入力 `joints` と出力 `led_color` を選び、下の `relay` の例を書いたアプリです。`raw` を使うアプリ（02 の `myapp` など）は Native では動かないので、Zenoh を使います。

| 方式 | 内容 | io.yaml の `relay`、`runtime` |
|---|---|---|
| Zenoh | アプリが機体の Zenoh で直接通信します。PC からも Wi-Fi で同じトピックを観測できます | 読み込みますが、使いません |
| Native | アプリは機体の中の共有メモリ（LWRCL Native）で通信します。機体の Zenoh の信号とは、機体内の中継（relay）を通してやり取りします | どちらか一方が必要です |

`--backend` を省略すると、`s1 config` に保存した `lwrcl.backend` の値を使います。初期値は `zenoh` です。SIM（`--sim`）では Zenoh を使います。`--sim` の deploy に `--backend native` を付けるとエラーになります。

### relay（Native だけで使う中継）

`relay` には、中継する信号の名前を向きごとに書きます。

```yaml
relay:
  zenoh_to_native: [joints]       # 機体 → アプリ
  native_to_zenoh: [led_color]    # アプリ → 機体
```

- 書く名前は、同じ `io.yaml` の `inputs` か `outputs` で選んだ信号です。
- `zenoh_to_native` に書けるのは、入力の標準トピックの `pose`、`imu`、`joints`、`camera_yuy2`、`camera_gray`、`camera_patches`、`camera_small`、`ball` だけです。トピック名を変えた信号は書けません。
- 同じ信号を両方の向きに書くことはできません。

### runtime: {ipc_group}（Native のアプリの組）

```yaml
runtime:
  ipc_group: myproject
```

IPC グループは、同じ共有メモリの領域を使う Native アプリの組です。同じ `ipc_group` を書いた Native アプリ同士は、中継を通らずに直接通信します。名前は英小文字で始まる 32 文字以内で、英小文字、数字、`_`、`-` を使えます。`s1 project node add` は、ノードの `io.yaml` にプロジェクト名の `ipc_group` を書きます。

### Native で守る決まり

ビルドのとき（`signal_io.py` と `s1 project build|deploy`）に、次の決まりを確かめます。

| 決まり | 守らないとき |
|---|---|
| Native のアプリには、`relay` に 1 つ以上の信号を書くか、`runtime: ipc_group` を書く | ビルドが止まります |
| 選んだ入力は、`relay.zenoh_to_native` に書く（`ipc_group` のアプリの `camera_yuy2` と `ball` は不要）。`raw` や `target` など中継できない入力は選ばない | ビルドが止まり、届かない入力の名前と書き方が表示されます。`ipc_group` のアプリでは、同じ組のアプリが送る場合に限り届くので、注意の表示だけです |
| 機体のほかのプログラムや PC に届ける出力は `relay.native_to_zenoh` に書く | 書いていない出力の名前が注意として表示されます（`ipc_group` のアプリでは表示しません） |
| `ipc_group` を書いたアプリには、`camera_yuy2` が中継なしで直接届く。`relay.zenoh_to_native` に `camera_yuy2` を書かない | 画像が二重に届くので、エラーになります |
| `ipc_group` のない Native アプリで `camera_yuy2` を使うときは、`relay.zenoh_to_native: [camera_yuy2]` を書く | ビルドが止まります |
| `camera_gray`、`camera_patches`、`camera_small` は Native 専用で、`relay.zenoh_to_native` に書く | Zenoh ではビルドが止まります。Native で `relay` に書かないとエラーになります |

Zenoh では `relay` と `runtime` を使わないので、この表の決まりのうち `camera_gray`、`camera_patches`、`camera_small` 以外は関係ありません。

**実機での確認の状況**　`camera_yuy2` と `follow_rates` は、一覧では Native と Zenoh（`follow_rates` は SIM と実機）の両方で使える信号です。ただし、今の版の機体側の処理は、まだ実機で動かしていません。対象は、Native の `ipc_group` と中継（relay）、Native でカメラ画像を直接受け取る処理、Zenoh で `camera_yuy2` と `follow_rates` を扱う処理です。実機での測定は、これらを今の形にまとめる前の版で行ったものです。SIM は Zenoh だけを使うので、Native の処理は SIM では確かめられません。初めて実機で使うときは、[10 の駆動試験](RoboMaster-S1/10-ball-pair.md#5任意の駆動試験) と同じように、四輪を浮かせて試してください。

## 6　ノードの間で信号をやり取りする

1 つのプロジェクトを複数のノード（プログラム）に分けると、ノードの間でデータを送る必要があります。ノードの作り方は [02 の「複数のノードに分ける」](RoboMaster-S1/02-project.md#複数のノードに分ける) にあります。ノードの間のトピックは、次の 2 通りで作ります。

**(a) 一覧で inputs と outputs の両方にある信号を使う。** `s1 io` の一覧で inputs と outputs の両方にある信号は、送るノードの `outputs` と受け取るノードの `inputs` に同じ名前で書くとつながります。いまは `ball`（画像の上で見つけた 1 個の物体の中心、直径、色。ROS 2 の標準メッセージ `visualization_msgs/msg/ImageMarker`）だけです。1 つのノードの中で、同じ信号を inputs と outputs の両方に書くことはできません。値の入れ方と読み方のコード例は、`s1 project node add` で作ったノードの README.md の「ball（ImageMarker）を送る・読む」にあります。

```yaml
# 送るノードの io.yaml
outputs:
  ball: /local/ball
```

```yaml
# 受け取るノードの io.yaml
inputs:
  ball: /local/ball
```

**(b) rclcpp の publisher と subscription を自分で書く。** それ以外のデータは、`node.hpp` の区画 `init` に rclcpp の `create_publisher` と `create_subscription` を書きます。トピック名は `local/my_topic` のような相対名にします。相対名には、機体の名前空間（実機は `/s1_シリアル番号`）が前に付きます。作った publisher と subscription を保つ変数は、区画 `members` に書きます。

自分で作ったトピックも記録に入ります。`duck sim` と `duck record --sim` は `/sim` の下の全部のトピックを、`s1 sim` は `/sim` の下の S1 のトピック全部（カメラの画像は一覧のものだけ）を、`s1 record --sim` は一覧のトピックと `/sim/local/…` を記録します。S1 の実機の記録では、`名前空間/local/…` のトピックが入ります（Microduck の実機の記録に自分のトピックを入れる処理は、まだ実機で確かめていません）。

サービス（`create_service`、`create_client`）も使えます。デスクトップの端末から `ros2 service list` で一覧し、`ros2 service call /sim/local/reset std_srvs/srv/Trigger` のように呼べます。ROS 2 の rclcpp や rclpy のノードとの間でも、どちら向きでも呼べます。

メッセージの型のヘッダーは、区画 `includes` に `#include <sensor_msgs/msg/imu.hpp>` のように書きます。`io.yaml` で選んでいないパッケージ（`sensor_msgs`、`std_srvs`、`diagnostic_msgs` など）の型でも、ほかに書くことはありません。ビルドのたびに、プロジェクトのソース（`app.hpp`、`node.hpp` と自分で足したファイル）の `#include <パッケージ/msg/…>` と `<パッケージ/srv/…>` を探し、そのパッケージを自動でリンクします。これは SDK の LWRCL を使うビルド（SIM 用と、機体用の Zenoh・Native）で行います。PC の ROS 2（本物の rclcpp）でビルドするときは、生成した `signals.cmake` が同じように `#include` を探し、そのパッケージを `find_package` します（ROS 2 に入っているパッケージだけ）。Microduck の `stock` のビルドでは行いません。`#include` を足したあとに `s1 project generate` をやり直す必要もありません。SDK にないパッケージを書くと、ビルドの最初に「メッセージパッケージ foo_msgs は、SIM 用（PC）のビルドで使える SDK にありません」のように名前とファイルが表示され、使えるパッケージの一覧が続きます。

### 受信したときに処理する

入力に選んだ信号には、どれも `node.hpp` に受信のたびに呼ばれる関数 `on_信号名_` ができます（S1 のアプリ。たとえば `camera_yuy2` なら `on_camera_yuy2_`）。登録しなければ何も呼ばれません。`node.hpp` の区画 `init` で、次のように処理を登録します。呼ばれる前に、届いたメッセージは信号名と同じ名前のメンバーに入っています。

```cpp
        // USER CODE BEGIN init
        on_ball_ = [this] (const auto&) { RCLCPP_INFO(get_logger(), "ball %d", ball->action); };
        // USER CODE END init
```

学習済みモデルを使うノードでは、`io.yaml` の `model.trigger: 信号名` でも、その信号が届くたびにタイマーの関数を呼べます（[10 の手順 6](RoboMaster-S1/10-ball-pair.md#6自分で一から作る場合) の計画ノード）。
