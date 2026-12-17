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

どちらも、io.yaml で信号を選んで自分のコードを書く C++ アプリ（モデルなし）を作ります。`project list` は名前と種類（`app`、`inference`、`training`）を 1 行ずつ表示します。Microduck の以前の SDK の形式で作ったプロジェクトには、行の最後に `以前の形式` が付きます。

KDE では **Robot Control Center → Development → New C++ App** から機種と名前を選ぶと、作成したソースが Kate で開きます。既存のアプリは **Edit App** で開きます。

### 学習用と実行用を分ける

次の表では、目標点まで進むサンプルを使います。`--training --example goal` を付けると、学習に必要なファイルがそろいます。`project list` は全種類を表示し、`--app` で実行用に絞れます。`project info 名前` は種類を自動判定します。

| 目的 | S1 | Microduck |
|---|---|---|
| 学習用の作成 | `s1 project new mytrain --training --example goal` | `duck project new mytrain --training --example goal` |
| 学習用の一覧 | `s1 project list --training` | `duck project list --training` |
| 学習の実行 | `s1 train mytrain` | `duck train mytrain` |
| 推論アプリの作成 | `s1 project new drive --from mytrain` | `duck project new walk --from mytrain` |
| SIM で動かす | `s1 sim drive --live` | `duck sim walk --x 1.0 --y 0.5 --live` |

目標点 `--x`、`--y` の範囲は機種で違います。S1 の `s1 sim` は出発点から 5 cm より遠く 30 cm 以内（省略時は前 0.2 m、左 0.1 m）で、範囲の外はエラーになります。Microduck の `duck sim` に距離の上限はなく、試験中に一度も転倒せず、終了時に目標から 0.25 m 以内なら成功です。

自分でモデルを書く場合は、表の作成コマンドから `--example goal` を外します。学習の前に、次の手順でモデルと報酬を用意します。

S1 は、作成したあと [io.yaml](signals.md) で信号とモデルの入出力を決め、`s1 project generate mytrain` でファイルを作ってから、`model.py` と `train.py` の `USER CODE BEGIN` から `USER CODE END` までの間にモデルと報酬を書きます。動くサンプルから始めるには、作成時に `--example goal` を付けます。学習後に `s1 project new drive --from mytrain` で独立した推論アプリを作り、`s1 project build drive --sim` でビルドします。Microduck も同じ順です。`duck project generate mytrain` のあと model.py と train.py の区画を書き、`duck train mytrain` で学習します。`--example goal` で動くサンプルから始められます。学習後に `duck project new walk --from mytrain` で推論アプリを作り、`duck sim walk --x 1.0 --y 0.5` で robotd SIM に目標を送って試します。手順は [Microduck の 02](Microduck/02-mujoco.md) と [04](Microduck/04-application.md) にあります。

C++ アプリも、どちらの機種も同じ順で進めます。`s1 project new myapp`（`duck project new myduck`）のあと io.yaml で信号を選び、`s1 project generate myapp`（`duck project generate myduck`）で生成された `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に自分のコードを書きます。生成し直しても、この間のコードは残ります。作成済みの名前で `project new` をもう一度実行しても、io.yaml と自分のコードを残して自動生成の部分だけを作り直します。手順と制約は、作成したフォルダの README.md にあります。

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

どちらの機種も、作成直後のフォルダに C++ のコードはまだありません（`README.md`、`io.yaml`、`CMakeLists.txt`、`project.json` だけ）。次の 3 つを行います。

1. io.yaml で、使う信号の 2 行の先頭にある `#` と、その後ろの空白 1 個を消します。字下げの空白 2 個は残します。
   - **S1** は `workspace/s1/app/myapp/io.yaml` で、機体の状態 `raw` と文字列の出力 `hello` を選びます。

     ```yaml
     inputs:
       raw: /sdk/raw  # std_msgs/msg/String  温度・CPU・無線などの JSON
     outputs:
       hello: /user/hello  # std_msgs/msg/String  SDK サンプルの文字列
     ```

   - **Microduck** は `workspace/microduck/app/myduck/io.yaml` で、duck_bridge のオドメトリ `odom` と口の開きの出力 `mouth` を選びます。

     ```yaml
     inputs:
       odom: /microduck/odom  # nav_msgs/msg/Odometry  robotd のオドメトリ (duck_bridge)
     outputs:
       mouth: /microduck/cmd_mouth  # std_msgs/msg/Float32  口の開き 0..1 (duck_bridge)
     ```

