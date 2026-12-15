# Robot SDK

[S1 の ROS 2・3D SIM・H.264 受信（ros-jazzy-ffmpeg-image-transport）](robot/s1/ros2/README.md) ｜ [API と実機試験 PDF](../dev-env/docs/PDF/Technical/RoboMaster-S1/07-s1-api.pdf)

[RoboMaster S1 ｜ 初回導入・Wi-Fi Launcher・CMake アプリ開発・純正復旧](../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../dev-env/docs/PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

S1 の C++ アプリは Zenoh-Pico で ROS 2 トピックを購読・配信します。`./sdk/s1 launch` と `./sdk/s1 app-run` は PC の ROS 2 ブリッジとルーターを自動起動します。既定は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

**robotd の通信・サーボ・IMU・Zenoh 接続**　[図解と仕様](../dev-env/docs/MD/Technical/Microduck/03-robotd-internals.md) ｜ [PDF](../dev-env/docs/PDF/Technical/Microduck/03-robotd-internals.pdf)

**Microduck 開発環境と SDK の技術解説**　[PDF](../dev-env/docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) ｜ [Markdown・図と実装へのリンク](../dev-env/docs/MD/Technical/Microduck/01-microduck-architecture.md)

[LWRCL Native・Yocto SDK・Android の使い方](../dev-env/docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

[Microduck アプリの作成・x86_64 SIL・ARM64 実機転送・バックエンド切替](../dev-env/docs/MD/Technical/Microduck/06-microduck-app.md)

[Microduck 関節制御ノード](../dev-env/docs/MD/Technical/Microduck/09-microduck-lwrcl-workflow.md) は `./sdk/microduck nodes sil --steps 200` で試せます。Yocto 向けには `./sdk/microduck nodes build --target yocto` を使います。[ドライバー](robot/microduck/dynamixel.hpp)は Linux 用で、実機は既定で読出し専用です。

- [実機向け C++ 制御、ROS 2、クロスツールチェーン](robot/README.md)
- [MuJoCo・Isaac の SIL と強化学習](sim/README.md)
- `CMakeLists.txt` は制御ライブラリと Linux SIL ワーカーのビルド入口です。

## CMake プロジェクト

```bash
./sdk/microduck new my_duck
./sdk/build my_duck --target sil
./sdk/microduck sil duck_node --backend mujoco
./sdk/build my_duck --target stock
./sdk/build my_duck --target yocto
```

既存の CMake プロジェクトはディレクトリを `sdk/build` に指定します。SDK は次のように利用できます。

```cmake
cmake_minimum_required(VERSION 3.22)
project(my_robot LANGUAGES CXX)
find_package(RobotSDK CONFIG REQUIRED)
add_executable(my_robot src/main.cpp src/control.cpp)
target_link_libraries(my_robot PRIVATE RobotSDK::microduck)
if(TARGET RobotSDK::lwrcl)
  target_link_libraries(my_robot PRIVATE RobotSDK::lwrcl)
endif()
install(TARGETS my_robot RUNTIME DESTINATION .)
```

[機体接続](robot/microduck/client.hpp)と[機器インターフェース](robot/microduck/body.hpp)は全対象に共通です。stock では外部ミドルウェアの依存を外します。独自プロジェクトではソースの切り替えを [テンプレート](../samples/microduck-app/CMakeLists.txt) と同じように行ってください。ビルドは `CMakeLists.txt` の install 規則を使います。

## 単体 C++17 プログラム

ホストのリポジトリ直下で、セットアップ後に実行します。コンパイラは dev イメージを使います。単一の C++ ソースと同じディレクトリにあるヘッダーを利用できます。

```bash
cp samples/controllers/hello.cpp ~/my_app.cpp
./sdk/build ~/my_app.cpp
```

`main()` を持つ [hello.cpp](../samples/controllers/hello.cpp) は `Hello, SDK!` を表示します。KDE の **Robot Control Center → Run Program → my_app** で起動できます。KDE の端末では `/sdk/build /host/shared/my_app.cpp` のように共有フォルダー内のコードもビルドできます。

## SIL の制御プログラムを作る

```bash
cp samples/controllers/walk.cpp ~/my_walk.cpp
./sdk/build microduck ~/my_walk.cpp --name walk-v1
./sdk/build microduck ~/my_walk.cpp ~/weights.onnx --name walk-v2
./sdk/build pendulum sdk/sim/native/pendulum/control.cpp --name balance-v1
```

| ターゲット | ユーザーが実装するもの | 選択画面 |
|---|---|---|
| app | 通常の main 関数 | Run Program |
| microduck | [microduck::control](robot/microduck/controller.hpp) | Microduck SIL |
| pendulum | [control_step](sim/native/pendulum/control.hpp) で −1〜1 の力を返す関数 | MuJoCo SIL |

SIL 用は SDK が main 関数とプロセス間通信を提供します。Microduck は [walk.cpp](../samples/controllers/walk.cpp) を編集し、20 ms ごとに観測値と推論結果を受け取って 14 関節の指令を返します。標準出力は通信用なので、診断には標準エラー出力を使います。

ONNX は float32 入力 `[1,61]`、出力 `[1,14]` の velstand 互換モデルです。省略時は同梱の velstand を使います。実行ファイルに重みを格納し、起動時に SIL 側の ONNX Runtime が読み込んで推論します。MCAP の `/microduck/policy_step` に実行ファイルと重みの SHA-256 を記録します。

出力先は `dev-env/artifacts/bin/<target>/<name>` です。同じ名前で再ビルドすると成功時に置き換えます。標準の `walk` と `balance` はセットアップで生成するため、独自版は別名にしてください。選択する実行ファイルは信頼できるものに限ってください。Linux 用の SIL バイナリは実機や Isaac Sim 向けではありません。

KDE 端末から GUI 選択を省略する場合も同じファイルを指定できます。

```bash
cd /workspace
./scripts/run-microduck --worker artifacts/bin/microduck/walk-v1 --steps 100
./scripts/run-sil --worker artifacts/bin/pendulum/balance-v1 --steps 100
```
