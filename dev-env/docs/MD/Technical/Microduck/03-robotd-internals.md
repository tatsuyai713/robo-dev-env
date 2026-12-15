# 03　Microduck の robotd 技術解説

## 01　誰がセンサーを読み、誰がサーボを動かすのか

**robotd は機体内の Linux で常駐する Rust 製の制御プロセス。** 胴体の姿勢と 15 個の関節の状態を読み、歩行モデルから次の目標角を計算してサーボへ送る。自作アプリは機体内の接続窓口に状態を要求し、必要に応じて歩行速度などを渡す。

![図1　機体内の制御と外部観測の境界](figures/robotd-overview.svg)

### 左膝の角度を知りたいとき

左膝のサーボには ID 23 が割り当てられている。robotd がこのサーボを含めてまとめて位置を読み、ラジアンに変換する。アプリは `robot.state` 通知の `params.joints[3]` を読むだけでよい。サーボ ID の 23 と、配列の添字 3 は異なる。

### 道具の使い分け

| 目的 | どこに接続するか |
|---|---|
| 純正機に自作アプリを載せる | 機体上の stock 版アプリから `/run/robotd.sock` を開く。 |
| 開発 PC で見る・記録する | ソケットを SSH で転送し、Python が状態を ROS 2 と Zenoh に渡す。 |
| Zenoh 経由で指令を扱う | lwrcl 版の `duck_node` が指令を購読し、制御関数を通して robotd に渡す。 |
| PC で純正制御を試す | `robotd --sim` が MuJoCo を機体として使う。実機への接続は不要。 |

**仕様の基準**　この資料は開発環境が固定する Pollen Robotics の Microduck ソース `0a42f5e6`、通信 API 77 と SDK の実装を扱う。出荷機の版や配線、実機での周期は未確認。サーボの通信仕様と SDK の実行例は区別して読む。

## 02　アプリと robotd の通信仕様

Linux の Unix ドメインソケットをストリーム型で開く。既定パスは `/run/robotd.sock`。通信内容は JSON-RPC 2.0 で、1 件の JSON を改行で区切る。接続後は同じソケット上で要求への返答と周期通知を受け取る。

![図2　購読の開始、応答、通知、指令の順序](figures/robotd-ipc.svg)

### 購読要求と応答を区別する

```json
{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}
```

最初の応答には同じ `id` と `result.accepted` があり、読み込んだポリシー名や利用できない理由が入る場合もある。その後の `robot.state` は id のない通知で、データは `params` に入る。再購読すると同じ接続の通知頻度が変わる。50 Hz の制御ループに 100 Hz を要求しても新しい計測値は増えない。

| メソッド | 方向と意味 |
|---|---|
| `robot.subscribe` | アプリ → robotd。hz を省略すると原則として毎周期通知。 |
| `robot.state` | robotd → アプリ。関節、目標、IMU、制御状態などを通知。 |
| `robot.move` | 前進 vx、左方向 vy は m/s。左旋回を正とする vyaw は rad/s。 |
| `robot.head` | 首 pitch、頭 pitch・yaw・roll を rad で指定。テンプレートは送信しない。 |
| `robot.enable` | ポリシーの動作を切り替える。実機観測クライアントは送信しない。 |

### 左膝を取り出す位置

SDK の `Client::state()` は改行までの受信データを組み立て、エラー応答なら例外にする。通知の method が `robot.state` になるまで通常の応答を読み飛ばし、params の中身を返す。したがって生の通信では `params.joints[3]`、SDK の戻り値では `s.at("joints").at(3)` となる。

