# S1 の USB ADB 経路と Android 版別のビルド

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

USB ADB で機体にプログラムを転送して起動し、UDP または Zenoh で PC へ値を送る経路の資料です。個別の USB 試験と、API や ABI が異なる Android 機体向けのビルドに使います。Wi-Fi Launcher を使う日常のアプリ開発には必要ないので、その手順は [ユーザーガイド](../../User/README.md) を見てください。

## Android バージョンとビルドの選択

| 実機 | ビルド名 | 通信 |
|---|---|---|
| Android 4.1〜4.4 系、API 16〜20、ARMv7 | legacy（r23c、API 16、NEON 指定なし） | s1_node → UDP → PC の ROS 2 / Zenoh |
| API 21 以上、ARMv7 または ARM64 | armeabi-v7a、arm64-v8a（r28c） | 同上 |
| API 24 以上、32bit ARMv7 アプリ対応 | lwrcl32（r28c） | s1_lwrcl → Zenoh TCP → PC |

L1860 は API 19 なので legacy 版を使います。この機体には libandroid.so がないため、--sensors を指定しても角速度と加速度は省略されます。詳しくは[実機の依存関係と QEMU 試験](stock-analysis.md)を見てください。

どの行に当たるかは、機体ごとに `./sdk/s1 probe SERIAL` が表示する API と ABI で判断します。通常アプリのビルドは、転送時に自動で選ばれます。古い Android で ABI 一覧が空の場合は、代わりに ro.product.cpu.abi を使います。API 15 以下、ARMv6、API 情報のない独自 OS には対応していません。legacy 版に使う NDK r23c は、[Android NDK 公式アーカイブ](https://github.com/android/ndk/wiki/Unsupported-Downloads) の SHA-1 と照合してから専用コンテナに入れます。

## 通信経路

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

この構成では、USB でプログラムを起動しながら Wi-Fi でデータを送れます。Wi-Fi での観測に TCP 版 ADB は要りません。UDP 構成なら、S1 側に ROS 2 や Zenoh をインストールする必要もありません。ただし、UDP は暗号化も認証も再送も行わないので、信頼できる隔離ネットワークの中で使ってください。受信元 IP を照合しても、送信者を認証したことにはなりません。

## 1. ビルドと PC 上の試験

次のコマンドは、ホストのプロジェクト直下で実行します。S1 の準備は通常の `run-dev setup` にも含まれています。先頭の行は、GUI を使わない場合の準備にも使えます。

```bash
./dev-env/scripts/run-dev s1 setup
./sdk/s1 test
./sdk/s1 new my_s1
./sdk/s1 build my_s1 host
./sdk/s1 build my_s1
```

- `test` は同梱サンプルの CTest と UDP ループバックを実行し、MCAP から状態、値、連番を各 30 件読み戻します。保存先は `dev-env/artifacts/s1-test-*` です。
- [テンプレート](../../../../../samples/robomaster-s1)のコピー先で `src/application.cpp` の `update` を編集し、それに合わせて `tests/application.cpp` も変更します。自作ロジックは `host` で検査できますが、Android 固有の処理は実機で確かめます。
- ビルドの種類を省略すると、legacy、armeabi-v7a、arm64-v8a の 3 種類をビルドします。個別にビルドするときは、末尾に `legacy`、`arm64-v8a` または `armeabi-v7a` を指定します。出力先は `dev-env/artifacts/bin/s1/<ABI>/s1_node` で、同名の実行ファイルはビルドのたびに更新されます。
- 既存プロジェクトでは、CMake で `find_package(RobotSDK CONFIG REQUIRED)` を呼び、対象に `RobotSDK::s1` をリンクして `install(TARGETS my_node RUNTIME DESTINATION .)` を定義します。別名を付けた引数なしのプログラムは、`./sdk/s1 deploy "$serial" my_node` と `./sdk/s1 exec "$serial" my_node` で使えます。

## 2. ADB 接続と転送

USB で接続するときは、ホストの `lsusb` で Bus と Device の番号を調べ、対象のデバイスだけを渡します。抜き差しで番号が変わったら、指定し直してください。コンテナの ADB 鍵は専用ボリュームに保存されるので、ホストの鍵とは別に、機体側での許可が必要です。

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

`probe` は API、ABI、実行ユーザーを表示します。転送では ARM64 を優先し、Android 用の ELF であることを確かめてから一時ファイルに送ります。取り戻した内容が一致したら、権限を 700 にして `/data/local/tmp/robot-sdk/s1_node` に移します。実行前にも照合するので、ビルドし直した後は転送もやり直してください。

## 3. Wi-Fi でライブ観測する

以下の例では、PC を 192.168.1.10、機体を 192.168.1.42 としています。始める前に、機体から PC の指定 IP へ UDP 17651 が届くことを確かめておきます。GUI を使う場合は、通常のセットアップを済ませてから `./dev-env/scripts/run-dev gui` を起動します。接続、転送、観測、起動は、KDE の **Robot Control Center → RoboMaster S1** からもできます。KDE のターミナルでは、`./sdk/s1` を `/sdk/s1` に読み替えてください。

端末 A で受信を始めます。KDE が起動していれば、S1 用の Lichtblick が自動で開きます。もう一度表示したいときは `./sdk/s1 view` を使います。

```bash
./sdk/s1 observe 192.168.1.10 192.168.1.42
```

端末 A に **Ready** と表示されたら、先ほどの serial を設定した端末 B から約 30 秒間送信します。

```bash
./sdk/s1 run "$serial" 192.168.1.10 600 --sensors
```

受信を Ctrl+C で終了したら、`dev-env/artifacts/s1-日時/` の MCAP を MCAP Navigator で開きます。送信フレーム数に 0 を指定すると連続運転になります。`./sdk/s1 stop` が止めるのは PC 側の ADB コンテナと観測で、機体側のプロセスが終了することまでは保証しません。そのため、初回は有限の回数で試してください。

| ROS 2 トピック | 型 | 内容 |
|---|---|---|
| /s1/state | String | schema 1 の JSON。機体の単調時計 mono_ns を含む |
| /s1/seq | UInt64 | 送信連番。欠落や順序の確認に使用 |
| /s1/value | Float64 | 自作の指標。初期値は起動後の秒数 |
| /s1/gyro | Vector3Stamped | 角速度 rad/s |
| /s1/accel | Vector3Stamped | 加速度 m/s² |

ベクトルの時刻は PC での受信時刻、座標系は Android のセンサー軸で、車体座標への変換はしていません。`--sensors` を指定したときに送るのは、Android が提供する値だけです。値が出ない場合はこのオプションを外し、まず連番と経過秒数が届くかどうかを見てください。DJI 固有の内部バスや車体制御 API は、このサンプルでは扱いません。

## 4. ARMv7 版 LWRCL を実機で使う場合

このビルドの Zenoh が参照する getifaddrs と freeifaddrs は、API 21 の NDK システムライブラリでは解決できません。API 24 未満の機体では、上記の UDP 方式を使います。64bit 専用の端末にも lwrcl32 は転送できないので、端末が 32bit アプリを実行できるかどうかを先に確かめてください。

ARMv7 の SDK は初回セットアップに含まれています。既存の Android NDK r28c イメージから ARMv7 の SDK だけを用意したいときは、`./dev-env/scripts/setup-s1-lwrcl` を使います。生成先は `dev-env/artifacts/s1-sdk/armeabi-v7a` です。

```bash
# 端末 A。PC の Wi-Fi IP に限定して TCP 7447 を開く
./sdk/s1 router 192.168.1.10
```

このポートは、認証も暗号化もなしで開発用の Zenoh ルーターにつながります。隔離した実験ネットワークの中だけで使い、試験が終わったら Ctrl+C で閉じてください。

```bash
# 端末 B。テンプレートから作成したプロジェクトで実行
./sdk/s1 build my_s1 lwrcl32
./sdk/s1 deploy "$serial" s1_lwrcl
./sdk/s1 check "$serial" s1_lwrcl
./sdk/s1 zenoh "$serial" 192.168.1.10
```

[診断ノード](../../../../../samples/robomaster-s1/src/lwrcl.cpp) は /s1/lwrcl_status に std_msgs/msg/String を 0.5 秒間隔で 30 回送信します。受信できているかを見るには、起動する前に、別の端末で次のコマンドを実行しておきます。

```bash
./dev-env/scripts/workspace run --rm --no-deps dev ros2 topic echo /s1/lwrcl_status std_msgs/msg/String
```

ROS_DOMAIN_ID の既定値は 42 です。この値を変えた環境では、zenoh コマンドにも同じ値を渡してください。独自のターゲットは、CMake で RobotSDK::lwrcl にリンクして install します。別名を使う場合は、`S1_LWRCL32=1 ./sdk/s1 deploy "$serial" my_node` で転送し、`./sdk/s1 zenoh "$serial" 192.168.1.10 my_node` で起動します。実行ファイルと、それが依存する共有ライブラリは `dev-env/artifacts/bin/s1/lwrcl32/` に集められ、転送後に照合されます。
