# S1 旧 USB 構成と Android 互換試験

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

**SDK 開発時の記録**　過去の試験環境を含みます。現在の操作は [ユーザーガイド](../../User/README.md) を参照してください。

## 付録　従来の USB 試験と他の Android 構成

以下は個別の USB 試験と旧方式のサンプル開発向けです。上記の Wi-Fi Launcher を使った日常のアプリ開発には不要です。

### Android バージョンとビルドの選択

| 実機 | ビルド名 | 通信 |
|---|---|---|
| Android 4.1〜4.4 系、API 16〜20、ARMv7 | legacy（r23c、API 16、NEON 指定なし） | s1_node → UDP → PC の ROS 2 / Zenoh |
| API 21 以上、ARMv7 または ARM64 | armeabi-v7a、arm64-v8a（r28c） | 同上 |
| API 24 以上、32bit ARMv7 アプリ対応 | lwrcl32（r28c） | s1_lwrcl → Zenoh TCP → PC |

L1860 実測機は API 19 の legacy 版を使います。libandroid.so がないため --sensors を指定しても角速度と加速度は省略されます。[実機の依存関係と QEMU 試験](stock-analysis.md)を参照してください。

OS は機体ごとに `./sdk/s1 probe SERIAL` の API と ABI で確認します。通常アプリは転送時に自動選択します。古い Android では ABI 一覧が空の場合に ro.product.cpu.abi を使います。API 15 以下、ARMv6、API 情報のない独自 OS は未対応です。旧版 NDK は [Android NDK 公式アーカイブ](https://github.com/android/ndk/wiki/Unsupported-Downloads) の SHA-1 を照合して専用コンテナに入れます。

### 通信経路

```mermaid
flowchart LR
  subgraph PC["開発 PC · Docker"]
    C["CMake + RobotSDK::s1"] --> N["NDK r28c"]
    N -->|ELF| A["s1-adb"]
    O["s1-observer"] -->|ROS 2| Z["Zenoh router"]
    Z --> B["Foxglove Bridge"]
    B -->|WSS via gateway| L["Lichtblick"]
    O -->|rosbag2| M["MCAP"]
    M --> V["MCAP Navigator"]
  end
  subgraph Robot["S1 · Android"]
    D["adbd"] -->|shell| P["s1_node · update"]
    I["Android SensorManager"] -->|任意| P
  end
  A <-->|USB または認可済み TCP| D
  P -->|Wi-Fi UDP 17651| O
```

USB でプログラムを起動しながら Wi-Fi でデータを送れます。Wi-Fi での観測に TCP 版 ADB は不要です。UDP 構成では S1 側に ROS 2 や Zenoh をインストールする必要もありません。UDP は暗号化・認証・再送を行いません。信頼できる隔離ネットワークで使用してください。受信元 IP の照合は送信者認証にはなりません。

### 1. ビルドと PC 上の試験

ホストのプロジェクト直下で実行します。通常の `run-dev setup` にも S1 が含まれます。次の先頭行は GUI を使わない場合の準備にも使えます。

```bash
./dev-env/scripts/run-dev s1 setup
./sdk/s1 test
./sdk/s1 new my_s1
./sdk/s1 build my_s1 host
./sdk/s1 build my_s1
```

- `test` は同梱サンプルの CTest と UDP ループバックを実行し、MCAP から状態・値・連番を各 30 件読み戻します。保存先は `dev-env/artifacts/s1-test-*` です。
- [テンプレート](../../../../../samples/robomaster-s1)のコピー先で `src/application.cpp` の `update` を編集し、`tests/application.cpp` も合わせて変更します。`host` で自作ロジックを検査できます。Android 固有の処理は実機で確認します。
- 指定を省略すると legacy・armeabi-v7a・arm64-v8a の 3 種類をビルドします。個別にビルドするには末尾に `legacy`、`arm64-v8a` または `armeabi-v7a` を指定します。出力は `dev-env/artifacts/bin/s1/<ABI>/s1_node` です。同名の実行ファイルはビルドごとに更新されます。
- 既存プロジェクトでは CMake で `find_package(RobotSDK CONFIG REQUIRED)` を呼び、対象に `RobotSDK::s1` をリンクして `install(TARGETS my_node RUNTIME DESTINATION .)` を定義します。別名の引数なしプログラムは `./sdk/s1 deploy "$serial" my_node` と `./sdk/s1 exec "$serial" my_node` で使えます。

### 2. ADB 接続と転送

USB ではホストの `lsusb` で Bus と Device を確認し、対象のデバイスだけを渡します。抜き差しで番号が変わったら再指定します。コンテナの ADB 鍵は専用ボリュームに保存され、ホストの鍵とは別に機体側の許可が必要です。

```bash
# DJI 2ca3:001f が 1 台だけの場合。再接続で番号が変わったときも再実行
./sdk/s1 usb auto
# 番号を指定する場合の例
# ./sdk/s1 usb /dev/bus/usb/001/005
./sdk/s1 devices
```


```bash
serial=YOUR_ADB_SERIAL
./sdk/s1 probe "$serial"
./sdk/s1 deploy "$serial"
./sdk/s1 check "$serial"
```

`probe` は API、ABI、実行ユーザーを表示します。転送時は ARM64 を優先し、Android 用 ELF を確認して一時ファイルに送ります。取り戻した内容が一致したら権限を 700 にして `/data/local/tmp/robot-sdk/s1_node` に移します。実行前にも照合するため、再ビルド後は再転送してください。

### 3. Wi-Fi でライブ観測する

例では PC が 192.168.1.10、機体が 192.168.1.42 です。PC の指定 IP に機体から UDP 17651 が到達できることを確認します。GUI を使う場合は通常セットアップ後に `./dev-env/scripts/run-dev gui` を起動します。KDE の **Robot Control Center → RoboMaster S1** からも接続・転送・観測・起動ができます。KDE 端末では `./sdk/s1` を `/sdk/s1` に読み替えます。

端末 A で受信を開始します。KDE 起動中は S1 用 Lichtblick が自動で開きます。再表示には `./sdk/s1 view` を使います。

```bash
./sdk/s1 observe 192.168.1.10 192.168.1.42
```

端末 A に **Ready** が出た後、先ほどの serial を設定した端末 B で約 30 秒間送信します。

```bash
./sdk/s1 run "$serial" 192.168.1.10 600 --sensors
```

受信は Ctrl+C で終了し、`dev-env/artifacts/s1-日時/` の MCAP を MCAP Navigator で開きます。送信フレーム数 0 は連続運転です。`./sdk/s1 stop` は PC 側の ADB コンテナと観測を停止します。機体プロセスの終了は保証しないため初回は有限回で試してください。

| ROS 2 トピック | 型 | 内容 |
|---|---|---|
| /s1/state | String | schema 1 の JSON。機体の単調時計 mono_ns を含む |
| /s1/seq | UInt64 | 送信連番。欠落や順序の確認に使用 |
| /s1/value | Float64 | 自作の指標。初期値は起動後の秒数 |
| /s1/gyro | Vector3Stamped | 角速度 rad/s |
| /s1/accel | Vector3Stamped | 加速度 m/s² |

ベクトルの時刻は PC 受信時刻、座標系は Android のセンサー軸です。車体座標への変換は行いません。`--sensors` は Android が提供する値だけを送ります。値が出ない場合はオプションを外し、まず連番と経過秒数の到着を確認してください。DJI 固有の内部バスや車体制御 API はこのサンプルの対象外です。


### 4. ARMv7 版 LWRCL を実機で使う場合

このビルドの Zenoh が参照する getifaddrs と freeifaddrs は API 21 の NDK システムライブラリでは解決できません。API 24 未満は上記の UDP 方式を使います。64bit 専用端末にも lwrcl32 は転送できません。端末が 32bit アプリを実行できることを確認してください。

初回セットアップに ARMv7 の SDK が含まれます。既存の Android NDK r28c イメージから ARMv7 の SDK だけを準備する場合は `./dev-env/scripts/setup-s1-lwrcl` を使います。生成先は `dev-env/artifacts/s1-sdk/armeabi-v7a` です。

```bash
# 端末 A。PC の Wi-Fi IP に限定して TCP 7447 を開く
./sdk/s1 router 192.168.1.10
```

このポートは認証・暗号化なしで開発用 Zenoh ルーターにつながります。隔離した実験ネットワークでだけ使用し、試験後は Ctrl+C で閉じてください。

```bash
# 端末 B。最新版テンプレートから作成したプロジェクトで実行
./sdk/s1 build my_s1 lwrcl32
./sdk/s1 deploy "$serial" s1_lwrcl
./sdk/s1 check "$serial" s1_lwrcl
./sdk/s1 zenoh "$serial" 192.168.1.10
```

[診断ノード](../../../../../samples/robomaster-s1/src/lwrcl.cpp) は /s1/lwrcl_status に std_msgs/msg/String を 0.5 秒間隔で 30 回送信します。受信確認には起動前に別端末で以下を実行します。

```bash
./dev-env/scripts/workspace run --rm --no-deps dev ros2 topic echo /s1/lwrcl_status std_msgs/msg/String
```

ROS_DOMAIN_ID の既定値は 42 です。変更した環境では zenoh コマンドにも同じ値を渡します。独自ターゲットは CMake で RobotSDK::lwrcl にリンクして install します。別名を使う場合は `S1_LWRCL32=1 ./sdk/s1 deploy "$serial" my_node` と `./sdk/s1 zenoh "$serial" 192.168.1.10 my_node` を使います。実行ファイルと依存する共有ライブラリは `dev-env/artifacts/bin/s1/lwrcl32/` に集め、転送後に照合します。
