# 03　robotd の通信と内部処理

## 01　誰がセンサーを読み、誰がサーボを動かすのか

robotd は、機体内の Linux で常駐する Rust 製の制御プロセスです。胴体の姿勢と 15 個の関節の状態を読み、歩行モデルから次の目標角を計算してサーボへ送ります。自作アプリは、機体内の接続窓口に状態を要求し、必要に応じて歩行速度などを渡します。

![図1　機体内の制御と外部観測の境界](figures/robotd-overview.svg)

### 左膝の角度を知りたいとき

左膝のサーボには ID 23 が割り当てられています。robotd がこのサーボも含めてまとめて位置を読み、ラジアンに変換するので、アプリは `robot.state` 通知の `params.joints[3]` を読むだけで済みます。サーボ ID の 23 と、配列の添字の 3 は別の番号です。

### 道具の使い分け

| 目的 | どこに接続するか |
|---|---|
| 純正機に自作アプリを載せる | 機体上の stock 版アプリから `/run/robotd.sock` を開く。 |
| 開発 PC で見る・記録する | ソケットを SSH で転送し、Python が状態を ROS 2 と Zenoh に渡す。 |
| Zenoh 経由で指令を扱う | lwrcl 版の `duck_node` が指令を購読し、制御関数を通して robotd に渡す。 |
| PC で純正制御を試す | `robotd --sim` が MuJoCo を機体として使う。実機への接続は不要。 |

この資料が仕様の基準にしているのは、開発環境が固定する Pollen Robotics の Microduck ソース `0a42f5e6`、通信 API 77 と、SDK の実装です。出荷機の版や配線、実機での周期は未確認です。サーボの通信仕様と SDK の実行例は、区別して読んでください。

## 02　アプリと robotd の通信仕様

アプリは、Linux の Unix ドメインソケットをストリーム型で開きます。既定のパスは `/run/robotd.sock` です。通信内容は JSON-RPC 2.0 で、JSON を 1 件ごとに改行で区切ります。接続したあとは、同じソケット上で、要求への返答と周期通知の両方を受け取ります。

![図2　購読の開始、応答、通知、指令の順序](figures/robotd-ipc.svg)

### 購読要求と応答を区別する

```json
{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}
```

最初の応答には同じ `id` と `result.accepted` があり、読み込んだポリシー名や利用できない理由が入る場合もあります。そのあとに届く `robot.state` は id のない通知で、データは `params` に入っています。再購読すると、同じ接続の通知頻度が変わります。ただし、50 Hz の制御ループに 100 Hz を要求しても、新しい計測値は増えません。

| メソッド | 方向と意味 |
|---|---|
| `robot.subscribe` | アプリ → robotd。hz を省略すると原則として毎周期通知。 |
| `robot.state` | robotd → アプリ。関節、目標、IMU、制御状態などを通知。 |
| `robot.move` | 前進 vx、左方向 vy は m/s。左旋回を正とする vyaw は rad/s。 |
| `robot.head` | 首 pitch、頭 pitch・yaw・roll を rad で指定。テンプレートは送信しない。 |
| `robot.enable` | ポリシーの動作を切り替える。実機観測クライアントは送信しない。 |

### 左膝を取り出す位置

SDK の `Client::state()` は、改行までの受信データを組み立て、エラー応答であれば例外にします。通知の method が `robot.state` になるまで通常の応答を読み飛ばし、params の中身を返します。したがって、左膝の角度は生の通信では `params.joints[3]`、SDK の戻り値では `s.at("joints").at(3)` になります。

