# ロボット SDK

[S1 の ROS 2、シミュレーター、H.264 受信](robot/s1/ros2/README.md) ｜ [API と実機試験 PDF](../dev-env/docs/PDF/Technical/RoboMaster-S1/07-s1-api.pdf)

[S1 の導入、C++ アプリの実行、純正状態への復旧](../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../dev-env/docs/PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

S1 の C++ アプリは、Zenoh-Pico を使って ROS 2 トピックを購読・配信します。PC 側の ROS 2 ブリッジとルーターは、`./sdk/s1 launch` と `./sdk/s1 app-run` が自動で起動します。既定値は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](../dev-env/docs/MD/Technical/Microduck/03-robotd-internals.md)（[PDF](../dev-env/docs/PDF/Technical/Microduck/03-robotd-internals.pdf)）を見てください。

Microduck 開発環境と SDK の技術解説は、[PDF](../dev-env/docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) と [Markdown・図と実装へのリンク](../dev-env/docs/MD/Technical/Microduck/01-microduck-architecture.md) の両方で読めます。

[LWRCL Native・Yocto SDK・Android の使い方](../dev-env/docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

[Microduck アプリの作成・x86_64 SIL・ARM64 実機転送・バックエンド切替](../dev-env/docs/MD/Technical/Microduck/06-microduck-app.md)

[Microduck 関節制御ノード](../dev-env/docs/MD/Technical/Microduck/09-microduck-lwrcl-workflow.md) は `./sdk/microduck nodes sil --steps 200` で試せます。Yocto 向けにビルドするときは `./sdk/microduck nodes build --target yocto` を使います。[ドライバー](robot/microduck/dynamixel.hpp)は Linux 用で、実機に対しては既定で読み出し専用になっています。

- [実機向け C++ 制御、ROS 2、クロスツールチェーン](robot/README.md)
- [MuJoCo・Isaac の SIL と強化学習](sim/README.md)
- `CMakeLists.txt` は制御ライブラリと Linux SIL ワーカーのビルド入口です。

## CMake プロジェクト

```bash
./sdk/microduck new my_duck
./sdk/build my_duck --target sil
./sdk/microduck sil duck_node --backend robotd
./sdk/build my_duck --target stock
./sdk/build my_duck --target yocto
```

既存の CMake プロジェクトをビルドするときは、そのディレクトリを `sdk/build` に指定します。プロジェクトの側では、SDK を次のように取り込みます。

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

[機体接続](robot/microduck/client.hpp)と[機器インターフェース](robot/microduck/body.hpp)は、どのターゲットでも共通です。stock では外部ミドルウェアへの依存を外します。独自のプロジェクトでも、ソースの切り替えは [テンプレート](../samples/microduck-app/CMakeLists.txt) と同じやり方にしてください。ビルドでは `CMakeLists.txt` の install 規則を使います。

## 単体 C++17 プログラム

セットアップを済ませたあと、ホストのリポジトリ直下で実行します。コンパイラには dev イメージのものを使います。ビルドの対象は単一の C++ ソースで、同じディレクトリにあるヘッダーも使えます。

```bash
cp samples/controllers/hello.cpp ~/my_app.cpp
./sdk/build ~/my_app.cpp
```

[hello.cpp](../samples/controllers/hello.cpp) は `main()` を持つプログラムで、`Hello, SDK!` と表示します。ビルドしたものは、KDE の **Robot Control Center → Run Program → my_app** から起動できます。KDE のターミナルでは、`/sdk/build /host/shared/my_app.cpp` のようにして共有フォルダ内のコードもビルドできます。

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

SIL 用のターゲットでは、main 関数とプロセス間通信を SDK が用意します。Microduck の場合は [walk.cpp](../samples/controllers/walk.cpp) を編集して、20 ms ごとに観測値と推論結果を受け取り、14 関節の指令を返す処理を書きます。標準出力は通信に使っているので、診断のメッセージは標準エラー出力に出してください。

ONNX には、float32 の入力 `[1,61]`、出力 `[1,14]` を持つ velstand 互換のモデルを指定します。省略すると同梱の velstand を使います。重みは実行ファイルに格納され、起動時に SIL 側の ONNX Runtime が読み込んで推論します。実行ファイルと重みの SHA-256 は、MCAP の `/microduck/policy_step` に記録されます。

出力先は `dev-env/artifacts/bin/<target>/<name>` です。同じ名前でビルドし直すと、成功したときに置き換わります。標準の `walk` と `balance` はセットアップで生成されるので、自分で作ったものには別の名前を付けてください。選択画面で選ぶ実行ファイルは、信頼できるものに限ってください。なお、ここでできるのは Linux 用の SIL バイナリで、実機や Isaac Sim 向けではありません。

GUI での選択を省いて KDE のターミナルから実行する場合も、同じファイルを指定できます。

```bash
cd /workspace
./scripts/run-microduck --worker artifacts/bin/microduck/walk-v1 --steps 100
./scripts/run-sil --worker artifacts/bin/pendulum/balance-v1 --steps 100
```

## ホストの Python テスト

リポジトリ直下で `python3 -B sdk/test` を実行します。ネットワークやロボットを使わない単体テストが対象です。パスの一部（例 `wifi`）を引数に渡すとテストを絞れます。`--list` で対象を一覧表示し、`--verbose` で各テストの出力を表示します。任意の Python パッケージが入っていない場合は、該当するテストをスキップします。
