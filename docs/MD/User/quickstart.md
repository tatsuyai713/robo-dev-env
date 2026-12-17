# C++ アプリを作って SIM で試す

[パッケージの診断、Watchdog、接続ノード数](diagnostics.md)

[duck config と s1 config で SIM・学習を設定する](config.md)

実機、USB、学習済みモデルの用意は不要です。[セットアップ](../../../dev-env/README.md) のあと、KDE の **Robot Development Terminal** または [接続済みの VS Code](../../../dev-env/VSCode-WSL.md) で作業します。VS Code の統合ターミナルは `/robo-dev-env` で開きます。

## 1　初回だけプロジェクトを作る

使う機種のコマンドを選びます。名前は英小文字から始めて、英小文字・数字・ハイフン・アンダースコアの合計 49 字以内です。

| 機種 | 作成 | 作成済みの一覧 |
|---|---|---|
| Microduck | `duck project new myduck` | `duck project list` |
| RoboMaster S1 | `s1 project new myapp` | `s1 project list` |

KDE では **Robot Control Center → Development → New C++ App** から機種と名前を選ぶと、作成したソースが Kate で開きます。既存のアプリは **Edit App** で開きます。

### 学習用と実行用を分ける

作成はどちらも `project new 名前` です。学習用を作るときだけ `--training` を付けます。`project list` は全種類を表示し、`--app` で実行用に絞れます。`project info 名前` は種類を自動判定します。

| 目的 | S1 | Microduck |
|---|---|---|
| 学習用の作成 | `s1 project new mytrain --training` | `duck project new mytrain --training` |
| 学習用の一覧 | `s1 project list --training` | `duck project list --training` |
| 学習の実行 | `s1 train mytrain` | `duck train mytrain` |
| 推論アプリの作成 | `s1 project new drive --from mytrain` | `duck project new walk --from mytrain` |
| SIM で動かす | `s1 sim drive --live` | `duck sim walk --x 1.0 --y 0.5 --live` |

S1 は、作成したあと [io.yaml](signals.md) で信号とモデルの入出力を決め、`s1 project generate mytrain` でファイルを作ってから、`model.py` と `train.py` の `USER CODE BEGIN` から `USER CODE END` までの間にモデルと報酬を書きます。動くサンプルから始めるには、作成時に `--example goal` を付けます。学習後に `s1 project new drive --from mytrain` で独立した推論アプリを作り、`s1 project build drive --sim` でビルドします。Microduck も同じ順です。`duck project generate mytrain` のあと model.py と train.py の区画を書き、`duck train mytrain` で学習します。`--example goal` で動くサンプルから始められます。学習後に `duck project new walk --from mytrain` で推論アプリを作り、`duck sim walk --x 1.0 --y 0.5` で robotd SIM に目標を送って試します。手順は [Microduck の 02](Microduck/02-mujoco.md) と [04](Microduck/04-application.md) にあります。

