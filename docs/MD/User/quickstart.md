# 初めての C++ アプリを SIM で試す

実機や学習済みモデルを使わずに、受信したデータをきっかけにメッセージを送るアプリを作ります。S1 は文字列、Microduck は口の開き具合を記録します。機種を一つ選び、最後まで同じ列をたどってください。

[開発環境を起動](../../../dev-env/README.md) した後、KDE の Robot Development Terminal または [接続済みの VS Code](../../../dev-env/VSCode-WSL.md) で実行します。コマンドは、リポジトリの最上位 `/robo-dev-env` で実行します。VS Code の統合ターミナルは最初からここにいます。KDE の Robot Development Terminal は `/robo-dev-env/dev-env` から始まるので、先に `cd /robo-dev-env` を実行します。`pwd` で `/robo-dev-env` と表示されれば準備完了です。

## 1　初回だけプロジェクトを作る

使う機種のコマンドを選びます。名前は英小文字から始めて、英小文字・数字・ハイフン・アンダースコアの合計 49 字以内です。

| 機種 | 作成 | 作成済みの一覧 |
|---|---|---|
| Microduck | `duck project new myduck` | `duck project list` |
| RoboMaster S1 | `s1 project new myapp` | `s1 project list` |

どちらも、io.yaml で信号を選んで自分のコードを書く C++ アプリ（モデルなし）を作ります。`project list` は名前と種類（`app`、`inference`、`training`）を 1 行ずつ表示します。

KDE では **Robot Control Center → Development → New C++ App** から機種と名前を選ぶと、作成したソースが Kate で開きます。既存のアプリは **Edit App** で開きます。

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
| S1 | `s1 sim myapp --seconds 20` | `SIM OK` の後に表示される report.json を開き、`counts` の `/sim/user/hello` が 1 件以上あることを確認 |

映像やグラフも見るときは `--live` を付けます。例は `s1 sim myapp --seconds 20 --live` です。KDE の **Run in SIM** でも保存済みのソースをビルドし、Lichtblick を開きます。過去の記録は **MCAP Navigator** で再生できます。

- Microduck の記録は `workspace/microduck/results/recordings/robotd-sil-日時/` にあります。アプリごとに `simapp_プロジェクト名` という実行ファイルを作ります。
- S1 の記録は `workspace/s1/results/sessions/myapp/sim-日時/recording/` にあります。ひとつ上の `report.json` の `counts` でトピック別の件数を確認できます。同じフォルダーに、アプリの出力 `app.log` と、SIM・記録・Lichtblick の中継の出力 `sim.log` も残ります。端末には、ビルドと進み具合の行、アプリのログ、結果が出ます。SIM の出力も端末に出すには `--verbose` を付けます（[S1 の 02 の「端末の表示とログファイル」](RoboMaster-S1/02-project.md#端末の表示とログファイル)）。

## 4　結果を確認して次に進む

MCAP は時刻付きの通信記録です。[S1 の再生手順](RoboMaster-S1/08-review.md) または [Microduck の再生手順](Microduck/07-review.md) で手順 3 の出力を開きます。自分の出力が見えたら、文字列か口の開き具合を変え、手順 3 を繰り返してください。プロジェクトを作り直す必要はありません。

| 困ったとき | 確認する場所 |
|---|---|
| コマンドが見つからない | ホストと開発コンテナのどちらの端末か確認する |
| 名前が重複する | `project list` で既存のプロジェクトを確認し、新規作成には未使用の名前を使う |
| 生成できない | [信号の選び方](signals.md) で字下げとトピック名を確認する |
| SIM が使用中 | 自分で起動した SIM を元の端末で Ctrl+C で終了し、記録の完了を待つ |
| SIM OK でも出力がない | 初回は起動に時間がかかります。S1 は `--seconds 30` で再実行し、`sim-日時/` の `app.log` と `sim.log` を見る。[診断画面](diagnostics.md) で入力の更新も確認する |

C++ を書く前に機体の動きをつかみたいときは、キーボードで SIM を手動操縦できます。`s1 teleop --sim --live` か `duck teleop --sim --live` を実行し、W で前進、A と D で旋回、Space で停止、Q で終了します（[S1](RoboMaster-S1/01-drive.md#6キーボードで手動操縦する)、[Microduck](Microduck/01-drive.md#6キーボードで手動操縦する)）。自分のアプリを動かしている間は使えません（同じ速度の指令を送るため）。

[次の実習　PPO で目標追従を学習する](ppo.md) ｜ [機種別の手順](README.md)
