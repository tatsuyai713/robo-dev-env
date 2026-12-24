# NAME　複数のノードを持つプロジェクト（RoboMaster S1）

このフォルダは、複数のノード（プログラム）でできたプロジェクトです。ノードごとにフォルダがあり、それぞれが `main.cpp` を持つ別々のプログラムになります。

場所: `FOLDER`

## 手順

1. `s1 project new NAME` でプロジェクトを作り（済み）、`s1 project node add NAME ノード名` でノードを追加する。このフォルダの下に `ノード名/` ができる。`s1 train` で学習したモデルをノードにするときは `s1 project node add NAME ノード名 --from 学習名`（`io.yaml` と `model.c` が入るので、手順 2〜4 は不要）。
2. 各ノードの `io.yaml` で使う信号を選ぶ。ノード同士のトピックは 2 通りです。(a) `s1 io` の一覧で inputs と outputs の両方にある信号（いまは `ball` だけ）は、送る側の `outputs` と受ける側の `inputs` に同じ名前で書く。(b) それ以外のデータは、`node.hpp` の `USER CODE BEGIN init` に rclcpp の `create_publisher` と `create_subscription` を自分で書く（トピック名は `local/my_topic` のような相対名にする）。
3. `s1 project generate NAME` を実行する。全ノードの `main.cpp`、`node.hpp`、`app.hpp` ができる。
4. 各ノードの `app.hpp`（必要なら `node.hpp`）の USER CODE 区画に処理を書く。
5. PC の SIM で動かして確かめる: `s1 sim NAME --live`。全ノードをビルドして SIM（仮想の S1）の上で順に起動し、10 秒後（`--seconds 秒数` で変更）に止めます。各ノードのログが表示され、`--live` を付けると Lichtblick でカメラ画像やトピックを見られます。
6. 実機で動かす: `s1 project deploy NAME` で全ノードをビルドして機体に停止状態で登録し、`s1 project start NAME` で起動する。ログは `s1 project logs NAME`、停止は `s1 project stop NAME`。

SIM に常駐させて試すときは、手順 6 のコマンドに `--sim` を付けます（`s1 project deploy NAME --sim` → `s1 project start NAME --sim`）。

ノードは rclcpp 互換の LWRCL でビルドされます。生成される `main.cpp` は `rclcpp::spin()` を呼ぶので、1 つのノードのコールバックは 1 つずつ順に動きます。LWRCL で使える rclcpp の API の範囲は `docs/MD/Technical/Environment/21-lwrcl-rclcpp.md` にあります。

## 機体での名前

各ノードは、機体に `NAME-ノード名` の名前で 1 本ずつ登録されます。

| 操作 | 対象 |
|---|---|
| `s1 sim NAME` | 全ノード。PC の SIM で順に起動し、時間が来たら逆の順に止める |
| `s1 project deploy NAME` | 全ノード。ノードごとにビルドして登録する |
| `s1 project start NAME`、`status`、`logs`、`check` | 全ノード。追加した順 |
| `s1 project stop NAME`、`remove` | 全ノード。追加した逆の順 |
| `s1 project start NAME-ノード名` など | そのノードだけ |
| `s1 project node list NAME` | ノードと登録名の一覧 |

## ノード同士の通信

各ノードの `io.yaml` には `runtime: ipc_group: NAME` が入っています。`--backend native` では、同じプロジェクトのノード同士の通信と、カメラのカラー画像（`camera_yuy2`）が、機体内中継を通らずに共有メモリで直接届きます。機体の Zenoh の信号（`joints` など）を Native のノードで使うときは、そのノードの `io.yaml` の `relay` に書きます。`--backend zenoh` では `runtime` は使われません。

各ノードのフォルダの中身と書き方は、ノードのフォルダの `README.md` を見てください。