実装　[通信型 duck-ipc-proto](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-ipc-proto/src/lib.rs#L4706-L4750) ・ [要求処理 robotd](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/robotd/src/main.rs#L5487-L5555) ・ [SDK の client.hpp](../../../../../sdk/robot/microduck/client.hpp)

## 03　サーボと胴体 IMU を同じバスで読む

Radxa Zero 3W 用設定では `/dev/ttyS2` を使い、1 Mbps の Dynamixel Protocol 2.0 で通信する。接続先は基板の配線と設定で変わる。胴体の IMU 基板は Dynamixel 機器と同じ形式で応答するため、サーボとまとめて読める。

![図3　アドレス124から135の読出し領域。IMUとサーボで解釈が異なる](figures/robotd-packet.svg)

### 16 台の応答をどう解釈するか

robotd は ID 200 の IMU 基板を先頭に、サーボ 15 台と合わせて各 12 バイトを要求する。応答データは合計 192 バイトで、通信ヘッダー等は別に付く。Fast Sync Read は全機器の対応が必要。通常の Sync Read にも設定で切り替えられる。

- **胴体 IMU**　LSM6DSV16X のジャイロ 3 軸と姿勢の四元数の x、y、z を受け取る。w を復元し、取付方向を補正する。通常の 12 バイトに生加速度は含まれない。
- **サーボ**　リトルエンディアンで電流、速度、位置を復号する。位置は `2π × count / 4096 − π` rad、速度は 1 カウントあたり 0.229 rpm を rad/s に変換する。電流は絶対値として扱う。電圧・温度は別の低頻度読出しで取得する。

| 配列の添字 | 機器 ID | 関節の順序 |
|---|---|---|
| 0〜4 | 20〜24 | 左脚の股関節 yaw、roll、pitch、膝、足首 |
| 5〜9 | 30〜34 | 首 pitch、頭 pitch、yaw、roll、口 |
| 10〜14 | 10〜14 | 右脚の股関節 yaw、roll、pitch、膝、足首 |

実装　[bus.rs の read と write](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-control/src/bus.rs#L655-L719) ・ [IMU 復号](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-control/src/imu.rs#L1-L60) ・ [関節名と ID](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/duck-ipc-proto/src/lib.rs#L915-L944)

## 04　歩行指令が関節の目標角に変わるまで

歩行中の robotd は既定で毎秒 50 回、約 20 ms ごとに制御を更新する。周期は目標値で、アプリからの要求ごとに全サーボを個別に動かす仕組みではない。新しい指令と直近のセンサー値を組み合わせて、次の位置目標を計算する。

![図4　通常歩行の閉ループ。次の読出しで実際の応答を確認する](figures/robotd-loop.svg)

### 例として前進速度を指定した場合

`robot.move` の値は前後・左右・旋回の速度要求として保持される。純正の制御処理が指令を調停・平滑化し、関節角、速度、胴体の角速度、重力方向、前回の行動などと組み合わせる。通常歩行時は ONNX Runtime で行動を推論する。

| ポリシーの種類 | 観測入力 | 推論出力 | 口の扱い |
|---|---|---|---|
| 従来の歩行モデル | 61 要素 | 14 軸 | 口の目標は別処理 |
| 口対応モデル | 65 要素 | 15 軸 | 口も含めて推論 |

各関節の目標は基本的に「基準角 ＋ スケール × 推論出力」で決まる。非有限値や可動範囲を検査した後、Sync Write で各軸の目標位置をまとめて送る。XL330 が内部で位置を追従し、次の周期に実測値を読み直す。着座・起立・保持などは通常歩行と異なる処理を通る。

### タイムアウトはどの層で働くか

SDK の Zenoh 入力は最後のコールバックから 250 ms で要求速度をゼロにする。これはアプリが処理を継続しているときに働く。robotd にも指令が途絶えたときの判定があり、既定は 500 ms。速度要求がゼロになっても、姿勢保持のために関節が動く場合がある。

頭部 IMU は別系統で、機種に応じて tofd または robotd が I²C から取得する。カメラは mediad、距離センサーは tofd が担当する。`robot.state` にある `frames` はセンサーの位置と姿勢であり、画像や深度データを含まない。

実装　[純正機のモデルと制御処理](02-microduck-internals.md) ・ [歩行制御 control.rs](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/robotd/src/control.rs#L810-L983) ・ [純正の設定例](https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/deploy/robotd.toml#L34-L52)

## 05　Zenoh に接続する二つの経路

**純正 robotd 自体は、この構成で Zenoh に直接接続しない。** 接続を担うのは、開発環境の Python ブリッジと、lwrcl をリンクした C++ アプリである。観測だけなら機体に Zenoh を追加せず、PC 側で変換できる。

![図5　緑は観測ブリッジ、青と橙はアプリの配信と指令受信](figures/robotd-zenoh.svg)

### 経路 A　Python ブリッジで観測・記録する

`robotd.py` が `robot.subscribe` を送り、`bridge.py` が受け取った状態を ROS 2 の型に変換する。`rmw_zenoh_cpp` を介して Compose 内の `tcp/router:7447` に接続する。rosbag2 は MCAP に記録し、Foxglove Bridge がライブデータを WebSocket に変換する。ブラウザーからは TLS ゲートウェイの WSS 8765 番を使う。

### 経路 B　C++ アプリで制御を組み込む

`duck_node` の `transport.cpp` が lwrcl の ROS 互換 API で状態を配信し、速度指令を購読する。Twist の linear.x、linear.y、angular.z を制御関数に渡す。**初期設定の DUCK_COMMANDS は OFF** で、速度を表示しても robotd へは送らない。stock 版は local.cpp を使い、SDK の Zenoh トピックを生成しない。

| 確認したいもの | トピックと意味 |
|---|---|
| 観測側が読んだ状態 | `/microduck/robot_state` に通知の params を JSON で保存 |
| 可視化用の計測値 | `/microduck/joint_states` と `/microduck/imu` |
| アプリが読んだ状態 | `/microduck/sdk/state` は std_msgs/String に入れた JSON |
| アプリへの入力 | `/microduck/sdk/cmd_vel` は geometry_msgs/Twist |

### 片方の経路だけが動く場合

Lichtblick で IMU が見えても、指令を受信するアプリが動いているとは限らない。実機の `robotd-live` は購読専用で、速度指令を中継しない。指令の経路は SDK 側の受信、制御関数が返した速度、純正状態の `move.requested` と `move.applied` の順に切り分ける。

実装　[Python ブリッジ](../../../../../sdk/robot/microduck/bridge.py) ・ [lwrcl 通信](../../../../../samples/microduck-app/src/transport.cpp) ・ [セッション設定](../../../../config/session.json5)

## 06　左膝の動きを実際の状態通知から読む

純正 robotd の MuJoCo SIL で収録した `/microduck/robot_state` 151 件を復号した。横軸は最初の通知からの経過秒。機体側の単調時計 `t_ns` の差を使っている。上段は左膝の実測角と目標角、下段は同じ周期に読んだ胴体の角速度である。

![図6　純正 robotd の SIL 記録。左膝の実測と目標、胴体ジャイロ](figures/robotd-trace.svg)

### 51 件目の通知を分解する

| JSON の params 以下 | 値（丸め） | 読み方 |
|---|---|---|
| `policy` | homing | 初期姿勢へ移行中の記録 |
| `joints[3]` | 1.2957 rad | ID 23 の左膝に相当する模擬関節の角度 |
| `targets[3]` | 1.1984 rad | 同じ左膝に対する目標角 |
| `imu.gyro[2]` | −0.0301 rad/s | 胴体座標の z 軸角速度 |
| `t_ns` の先頭との差 | 0.9986 s | この通知が制御ループ上で採取された時点 |

この時点では実測角が目標を約 0.0973 rad（約 5.6°）上回る。測定と目標更新には順序があり、同じ通知の目標に対する最終的な追従誤差とは限らない。複数周期を並べて変化を確認する。

`velocities` は rad/s、`currents_ma` は mA。SIL の電流は負荷の近似値である。姿勢の `imu.quat` は w、x、y、z 順。ROS の四元数は x、y、z、w に対応付けて表示する。

出典　2026-12-13 の記録 `robotd-sil-20261213-060727-123400`。実機の測定データではなく、純正制御プロセスと模擬機体を組み合わせた記録。

## 07　どこから接続するかを選ぶ

機体上のプログラム、PC からの観測、PC 内のシミュレーションで、同じ RPC を使いながら接続先が変わる。純正機の接続を試す前に、SIL で同じデータの項目を確認できる。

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

`RobotSDK::microduck` にリンクする。既定の接続先は機体内の `/run/robotd.sock`。独自パスは `MICRODUCK_SOCKET` で指定する。上のコードは 1 件の状態を受信して終了し、動作指令を送らない。

### 接続できないときの確認順

1. ソケットの存在と権限を確認する。SSH ログインが成功しても Unix ソケットの転送が許可されているとは限らない。
2. `robot.state` が届くか調べる。IMU フィールドは未取得時や古い実装で欠ける場合がある。SDK の受信タイムアウトは 5 秒。
3. 状態が届いてから Zenoh の接続先、ROS_DOMAIN_ID、購読トピックを確認する。既定のルーターは Compose 内部にあり、実機からは到達可能なルーターを別途指定する。

詳しい手順　[実機への配布と SIL](06-microduck-app.md) ・ [robotd の起動と SSH 転送](04-robotd.md#実機の読み取り) ・ [受信処理](../../../../../sdk/robot/microduck/robotd.py)