2. `s1 project generate myapp` または `duck project generate myduck` を実行します。`node.hpp`、`app.hpp`、`main.cpp`、`signals.cmake` ができます。
3. `app.hpp` の `USER CODE BEGIN control` から `USER CODE END control` までの間に、次の 4 行を書きます。文字列や値は好きなものに変えてかまいません。
   - **S1**

     ```cpp
     if (!raw) return;                      // raw をまだ受信していない
     std_msgs::msg::String msg;
     msg.data = "Hello from myapp!";
     hello->publish(msg);
     ```

   - **Microduck**

     ```cpp
     if (!odom) return;                     // odom をまだ受信していない
     std_msgs::msg::Float32 msg;
     msg.data = 0.5f;                       // 口を半分開ける
     mouth->publish(msg);
     ```

io.yaml を編集せずに `s1 sim myapp` や `duck sim myduck` を実行すると「node.hpp がまだありません」と表示されて止まります。詳しい説明は [S1 の 02 の 2 章](RoboMaster-S1/02-project.md) と [Microduck の 05 の 4 章](Microduck/05-sil.md) にあります。

ソースと結果は、リポジトリ直下の `workspace/` に残ります。**このフォルダの中身は親リポジトリの Git 管理対象外です。** `dev-env/artifacts/` は作り直せるビルド結果とキャッシュだけで、自分のファイルは入りません。 残したいプロジェクトはフォルダごと別途バックアップするか、独立した Git リポジトリで管理してください。

## 3　ビルドと SIM 実行

ビルドだけ行う場合、どちらの機種もオプションなしで実機用、`--sim` で SIM 用を作ります。S1 は `s1 project build myapp`（ARMv7、Android API 19）と `s1 project build myapp --sim`、Microduck は `duck project build myduck`（aarch64、LWRCL の Zenoh。`app_myduck`）と `duck project build myduck --sim`（`simapp_myduck`）です。ビルドだけでは実機への転送や起動は行いません。

編集後すぐ試すには、次のコマンドでビルドから SIM 実行までまとめて行えます。

| 機種 | ビルドと実行 | 結果の確認 |
|---|---|---|
| Microduck | `duck sim myduck` | 端末の最後に表示される MCAP の保存先。記録の `/sim/microduck/cmd_mouth` に 0.5 が並ぶ |
| S1 | `s1 sim myapp` | 端末の最後に `"success": true`、`counts` の `"/sim/user/hello"`（10 秒でおよそ 180 件）と、`SIM OK` に続く report.json の場所 |

映像やグラフも見るときは `--live` を付けます。例は `s1 sim myapp --live` です。KDE の **Run in SIM** でも保存済みのソースをビルドし、Lichtblick を開きます。過去の記録は **MCAP Navigator** で再生できます。

- Microduck の記録は `workspace/microduck/results/recordings/robotd-sil-日時/` にあります。アプリごとに `simapp_プロジェクト名` という実行ファイルを作ります。
- S1 の記録は `workspace/s1/results/sessions/myapp/sim-日時/recording/` にあります。ひとつ上の `report.json` の `counts` でトピック別の件数を確認できます。

## 4　機体の中でアプリを動かす

**S1**　新規の通常・推論アプリは SIM と同じソースを ARMv7、Android API 19 向けにビルドします。登録済みの S1 に Wi-Fi で接続し、`s1 project deploy myapp` で常駐登録します。初回は自動で起動し、停止済みなら `s1 project start myapp` で再開できます。PC を切断しても動作を続けます。停止するときは Wi-Fi に再接続して `s1 project stop myapp` を実行します。

