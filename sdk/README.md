# ロボット SDK

[S1 と Microduck の PPO モデルを選び、MuJoCo または Isaac Lab で学習・検証する](../docs/MD/Technical/Isaac-PPO.md)

[パッケージの診断、Watchdog、接続ノード数](../docs/MD/User/diagnostics.md)

[duck config と s1 config で SIM・学習を設定する](../docs/MD/User/config.md)

SIM は標準で ROS Namespace `/sim` を使います。`io.yaml` には実機と共通の `/odom` などを指定し、SIM の通信用 CLI や MCAP では `/sim/odom` を参照します。

[S1 の ROS 2、シミュレーター、H.264 受信](robot/s1/ros2/README.md) ｜ [API と実機試験 PDF](../docs/PDF/Technical/RoboMaster-S1/07-s1-api.pdf)

[機種別の YAML から信号を選び、LWRCL の購読・配信コードを生成する手順](../docs/MD/User/signals.md)

[S1 の導入、C++ アプリの実行、純正状態への復旧](../docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../docs/PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

`s1 project` のアプリは `--backend zenoh`（既定。機体内と Wi-Fi のピアと直接通信）か `--backend native`（共有メモリ。機体の Zenoh の信号は io.yaml の `relay` で中継し、同じ `runtime.ipc_group` のアプリ同士は直接通信）で動きます。ソースと io.yaml はどちらでも同じです。1 つのプロジェクトに複数のノードを持たせるには `s1 project node add` を使います（[手順](../docs/MD/User/RoboMaster-S1/10-ball-pair.md)）。PC では `s1 topic list -t` で確認します。

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](../docs/MD/Technical/Microduck/03-robotd-internals.md)（[PDF](../docs/PDF/Technical/Microduck/03-robotd-internals.pdf)）を見てください。

Microduck 開発環境と SDK の技術解説は、[PDF](../docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) と [Markdown・図と実装へのリンク](../docs/MD/Technical/Microduck/01-microduck-architecture.md) の両方で読めます。

[LWRCL Native・Yocto SDK・Android の使い方](../docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

[Microduck のアプリ作成と SIM 実行](../docs/MD/User/Microduck/04-application.md) ｜ [Wi-Fi 配布と観測](../docs/MD/User/Microduck/06-deploy.md)

- [S1・Microduck の PPO 学習と SIM 検証](../docs/MD/Technical/Isaac-PPO.md)
- [実機向け C++ 制御、ROS 2、クロスツールチェーン](robot/README.md)
- [MuJoCo・Isaac の SIL と強化学習](sim/README.md)
- `CMakeLists.txt` はLWRCL 診断ノードのビルド入口です。

## C++ アプリの SIM 実行

[両機種のクイックスタート](../docs/MD/User/quickstart.md) に沿って、コンテナで `duck project new myduck` または `s1 project new myapp` を実行します。io.yaml で信号を選んだら `duck project generate myduck` または `s1 project generate myapp` でコードを生成し、app.hpp を編集してから `duck sim myduck` または `s1 sim myapp` で再ビルドから収録まで行えます。

## S1 のプロジェクト作成

[VS Code から desktop に接続](../dev-env/VSCode-WSL.md) して、統合ターミナルで実行します。通常の C++ アプリは `s1 project new myapp` で作れます。学習と推論は次の手順です。

```bash
s1 project new mytraining --training --example goal
s1 train mytraining
s1 project new mycontroller --from mytraining
s1 sim mycontroller
```

独自の学習モデルでは、[入出力 YAML](policy/s1_app/examples/goal/io.yaml) を参考に `io.yaml` を編集し、学習前に `s1 project generate mytraining` でコードを生成します。[プロジェクトの作成と SIM の検証](../docs/MD/User/RoboMaster-S1/02-project.md) と [Wi-Fi 配布と機体内実行](../docs/MD/Technical/RoboMaster-S1/12-s1-deployment.md) を参照してください。

## Microduck の目標追従

MuJoCo での学習（`duck train`）は、学習イメージと学習用の Python 環境を使います。初回に一度 `duck stock setup` を実行して用意します（無いときは `duck train` が「先に duck stock setup を実行してください」と表示して止まります）。

```bash
duck stock setup  # 初回のみ
duck project new mygoal --training --example goal
duck train mygoal --engine mujoco
duck project new mygoalapp --from mygoal
duck sim mygoalapp --x 0.8 --y 0 --until-reached 1
```

学習には [Isaac Lab の PhysX](../docs/MD/User/Microduck/03-isaac.md) も使えます。生成した C++ アプリは robotd SIM（MuJoCo）で検証します。[純正の歩行ポリシーの学習](../docs/MD/User/Microduck/08-stock.md) は関節を駆動するモデルを対象にします。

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