実装は [通信型 duck-ipc-proto](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-ipc-proto/src/lib.rs#L4706-L4750)、[要求処理 robotd](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/robotd/src/main.rs#L5487-L5555)、[SDK の client.hpp](../../../../../sdk/robot/microduck/client.hpp) にあります。

## 03　サーボと胴体 IMU を同じバスで読む

Radxa Zero 3W 用の設定では `/dev/ttyS2` を使い、1 Mbps の Dynamixel Protocol 2.0 で通信します。接続先は、基板の配線と設定によって変わります。胴体の IMU 基板は Dynamixel 機器と同じ形式で応答するので、サーボとまとめて読めます。

![図3　アドレス124から135の読出し領域。IMUとサーボで解釈が異なる](figures/robotd-packet.svg)

### サーボ 16 台の応答

robotd は、ID 200 の IMU 基板を先頭に、サーボ 15 台と合わせて各 12 バイトを要求します。応答データは合計 192 バイトで、通信ヘッダーなどは別に付きます。Fast Sync Read を使うには、全機器が対応している必要があります。設定で通常の Sync Read に切り替えることもできます。

- 胴体 IMU からは、LSM6DSV16X のジャイロ 3 軸と、姿勢の四元数の x、y、z を受け取ります。そこから w を復元し、取付方向を補正します。通常の 12 バイトに生の加速度は含まれません。
- サーボの応答は、リトルエンディアンで電流、速度、位置を復号します。位置は `2π × count / 4096 − π` rad で、速度は 1 カウントあたり 0.229 rpm を rad/s に変換します。電流は絶対値として扱います。電圧と温度は、別の低頻度の読み出しで取得します。

| 配列の添字 | 機器 ID | 関節の順序 |
|---|---|---|
| 0〜4 | 20〜24 | 左脚の股関節 yaw、roll、pitch、膝、足首 |
| 5〜9 | 30〜34 | 首 pitch、頭 pitch、yaw、roll、口 |
| 10〜14 | 10〜14 | 右脚の股関節 yaw、roll、pitch、膝、足首 |

実装は [bus.rs の read と write](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-control/src/bus.rs#L655-L719)、[IMU 復号](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-control/src/imu.rs#L1-L60)、[関節名と ID](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-ipc-proto/src/lib.rs#L915-L944) にあります。

## 04　歩行指令が関節の目標角に変わるまで

歩行中の robotd は、既定で毎秒 50 回、約 20 ms ごとに制御を更新します。この周期は目標値です。また、アプリから要求が来るたびに全サーボを個別に動かす仕組みではなく、新しい指令と直近のセンサー値を組み合わせて、次の位置目標を計算します。

![図4　通常歩行の閉ループ。次の読出しで実際の応答を確認する](figures/robotd-loop.svg)

### 例として前進速度を指定した場合

`robot.move` の値は、前後・左右・旋回の速度要求として保持されます。純正の制御処理がこの指令を調停・平滑化し、関節角、速度、胴体の角速度、重力方向、前回の行動などと組み合わせます。通常歩行時は、ONNX Runtime で行動を推論します。

| ポリシーの種類 | 観測入力 | 推論出力 | 口の扱い |
|---|---|---|---|
| 従来型の歩行モデル | 61 要素 | 14 軸 | 口の目標は別処理 |
| 口対応モデル | 65 要素 | 15 軸 | 口も含めて推論 |

各関節の目標は、基本的に「基準角 ＋ スケール × 推論出力」で決まります。robotd は非有限値や可動範囲を検査したあと、Sync Write で各軸の目標位置をまとめて送ります。XL330 が内部で位置を追従し、robotd は次の周期に実測値を読み直します。着座、起立、保持などは、通常歩行とは異なる処理を通ります。

### タイムアウトはどの層で働くか

SDK の Zenoh 入力は、最後のコールバックから 250 ms たつと要求速度をゼロにします。この判定が働くのは、アプリが処理を続けているときです。robotd にも指令が途絶えたときの判定があり、既定は 500 ms です。なお、速度要求がゼロになっても、姿勢保持のために関節が動く場合があります。

頭部 IMU は別系統で、機種に応じて tofd または robotd が I²C から取得します。カメラは mediad、距離センサーは tofd が担当します。`robot.state` にある `frames` はセンサーの位置と姿勢で、画像や深度データは含みません。

実装は [純正機のモデルと制御処理](02-microduck-internals.md)、[歩行制御 control.rs](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/robotd/src/control.rs#L810-L983)、[純正の設定例](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/deploy/robotd.toml#L34-L52) にあります。

## 05　Zenoh に接続する二つの経路

以下の `microduck/sdk/…` は相対名です。SIM の完全名には `/sim/`、名前付き Yocto アプリでは `/duck_機体ID/` が付きます。対象の完全名は `duck topic list -t` で確認してください。

純正 robotd 自体は、この構成では Zenoh に直接接続しません。接続を担うのは、開発環境の Python ブリッジと、lwrcl をリンクした C++ アプリです。観測だけであれば、機体に Zenoh を追加しなくても PC 側で変換できます。

![図5　緑は観測ブリッジ、青と橙はアプリの配信と指令受信](figures/robotd-zenoh.svg)

### 経路 A　Python ブリッジで観測・記録する

`robotd.py` が `robot.subscribe` を送り、受け取った状態を `bridge.py` が ROS 2 の型に変換します。Compose 内の `tcp/router:7447` には、`rmw_zenoh_cpp` を介して接続します。rosbag2 が MCAP に記録し、Foxglove Bridge がライブデータを WebSocket に変換します。ブラウザからは、TLS ゲートウェイの WSS 8765 番を使います。

### 経路 B　C++ アプリで制御を組み込む

`duck_node` の `transport.cpp` は、lwrcl の ROS 互換 API で状態を配信し、速度指令を購読します。受け取った Twist のうち、linear.x、linear.y、angular.z を制御関数に渡します。初期設定では DUCK_COMMANDS が OFF なので、速度を表示しても robotd へは送りません。stock 版は local.cpp を使い、SDK の Zenoh トピックを生成しません。

| 確認したいもの | トピックと意味 |
|---|---|
| 観測側が読んだ状態 | `/microduck/robot_state` に通知の params を JSON で保存 |
| 可視化用の計測値 | `/microduck/joint_states` と `/microduck/imu` |
| アプリが読んだ状態 | `microduck/sdk/state` は std_msgs/String に入れた JSON |
| アプリへの入力 | `microduck/sdk/cmd_vel` は geometry_msgs/Twist |

### 片方の経路だけが動く場合

Lichtblick で IMU が見えていても、指令を受信するアプリが動いているとは限りません。実機の `robotd-live` は購読専用で、速度指令を中継しません。指令の経路は、SDK 側の受信、制御関数が返した速度、純正状態の `move.requested` と `move.applied` の順に調べて切り分けます。

実装は [Python ブリッジ](../../../../../sdk/robot/microduck/bridge.py)、[lwrcl 通信](../../../../../samples/microduck-app/src/transport.cpp)、[セッション設定](../../../../config/zenoh-session.json5) にあります。

## 06　左膝の動きを実際の状態通知から読む

純正 robotd の MuJoCo SIL で収録した `/microduck/robot_state` 151 件を復号した結果です。横軸は最初の通知からの経過秒で、機体側の単調時計 `t_ns` の差を使っています。上段は左膝の実測角と目標角、下段は同じ周期に読んだ胴体の角速度です。

![図6　純正 robotd の SIL 記録。左膝の実測と目標、胴体ジャイロ](figures/robotd-trace.svg)

### 51 件目の通知を分解する

| JSON の params 以下 | 値（丸め） | 読み方 |
|---|---|---|
| `policy` | homing | 初期姿勢へ移行中の記録 |
| `joints[3]` | 1.2957 rad | ID 23 の左膝に相当する模擬関節の角度 |
| `targets[3]` | 1.1984 rad | 同じ左膝に対する目標角 |
| `imu.gyro[2]` | −0.0301 rad/s | 胴体座標の z 軸角速度 |
| `t_ns` の先頭との差 | 0.9986 s | この通知が制御ループ上で採取された時点 |

この時点では、実測角が目標を約 0.0973 rad（約 5.6°）上回っています。ただし、測定と目標更新には順序があるので、この差が同じ通知の目標に対する最終的な追従誤差とは限りません。複数の周期を並べて、変化を見てください。

`velocities` の単位は rad/s、`currents_ma` の単位は mA です。SIL の電流は負荷の近似値です。姿勢の `imu.quat` は w、x、y、z の順です。ROS の四元数では、これを x、y、z、w に対応付けて表示します。

この記録の収録日は 2026-12-13 です。実機の測定データではなく、純正制御プロセスと模擬機体を組み合わせた記録です。

## 07　観測プログラムの接続先

機体上のプログラム、PC からの観測、PC 内のシミュレーションは、同じ RPC を使いますが、接続先がそれぞれ違います。純正機への接続を試す前に、SIL で同じデータ項目を見ておけます。

![図7　機体内の接続、SSH 転送、SIL の接続先](figures/robotd-connect.svg)

### 機体上の C++ から左膝とジャイロを読む

```cpp
#include <microduck/client.hpp>
#include <iostream>
int main() {
    microduck::Client robot;
    robot.subscribe(50);
    auto s = robot.state();
    std::cout << s.at("joints").at(3) << " rad";
    if (s.contains("imu") && s.at("imu").is_object())
        std::cout << "  gyro=" << s.at("imu").at("gyro");
    std::cout << std::endl;
}
```

このコードは `RobotSDK::microduck` にリンクします。既定の接続先は機体内の `/run/robotd.sock` で、独自のパスを使う場合は `MICRODUCK_SOCKET` で指定します。上のコードは状態を 1 件受信して終了し、動作指令は送りません。

### 接続できないときの確認順

1. ソケットがあるかどうかと、その権限を調べます。SSH ログインに成功しても、Unix ソケットの転送が許可されているとは限りません。
2. `robot.state` が届くかどうかを調べます。IMU フィールドは、未取得のときや、このフィールドを持たない版の robotd では欠ける場合があります。SDK の受信タイムアウトは 5 秒です。
3. 状態が届くようになってから、Zenoh の接続先、ROS_DOMAIN_ID、購読トピックを見直します。既定のルーターは Compose 内部にあるので、実機からは到達できるルーターを別に指定します。

詳しい手順は [実機への配布と SIL](06-microduck-app.md)、[robotd の起動と SSH 転送](04-robotd.md#実機の読み取り)、[受信処理](../../../../../sdk/robot/microduck/robotd.py) を見てください。
