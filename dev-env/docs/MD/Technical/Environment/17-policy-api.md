# 17　共通の推論 API と LWRCL

## アプリの境界

```mermaid
flowchart LR
 A[MuJoCo] --> W[実験別の重み]
 B[Isaac Sim] --> W
 W --> M[model.predict]
 O[位置・目標] --> N[robot::observe]
 N --> U[control.hpp]
 U --> M
 M --> V[速度の検査と制限]
 V --> D[Microduck robotd]
 V --> S[S1 推論トピック]
```

機体差を吸収する単位は、目標の方向から水平速度を返す C++17 の関数です。学習済みネットワークは 2 入力、8 隠れユニット、2 出力で、活性化に tanh を使います。別のネットワークやカメラのテンソルはこの API の対象外です。機種ごとに学習し、同じ `control.hpp` を使います。

| 関数・型 | 契約 |
|---|---|
| `robot::observe(x,y,yaw,gx,gy)` | メートル、ラジアンで受け取り、目標差を車体座標へ回転。距離と 0.20 m の大きい方で割ります |
| `robot::Observation` | 前方と左方の 2 要素。距離 5 cm 以内ではゼロ |
| `robot::Policy::predict(state)` | 実験の重みによる推論。S1 は機体上で CPU と NEON を検査して選択 |
| `robot::Velocity` | x と y が m/s。回頭成分は使いません |
| `robot::step(model,state,control)` | ゼロ観測・非有限値で停止。指令値を機種の速度範囲へ制限 |

実装は [共通 API](../../../../../sdk/policy/robot_policy.hpp) と [ユーザー関数](../../../../../sdk/policy/control.hpp) です。次の処理がコールバックの呼び出し側に相当します。

```cpp
robot::Policy model;
auto obs = robot::observe(x, y, yaw, goal_x, goal_y);
auto v = robot::step(model, obs, control);
```

## rclcpp ノードと機体用の実装

| 実行先 | 入力 | 出力 |
|---|---|---|
| Microduck SIL、Yocto | robotd の odom.position と yaw | robot.move、/microduck/sdk/state、/microduck/sdk/policy |
| Microduck 純正 OS | robotd ソケット | robot.move。PC で robot.state を購読 |
| S1 LWRCL SIL | /odom と /rl/goal | /rl/cmd_vel |
| S1 機体互換 SIL、Android | Zenoh-Pico で同じ ROS 2 型を購読 | /rl/cmd_vel。実機の real は推論のみ |

[Microduck ノード](../../../../../sdk/policy/duck.cpp) は robotd の状態を 50 Hz で要求します。位置データの読み取りが 200 ms を超えると終了し、終了時に速度ゼロを要求します。前後 0.20 m/s、左右 0.05 m/s が上限です。機体側の robotd と既存の歩行モデルが低層の制御を担当します。

[S1 ノード](../../../../../sdk/policy/s1_lwrcl/main.cpp) は `nav_msgs/msg/Odometry` と `geometry_msgs/msg/Point` を購読し、50 ms ごとに `geometry_msgs/msg/Twist` を配信します。速度上限は各軸 0.08 m/s。位置が 200 ms 更新されなければゼロを送ります。Android 4.4 の単体配布には [機体用アダプター](../../../../../sdk/sim/learning/s1/onboard/main.cpp) を使います。

```cpp
auto node = std::make_shared<rclcpp::Node>("goal_reader");
auto sub = node->create_subscription<geometry_msgs::msg::Twist>(
    "/rl/cmd_vel", 1, [](geometry_msgs::msg::Twist::SharedPtr v) {
        std::cout << v->linear.x << " " << v->linear.y << std::endl;
    });
rclcpp::spin(node);
```

上は初期化後の S1 購読部分です。独自のノードを作る場合は `sdk/policy/s1_lwrcl` の CMake と main.cpp を参照してください。`RobotSDK::lwrcl` とメッセージライブラリをリンクします。生成物を編集しても次のビルドで置き換わるため、アプリ固有の計算は実験直下の control.hpp に置きます。

## 実験と再現性

`sdk/learn` は Microduck の実験を `dev-env/artifacts/microduck-goal` に、S1 を `dev-env/artifacts/s1-training` に分けます。配下の実験名が同じでも重みを共有しません。再試験時はシードだけでなく、物理エンジン、歩行モデル、実行周期、推論方式を記録します。

| ファイル | 確認すること |
|---|---|
| manifest.json、metrics.jsonl | 学習方式、乱数、世代ごとの評価 |
| policy.npy、weights.hpp | 係数と C++ 用の表現 |
| control.hpp | アプリ側の変更。学習済みの既存実験には learn init で追加可能 |
| verified.json | SIL に成功したときの入力と生成プロジェクトの SHA-256 |
| deployed.json または deployment.json | 配布先と実行ファイルの照合用 |

`build` の再実行は検証結果を無効にします。配布の前には再度 `sil` を実行します。`cross` で実機用ビルドだけを試せます。実験の成果物は PC の所有者が保護してください。ハッシュ比較は誤った版の配布を防ぐための照合です。
