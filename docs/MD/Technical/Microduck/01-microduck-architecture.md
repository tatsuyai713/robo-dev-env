# 01　Microduck のシステム構成と通信

## 01　純正 OS に自作アプリを追加する構成

純正の robotd がセンサーを読み、歩行を制御します。自作アプリは機体上の duck_bridge と LWRCL の Zenoh で通信します。

```text
アプリ → cmd_vel → duck_bridge → robotd → 歩行ポリシー → サーボ
アプリ ← odom    ← duck_bridge ← robotd ← センサー
                        ↓
                 Wi-Fi で PC に配信
```

robotd の状態を ROS 2 と Zenoh に出すのは C++ の duck_bridge です。機体上では `duck bridge deploy` で常駐させ、PC の `duck live` と `duck record` が Wi-Fi で受け取ります。ROS 2 ノードからの速度指令も duck_bridge が robotd の安全層に渡します。指令を受け付けるのは既定では機体の上のプロセスだけで、Wi-Fi の PC は状態を読むだけです（`--remote-commands` で配布すると PC からも受け付けます。暗号化と認証はありません。詳しくは [03 の信頼モデル](03-robotd-internals.md#指令を受け付ける相手信頼モデル)）。機体に何も置かずに見るだけなら、SSH で純正ソケットを PC に転送し、PC 上の duck_bridge を読み取り専用で動かします。

純正 OS の詳細は [02](02-microduck-internals.md)、通信契約は [03](03-robotd-internals.md) で説明します。

名前付きプロジェクトの [一時実行と起動登録](06-microduck-app.md) は、SIM と実機の両方を対象にしています。実機への配布は、実機ではなく、PC の上の代わりの環境（qemu の arm64 ボードと robotd SIM。[User 09](../../User/Microduck/09-robot.md)）で確かめています。

## 02　開発 PC と実機の役割

同じ C++ プロジェクトを開発 PC と実機の両方で使えるように、制御ロジックを機体との通信から切り離しています。PC ではセンサーをシミュレーションで再現し、実機では機体上で動くアプリがセンサーを読みます。両者で共有するのはソースコードとデータの形式で、実行ファイルは CPU ごとに作ります。

### 開発者の操作が届く先

開発者はブラウザで KDE に接続し、エディターでソースを変更します。KDE のターミナルからビルドを起動すると、実際に処理するのはホストの Docker デーモンです。ビルド用コンテナと SIL は KDE と並んで動き、終了したあともホストに成果物が残ります。この構成では Docker ソケットとホストのホームを共有するので、デスクトップは信頼できる利用者だけに公開してください。

| 場所 | 管理する内容 | 開発者が触るもの |
|---|---|---|
| ハードウェアと共通の SDK | CMake 設定、機体接続、実行コマンド | `sdk/` |
| 開発環境 | コンテナ、通信設定、可視化、記録 | `dev-env/` |
| 自作プロジェクト | 制御関数、通信処理、テスト | `workspace/microduck/app/` |
| ホストの成果物 | ビルドキャッシュ、実行ファイル、MCAP | `dev-env/artifacts/` と `workspace/microduck/results/` |

### 最初の一巡

[クイックスタート](../../User/quickstart.md) の準備後、開発コンテナで次を実行します。

```bash
duck project new myduck
duck project build myduck --sim
duck sim myduck
```

## 03　同じ C++ ソースから SIM と実機に向けてビルドする

`duck project build myduck --sim` は x86_64 の SIM 用、`duck project build myduck` は aarch64 の機体用です。通信に必要な型とヘッダーは `io.yaml` の入出力から決まります。学習済みモデルを使う場合は ONNX から生成した C の関数を組み込みます。生成ファイルとビルドの対応は [アプリ開発](06-microduck-app.md) を参照してください。

## 04　GHCR の SDK と実行用 rootfs を使い分ける

SDK イメージは x86_64 上で ARM64 のコードを生成します。rootfs は ARM64 のファイルシステムで、そのコードが起動時に必要とするローダーと共有ライブラリを備えています。両方を同じリリースから取得すれば、ビルド時と実行時の依存関係を対応付けられます。

![図3　コンテナレジストリから実行まで](figures/duck-images.svg)

### セットアップで行う処理

```bash
./dev-env/scripts/run-dev lwrcl-yocto setup
./dev-env/scripts/run-dev lwrcl-yocto test
```

1. `ghcr.io/tatsuyai713/` から図の 2 イメージを Pull し、ダイジェストを `artifacts/lwrcl-images.txt` に残します。既定のタグは wrynose-2433980 です。最新のイメージを使うときは、`LWRCL_YOCTO_TAG=latest` のように指定します。
2. C++ ヘッダーが足りない場合は、Zenoh C のバージョンが一致するかを検査したうえで補います。CDR はメッセージのバイト表現を決めるもので、スタンドアロン CDR がない場合は SDK 内の Cyclone DDS C++ ソースから ARM64 向けに生成します。
3. Yocto の環境設定が、クロスコンパイラと対象機用のヘッダー・ライブラリ群（sysroot）を CMake に渡します。通常のビルドでは、準備済みのイメージを再利用します。

### QEMU が検証する範囲

ARM64 の起動確認では、QEMU に Cortex-A57 を指定します。動的リンクや通信の初期化は PC 上で確かめられますが、物理センサーの応答時間、実機のドライバー、モーターの挙動は検証の範囲外です。

Cyclone DDS の場合は共有メモリを 512 MiB 確保し、同じコンテナの中で RouDi の準備が終わるのを待ちます。QEMU 上の制約があるため、この経路ではマルチキャストを無効にしています。Fast DDS と Zenoh では RouDi を起動しません。

### 通信方式と用途

名前付きプロジェクトは Zenoh を使用します。通信ライブラリを個別に検証する CMake の例は [Yocto SDK](11-lwrcl-yocto.md) を参照してください。

実装は [setup-lwrcl-yocto](../../../../dev-env/scripts/setup-lwrcl-yocto)、[LwrclYocto.Dockerfile](../../../../dev-env/containers/LwrclYocto.Dockerfile)、[run-lwrcl-yocto](../../../../dev-env/scripts/run-lwrcl-yocto) にあります。

## 05　センサーを読んでから指令を出すまで

robotd が出す状態を duck_bridge が `odom` や `imu` に変換します。目標追従アプリでは、受信した位置と目標を `io.yaml` の順で並べ、モデルが速度や頭の向きを計算します。[推論 API](../Environment/17-policy-api.md) の `policy::step` がメッセージを作ります。

duck_bridge は速度を前後 ±0.4 m/s、左右 ±0.3 m/s、旋回 ±1.0 rad/s に制限します。指令が 300 ms 途絶えると速度ゼロを送ります。robotd による指令の適用は `cmd_vel_applied` と `status` で確認します。

## 06　学習とアプリの SIL

`duck train` では [MuJoCo と surrogate](../../User/Microduck/02-mujoco.md)、[Isaac Lab](../../User/Microduck/03-isaac.md) を選択できます。各学習環境の物理モデルと周期は [強化学習](../Environment/06-learning.md) を参照してください。

アプリの `duck sim` は MuJoCo の body_server と `robotd --sim` を使います。duck_bridge が robotd の状態を配信し、アプリから受け取った速度指令を返します。この経路で純正の指令調停、歩行ポリシー、生成した推論ノードを一緒に検証します。詳しくは [SIL](../../User/Microduck/05-sil.md) を参照してください。

## 07　Zenoh のメッセージが画面と MCAP に届くまで

ライブ表示と記録は、同じトピックを別々に購読します。Lichtblick は WebSocket から受け取った現在の状態を描画し、MCAP Navigator は保存済みのファイルを開きます。録画中もライブ表示を開けます。

![図6　観測ブリッジ・通信・記録の関係](figures/duck-data.svg)

### 観測トピックと用途

| トピック（/microduck 以下） | 型 | 何を確かめるか |
|---|---|---|
| `robot_state` | std_msgs/String | duck_bridge が受け取った状態 JSON。 |
| `joint_states`、`imu` | JointState、Imu | 関節名と角度、姿勢、角速度。effort は電流 A。加速度はこの経路では未提供。 |
| `joint_targets`、`odom` | JointState、Odometry | robotd の目標関節角とオドメトリ。 |
| `status`、`cmd_vel_applied` | String、Twist | 姿勢・安全状態の JSON と、robotd が適用した速度。 |
| `cmd_vel`、`battery` | Twist、BatteryState | duck_bridge への速度指令と、1 Hz の電池状態。 |
| `base_pose`、`sim/ground_truth` | PoseStamped | 推定姿勢とシミュレーターの姿勢を比較する。 |

### 観測時刻と記録時刻

duck_bridge は、robotd がセンサーを読んだ時刻 `t_ns` を実時間に換算して ROS のヘッダーに入れます。換算できないときは受信時刻を使い、`status` の `bridge.stamp` が `receipt` になります。元の `t_ns` は状態 JSON に残ります。全トピックと安全規則は [03 の 05 節](03-robotd-internals.md#05zenoh-に接続する二つの経路) にあります。MCAP の書き込みには rosbag2 と Zstd 圧縮を使います。入力と出力の遅延を調べるときは、それぞれの時刻が何を基準にしているかと、同じフレームどうしを比べているかを確かめてください。

開発 PC の既定の入口は、HTTPS の 8080 番が Lichtblick、8081 番が Navigator、WSS の 8765 番がライブ接続です。Compose 内の Zenoh ルーターは TCP 7447 番を使い、既定では機体のネットワークに公開しません。

IMU が更新されていても `cmd_vel` が現れない場合は、アプリの入力トピック、名前空間、目標の受信とタイムアウト設定を確認します。

実装は [duck_bridge](../../../../sdk/robot/microduck/bridge/bridge.cpp)、[表示用メッシュ bridge.py](../../../../sdk/robot/microduck/bridge.py)、[robotd_session.py](../../../../sdk/tools/robotd_session.py)、[MCAP 設定](../../../../dev-env/config/mcap.yaml) にあります。

## 08　記録例から速度指令と IMU の関係を読む

次の図は、直接 MuJoCo の SIL で取得した MCAP から描いたものです。上段は IMU の z 軸角速度、下段はアプリに送った前進速度の指令です。横軸は最初の IMU の記録時刻を 0 秒とした経過時間で、下段の点は受信記録を 1 件ずつ示しています。

![図7　MCAP の記録から描いた角速度と前進指令](figures/duck-record.svg)

### この記録から分かること

最初の速度指令は約 1.37 秒後に記録されています。指令は全 20 件とも 0.05 m/s です。ジャイロのピークは指令より前に現れているので、このピークを前進指令への応答とは解釈できません。最初の点より前の区間には、指令の記録がありません。

速度要求を受信したことと、機体が前進したことは、別々に確かめる必要があります。この試験は、出力が無効な状態で受信経路を検証したものです。前進距離を測るには、出力を有効にした SIL で `sim/ground_truth` の前後の位置を比べます。z 軸角速度だけからは、前進距離を求められません。

| 記録条件 | 記録時間 | SDK 状態 | IMU | 速度指令 |
|---|---:|---:|---:|---:|
| 純正 robotd の SIL | 2.999 秒 | 150 | 151 | 記録なし |
| 直接 MuJoCo | 2.979 秒 | 150 | 150 | 記録なし |
| 直接 MuJoCo ＋指令入力 | 3.268 秒 | 150 | 150 | 20 |

表の値は、各セッションの metadata.yaml にある収録時間とメッセージ件数です。アプリとブリッジは購読の開始時刻と終了時刻がそれぞれ独立しているので、件数の差だけで欠落とは判定できません。

図は、表の 3 行目（直接 MuJoCo ＋指令入力）の記録から描いています。図と表の記録は、いずれも PC 上の SIL で収録したものです（収録日 2026-12-13）。

## 09　実機に転送する前後で何を確認するか

機体に配置する前に、[SIL](../../User/Microduck/05-sil.md) で指令と実際の移動量を照合します。機体上では [配布と観測](../../User/Microduck/06-deploy.md) に沿ってサービス、ログ、速度の適用を確認します。QEMU 上の確認範囲は [機体の代替環境](../../User/Microduck/09-robot.md) を参照してください。