S1 の C++ アプリも同じ順で進めます。`s1 project new myapp` のあと io.yaml で信号を選び、`s1 project generate myapp` で生成された `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に自分のコードを書きます。生成し直しても、この間のコードは残ります。手順と制約は、作成したフォルダの README.md にあります。

作成先は [workspace](../../../workspace/README.md) の下です。S1 のアプリは `workspace/s1/app/`、学習用は `workspace/s1/training/` に、Microduck は `workspace/microduck/` の同じ名前のフォルダに入ります。開発コンテナの中では `/robo-dev-env/workspace` です。学習用と実行用では別の名前を使います。実際の場所は `s1 project info mytrain` または `duck project info mytrain` で確認できます。

| 種類 | S1 | Microduck |
|---|---|---|
| 学習コード・設定 | `workspace/s1/training/` | `workspace/microduck/training/` |
| 目標追従の学習結果 | `workspace/s1/results/training/` | `workspace/microduck/results/training/` |
| C++ アプリ | `workspace/s1/app/` | `workspace/microduck/app/` |

### Bash の Tab 補完

コンテナの新しい端末で `s1 project b` と入力して Tab を押すと `build` になります。続けて空白の後で Tab を押すと実行用の名前が補完されます。候補が複数ある場合はもう一度押して一覧を表示します。`s1 train ` では学習用だけが候補です。`duck` も同様です。開いたままの端末では `source /sdk/tools/robot-completion.bash` を実行してください。

### 実機を選択し、機体のシェルを開く

| 操作 | S1 | Microduck |
|---|---|---|
| 接続先を保存 | `s1 select シリアル番号` | `duck select user@robot-host` |
| 保存した機体に接続 | `s1 shell` | `duck shell` |
| 今回だけ接続先を指定 | `s1 shell シリアル番号` | `duck shell user@robot-host` |

S1 は登録済みの機体を USB で 1 台だけ接続し、`s1 list --usb` でシリアル番号を更新します。`s1 list` で登録一覧、`s1 id` で選択中のシリアル番号、`s1 info` で[機体情報](RoboMaster-S1/02-project.md)を確認できます。シェルには登録済みの S1 を USB で 1 台だけ接続します。**Android の root 権限**で開きます。

Microduck は [SSH の接続確認](Microduck/01-drive.md) を済ませてください。どちらも `exit` で PC の端末に戻ります。SIM 開発には実機接続は不要です。

## 2　ソースを編集して保存する

- **Microduck** は `workspace/microduck/app/myduck/src/behavior.cpp` の `control()` を編集します。標準設定では状態を配信し、車体への速度指令は無効です。テストは同じプロジェクトの `tests/behavior.cpp` です。
- **S1** は、作成直後のフォルダに C++ のコードがまだありません（`README.md`、`io.yaml`、`CMakeLists.txt`、`project.json` だけ）。次の 3 つを行います。
  1. `workspace/s1/app/myapp/io.yaml` で、機体の状態 `raw` と文字列の出力 `hello` の 2 行の先頭にある `#` と、その後ろの空白 1 個を消します。字下げの空白 2 個は残します。

     ```yaml
     inputs:
       raw: /sdk/raw  # std_msgs/msg/String  温度・CPU・無線などの JSON
     outputs:
       hello: /user/hello  # std_msgs/msg/String  SDK サンプルの文字列
     ```

  2. `s1 project generate myapp` を実行します。`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake` ができます。
  3. `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に、次の 4 行を書きます。文字列は好きなものに変えてかまいません。

     ```cpp
     if (!raw) return;                      // raw をまだ受信していない
     std_msgs::msg::String msg;
     msg.data = "Hello from myapp!";
     hello->publish(msg);
     ```

  io.yaml を編集せずに `s1 sim myapp` を実行すると「node.hpp がまだありません」と表示されて止まります。詳しい説明は [S1 の 02 の 2 章](RoboMaster-S1/02-project.md) にあります。

ソースと結果は、リポジトリ直下の `workspace/` に残ります。**このフォルダの中身は親リポジトリの Git 管理対象外です。** `dev-env/artifacts/` は作り直せるビルド結果とキャッシュだけで、自分のファイルは入りません。 残したいプロジェクトはフォルダごと別途バックアップするか、独立した Git リポジトリで管理してください。

## 3　ビルドと SIM 実行

ビルドだけ行う場合、S1 は `s1 project build myapp` で実機用、`s1 project build myapp --sim` で SIM 用を作ります。ビルドだけでは実機への転送や起動は行いません。Microduck の `duck project build myduck` は SIM 用です。Yocto 実機用は `duck project build myduck --yocto` を使います。[機体内で複数のアプリを Zenoh で接続する手順](Microduck/06-deploy.md)を参照してください。

編集後すぐ試すには、次のコマンドでビルドから SIM 実行までまとめて行えます。

| 機種 | ビルドと実行 | 結果の確認 |
|---|---|---|
| Microduck | `duck sim myduck` | 端末のテスト結果と MCAP の保存先。記録から `/sim/microduck/sdk/state` を確認 |
| S1 | `s1 sim myapp` | 端末の最後に `"success": true`、`counts` の `"/sim/user/hello"`（10 秒でおよそ 180 件）と、`SIM OK` に続く report.json の場所 |

映像やグラフも見るときは `--live` を付けます。例は `s1 sim myapp --live` です。KDE の **Run in SIM** でも保存済みのソースをビルドし、Lichtblick を開きます。過去の記録は **MCAP Navigator** で再生できます。

- Microduck の記録は `workspace/microduck/results/recordings/robotd-sil-日時/` にあります。アプリごとに `simapp_プロジェクト名` という実行ファイルを作ります。
- S1 の記録は `workspace/s1/results/sessions/myapp/sim-日時/recording/` にあります。ひとつ上の `report.json` の `counts` でトピック別の件数を確認できます。

## 4　S1 の機体内でアプリを動かす

新規の通常・推論アプリは SIM と同じソースを ARMv7、Android API 19 向けにビルドします。登録済みの S1 を USB で接続し、`s1 project deploy myapp` で常駐登録します。初回は自動で起動し、停止済みなら `s1 project start myapp` で再開できます。USB を外しても動作を続けます。停止するときは再接続して `s1 project stop myapp` を実行します。

機体内と Wi-Fi 上で Zenoh ピアを探索できます。PC では `s1 topic list -t` を使います。計測値は機体の `s1_telemetry` から直接受信します。[機体の選択と複数アプリの起動手順](RoboMaster-S1/02-project.md) を参照してください。

## 困ったとき

- `Already exists` が出たら、一覧で名前を確認し、手順 2 から再開します。S1 のプロジェクトは、作成済みの名前で `s1 project new` を実行しても止まらず、自分のコードを残して自動生成の部分だけを作り直します。
- S1 のアプリで `s1 project build` などが「CMakeLists.txt は古いひな形」と警告したら、`s1 project migrate myapp` で更新します。自分で書き足した行は残り、元のファイルは `CMakeLists.txt.bak` に残ります。先に変更点だけを見るには `--dry-run` を付けます。詳しくは [02](RoboMaster-S1/02-project.md) の「SDK を更新したあとの CMakeLists.txt」を参照してください。
- 同じ名前の `s1 train` や、同じアプリの `s1 project build --sim` がすでに動いているときは、エラーにならず「終わるまで待ちます」と表示して順番を待ちます。待たずにやめるには Ctrl+C を押します。
- S1 の SIM は ROS 2 を導入済みの開発コンテナ内で実行するのが簡単です。
- SIM が使用中なら、先に起動した端末で Ctrl+C を押して記録の完了を待ちます。ビルドが失敗した場合は最初のエラーとファイル名を確認し、修正して手順 3 を再実行します。

学習や推論は [機種別ガイド](README.md) と [信号の選択](signals.md) に進んでください。Microduck の通常の C++ アプリでは `io.yaml` は生成されません。S1 の C++ アプリは `io.yaml` で信号を選びます。
