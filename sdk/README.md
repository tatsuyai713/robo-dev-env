# ロボット SDK

[パッケージの診断、Watchdog、接続ノード数](../docs/MD/User/diagnostics.md)

[duck config と s1 config で SIM・学習を設定する](../docs/MD/User/config.md)

SIM は標準で ROS Namespace `/sim` を使います。`io.yaml` には実機と共通の `/odom` などを指定し、SIM の通信用 CLI や MCAP では `/sim/odom` を参照します。

[S1 の ROS 2、シミュレーター、H.264 受信](robot/s1/ros2/README.md) ｜ [API と実機試験 PDF](../docs/PDF/Technical/RoboMaster-S1/07-s1-api.pdf)

[機種別の YAML から信号を選び、LWRCL の購読・配信コードを生成する手順](../docs/MD/User/signals.md)

[S1 の導入、C++ アプリの実行、純正状態への復旧](../docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../docs/PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

新規の `s1 project` は LWRCL の Zenoh で機体内のプロジェクト同士を直接接続します。Wi-Fi でもピアを探索します。PC では `s1 topic list -t` で確認します。

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](../docs/MD/Technical/Microduck/03-robotd-internals.md)（[PDF](../docs/PDF/Technical/Microduck/03-robotd-internals.pdf)）を見てください。

Microduck 開発環境と SDK の技術解説は、[PDF](../docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) と [Markdown・図と実装へのリンク](../docs/MD/Technical/Microduck/01-microduck-architecture.md) の両方で読めます。

[LWRCL Native・Yocto SDK・Android の使い方](../docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

[Microduck アプリの作成・x86_64 SIL・ARM64 実機転送・バックエンド切替](../docs/MD/Technical/Microduck/06-microduck-app.md)

[Microduck 関節制御ノード](../docs/MD/Technical/Microduck/09-microduck-lwrcl-workflow.md) は `duck nodes sil --steps 200` で試せます。Yocto 向けにビルドするときは `duck nodes build --target yocto` を使います。[ドライバー](robot/microduck/dynamixel.hpp)は Linux 用で、実機に対しては既定で読み出し専用になっています。

- [実機向け C++ 制御、ROS 2、クロスツールチェーン](robot/README.md)
- [MuJoCo・Isaac の SIL と強化学習](sim/README.md)
- `CMakeLists.txt` はLWRCL 診断ノードのビルド入口です。

## C++ アプリの SIM 実行

[両機種のクイックスタート](../docs/MD/User/quickstart.md) に沿って、コンテナで `duck project new myduck` または `s1 project new myapp` を実行します。編集後は `duck sim myduck` または `s1 sim myapp` で再ビルドから収録まで行えます。

## S1 のプロジェクト作成

[VS Code から desktop に接続](../dev-env/VSCode-WSL.md) して、統合ターミナルで実行します。通常の C++ アプリは `s1 project new myapp` で作れます。学習と推論は次の手順です。

```bash
s1 project new mytraining --training --example goal
s1 train mytraining
# /robo-dev-env/workspace/s1/training/mytraining/io.yaml を編集・保存
# 次のコマンドで推論パッケージと io.hpp を生成
s1 project new mycontroller --from mytraining
s1 sim mycontroller
```

[入出力 YAML](policy/s1_lwrcl/io.yaml) を別途指定する場合は生成時に `--io PATH` を付けます。生成先の main.cpp は LWRCL で位置と目標を購読し、推論した速度を配信します。旧 Android の単一ファイル用には android.cpp を使います。[各ファイルと SIM の検証手順](../docs/MD/User/RoboMaster-S1/02-project.md) も参照してください。

## CMake プロジェクト

以前の形式の CMake アプリの手順です。新しく作るアプリは `duck project new 名前` で作ります（[クイックスタート](../docs/MD/User/quickstart.md)）。

```bash
duck new my_duck
./sdk/build my_duck --target sil
duck sil duck_node --backend robotd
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

[hello.cpp](../samples/controllers/hello.cpp) は `main()` を持つプログラムで、`Hello, SDK!` と表示します。ビルドしたものは、KDE の **Robot Control Center → Run Compiled App → my_app** から起動できます。KDE のターミナルでは、`/sdk/build /host/shared/my_app.cpp` のようにして共有フォルダ内のコードもビルドできます。

## SIL の制御プログラムを作る

```bash
cp samples/controllers/walk.cpp ~/my_walk.cpp
./sdk/build microduck ~/my_walk.cpp --name walk-v1
./sdk/build microduck ~/my_walk.cpp ~/weights.onnx --name walk-v2
```

| ターゲット | ユーザーが実装するもの | 選択画面 |
|---|---|---|
| app | 通常の main 関数 | Run Compiled App |
| microduck | [microduck::control](robot/microduck/controller.hpp) | Microduck SIL |

SIL 用のターゲットでは、main 関数とプロセス間通信を SDK が用意します。Microduck の場合は [walk.cpp](../samples/controllers/walk.cpp) を編集して、20 ms ごとに観測値と推論結果を受け取り、14 関節の指令を返す処理を書きます。標準出力は通信に使っているので、診断のメッセージは標準エラー出力に出してください。

ONNX には、float32 の入力 `[1,61]`、出力 `[1,14]` を持つ velstand 互換のモデルを指定します。省略すると同梱の velstand を使います。重みは実行ファイルに格納され、起動時に SIL 側の ONNX Runtime が読み込んで推論します。実行ファイルと重みの SHA-256 は、MCAP の `/sim/microduck/policy_step` に記録されます。

出力先は `dev-env/artifacts/bin/<target>/<name>` です。同じ名前でビルドし直すと、成功したときに置き換わります。標準の `walk` はセットアップで生成されるので、自分で作ったものには別の名前を付けてください。選択画面で選ぶ実行ファイルは、信頼できるものに限ってください。なお、ここでできるのは Linux 用の SIL バイナリで、実機や Isaac Sim 向けではありません。

GUI での選択を省いて KDE のターミナルから実行する場合も、同じファイルを指定できます。

```bash
cd /robo-dev-env/dev-env
./scripts/run-microduck --worker artifacts/bin/microduck/walk-v1 --steps 100
```

## ホストの Python テスト

リポジトリ直下で `python3 -B sdk/test` を実行します。ネットワークやロボットを使わない単体テストが対象です。パスの一部（例 `wifi`）を引数に渡すとテストを絞れます。`--list` で対象を一覧表示し、`--verbose` で各テストの出力を表示します。任意の Python パッケージが入っていない場合は、該当するテストをスキップします。
