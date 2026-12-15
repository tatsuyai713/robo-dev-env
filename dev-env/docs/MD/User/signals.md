# YAML で推論用の信号を選ぶ

[VS Code から desktop に接続](../../../VSCode-WSL.md) して、`/robo-dev-env` の統合ターミナルで実行します。

## 実機と SIM で同じ YAML を使う

`io.yaml` には共通名を書きます。生成した LWRCL コードは相対名で購読・配信し、SIM ではノードの Namespace が `/sim` になります。YAML に `/sim` を付けると生成時にエラーになります。

| 信号 | YAML・実機の標準名 | SIM での表示・記録名 |
|---|---|---|
| Microduck IMU | `/microduck/imu` | `/sim/microduck/imu` |
| Microduck 速度指令 | `/microduck/sdk/cmd_vel` | `/sim/microduck/sdk/cmd_vel` |
| S1 オドメトリ | `/odom` | `/sim/odom` |
| S1 推論結果 | `/rl/cmd_vel` | `/sim/rl/cmd_vel` |
| S1 車体速度指令 | `/cmd_vel` | `/sim/cmd_vel` |

手動で ROS CLI から SIM を操作する場合は右列の完全名を使います。Namespace はアクセス制御ではありません。独自コードで絶対名を指定したり、実機宛てにリマップしたりすると、この区別を迂回できます。独自の Publisher でも `cmd_vel` のように相対名を使ってください。

旧版の Microduck の `sim_velocity` は `sdk_velocity` に置き換えて再ビルドします。旧版の S1 は新しい名前で推論パッケージを再生成し、独自処理を移してから SIM 用に再ビルドしてください。

## 1　機種別の一覧を開く

| 機種 | 編集用の一覧ができる操作 | 編集するファイル |
|---|---|---|
| S1 | `s1 project new mytraining --training` | `artifacts/s1-training-packages/mytraining/io.yaml` |
| Microduck | `duck project new ducktrain --training` | `artifacts/microduck-training-packages/ducktrain/io.yaml` |
| Microduck（学習後） | `duck train ducktrain` が成功したとき | `artifacts/microduck-goal/ducktrain/io.yaml` |

Microduck は学習開始時の選択を学習結果にコピーします。学習後に変更する場合は microduck-goal 側のファイルを編集してから `duck sim ducktrain` を実行します。

学習前に一覧だけ見ることもできます。次のコマンドは標準出力に YAML を表示します。ファイルに保存する場合は未使用のファイル名を選んでください。

```bash
duck io > duck-io.yaml
s1 io > s1-io.yaml
```

別ファイルを使う場合、Microduck は学習時に `duck train ducktrain --io duck-io.yaml` で指定できます。S1 は手順 3 の推論パッケージ作成時に `--io s1-io.yaml` を付けます。既存の Microduck の学習結果には `duck learn init ducktrain` で不足ファイルだけを追加できます。

## 2　使う行のコメントを外す

信号の各行はコメントになっています。必要な行の先頭の `# ` を取り除き、空白 2 個の字下げを残します。右側の型名と説明はそのまま残せます。`inputs` は推論ノードが受け取る信号、`outputs` は推論ノードから送る信号です。

Microduck で IMU と関節状態を受け取り、SDK 共通の速度指令用 Publisher を用意する例です。

```yaml
robot: microduck
inputs:
  imu: /microduck/imu  # sensor_msgs/msg/Imu
  joints: /microduck/joint_states  # sensor_msgs/msg/JointState
  # pose: /microduck/base_pose  # geometry_msgs/msg/PoseStamped
outputs:
  sdk_velocity: /microduck/sdk/cmd_vel  # geometry_msgs/msg/Twist
```

S1 で IMU と車体状態を受け取り、文字列の出力先を用意する例です。

```yaml
robot: s1
model: s1_goal_mlp_v1
inputs:
  imu: /imu
  state: /state
  # battery: /battery
outputs:
  hello: /user/hello
```

行の左側の識別子で [SDK の信号一覧](../../../../sdk/policy/signals.yaml) から型を決めます。右側のトピックは絶対名で変更できます。配信元が起動していない信号は届きません。特に Isaac、MuJoCo、robotd、関節制御ノードは配信する信号が異なります。Microduck の `state` は JSON で、関節角、目標角、速度、電流、IMU、オドメトリなどを含みます。機体や配信元によって欠ける項目があります。

**何も選択しない場合も、目標追従モデルは従来どおり動きます。** S1 は現在姿勢・目標点・速度指令に既定値を使います。`必須` の行はトピックを変更するときに有効にします。Microduck は robotd の状態取得と速度指令を継続します。追加の信号を選んでも、学習時の観測ベクトルやニューラルネットの次元は変わりません。

## 3　C++ を生成する

S1 は学習が済んでいれば最初の行を省略します。

```bash
s1 train mytraining
s1 project new mycontroller --from mytraining
cat artifacts/s1-projects/mycontroller/signals.hpp
```

生成後に選択を変える場合は、学習側の YAML を編集して別名で推論パッケージを作ります。同じ重みを再利用できます。

Microduck は学習済みの結果からビルドするたびに生成します。まだ学習していない場合は、先に `duck train ducktrain` を実行します。

```bash
duck learn build ducktrain
cat artifacts/microduck-goal/ducktrain/project/signals.hpp
```

`signals.hpp` に購読・配信のコード、`signals.cmake` にリンクするライブラリが入ります。生成ファイルは直接編集せず、次のファイルに処理を書きます。

- S1 は `artifacts/s1-projects/mycontroller/signal_control.hpp`
- Microduck は `artifacts/microduck-goal/ducktrain/signal_control.hpp`。次のビルド時に project にコピーされます。

## 4　受け取った値を使う

上の S1 の例では `on_signals` を次のように編集できます。入力の初回受信前はポインタが空です。受信後は最新値を保持するので、鮮度が必要な用途では時刻も確認します。

```cpp
inline void on_signals(RobotSignals& signals) {
    auto imu = std::atomic_load(&signals.imu);
    auto state = std::atomic_load(&signals.state);
    if (!imu || !state) return;
    std_msgs::msg::String msg;
    msg.data = std::to_string(imu->angular_velocity.z);
    signals.hello->publish(msg);
}
```

```bash
s1 sim mycontroller
```

`artifacts/s1-sim/mycontroller/sil-日時/topics.json` で `/sim/user/hello` の件数を確認できます。追加出力は Publisher の作成だけでは送信されません。

この機能は LWRCL 向けです。S1 の SIM は、LWRCL に型定義がない `robomaster_msgs` と `ffmpeg_image_transport_msgs` を `/sim/s1/io/識別子` 上の `std_msgs/msg/String` に変換します。データは JSON です。標準型は直接扱います。[S1 の通常・推論プロジェクト](RoboMaster-S1/02-project.md) は実機でも同じ LWRCL ソースを使います。機体の既存センサー・指令ブリッジとは未接続のため、実機で入力を受け取るには同じ機体内の別プロジェクトから対応する型で配信してください。Microduck の stock ビルドではこの追加処理を実行しません。