機体内と Wi-Fi 上で Zenoh ピアを探索できます。PC では `s1 topic list -t` を使います。計測値は機体の `s1_telemetry` から直接受信します。[機体の選択と複数アプリの起動手順](RoboMaster-S1/02-project.md) を参照してください。

**Microduck**　SIM と同じソースを aarch64 向けにビルドし、Wi-Fi 経由で機体に配ります。`duck project deploy myduck user@robot-host` は、機体に duck_bridge がなければ入れてから、アプリを duck_bridge と一緒に常駐登録して起動します。停止は `duck project stop myduck user@robot-host`、再開は `duck project start myduck user@robot-host`、削除は `duck project remove myduck user@robot-host` です。手順は [Microduck の 06](Microduck/06-deploy.md) にあります。

## 困ったとき

- 「… はすでにあります。別の名前を指定してください」が出たら、`project list` で名前を確認し、別の名前にするか手順 2 から再開します。io.yaml から作ったプロジェクトは、どちらの機種も、作成済みの名前で `project new` を実行しても止まらず、自分のコードを残して自動生成の部分だけを作り直します。Microduck の以前の形式の CMake アプリ（`以前の形式` と表示されるもの）は作り直せないので、別の名前で作ります。
- `s1 train`、`duck train`、`duck sim` などに、ない名前を渡すと「… というプロジェクトはありません。… project list で名前を確認してください」と表示して止まります。学習や SIM は始まりません。
- アプリで `project build` などが「CMakeLists.txt は古いひな形」や「今の duck-app のひな形ではありません」と警告したら、`s1 project migrate myapp` または `duck project migrate myduck` で更新します。自分で書き足した行は残り、元のファイルは `CMakeLists.txt.bak` に残ります。先に変更点だけを見るには `--dry-run` を付けます。詳しくは [S1 の 02](RoboMaster-S1/02-project.md) の「SDK を更新したあとの CMakeLists.txt」と [Microduck の 05 の 4 章](Microduck/05-sil.md) を参照してください。
- 同じ名前の `s1 train` や、同じアプリの `s1 project build --sim` がすでに動いているときは、エラーにならず「終わるまで待ちます」と表示して順番を待ちます。`duck train` も 1 回に 1 つずつ動き、別の学習が終わるまで待ちます。待たずにやめるには Ctrl+C を押します。
- Ctrl+C で止めると、どちらの機種も「中断しました」の 1 行を表示し、終了コード 130 で終わります。学習や SIM のコンテナも止まります。`s1 sim` と `duck sim` は、そこまでの記録（MCAP）の場所も表示します。
- 「Docker デーモンに接続できません（…）」は Docker そのものに接続できないときの表示です。Docker が動いているか（`systemctl status docker`）と `DOCKER_HOST` を確かめます。「学習イメージ … がありません。先に duck stock setup を実行してください」はイメージがないときの表示で、表示どおりに作ります。
- `train.py` や `model.py` の誤りで学習が止まったときは、自分のコードの Traceback のあとに「train.py の N 行目（自分のコード）でエラーになりました: …」と表示されます。その行を直して、もう一度 `s1 train 名前` または `duck train 名前` を実行します。
- Microduck の `USER@HOST` を付けるコマンド（`duck project deploy`、`duck live`、`duck record` など）で機体に SSH で接続できないときは、ビルドの前に約 5 秒で「USER@HOST に SSH で接続できません（ssh のエラー）。… duck setup USER@HOST で接続を確かめてください」と表示し、終了コード 255 で止まります。`duck setup user@robot-host` で接続を確かめてください。
- S1 の SIM は ROS 2 を導入済みの開発コンテナ内で実行するのが簡単です。
- SIM が使用中なら、先に起動した端末で Ctrl+C を押して記録の完了を待ちます。ビルドが失敗した場合は最初のエラーとファイル名を確認し、修正して手順 3 を再実行します。

学習や推論は [機種別ガイド](README.md) と [信号の選択](signals.md) に進んでください。S1 も Microduck も、C++ アプリは `io.yaml` で信号を選びます。
