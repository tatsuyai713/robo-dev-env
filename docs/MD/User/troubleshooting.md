# 困ったときの索引

起きたことに近い行を探し、右の「見るところ」の節で原因と直し方を読んでください。

## 共通

| 症状 | 見るところ |
|---|---|
| `s1` や `duck` のコマンドが見つからないと言われる | [初めての C++ アプリの 4 章](quickstart.md#4結果を確認して次に進む) |
| プロジェクトを作ろうとしたら、名前が重複していると言われる | [初めての C++ アプリの 4 章](quickstart.md#4結果を確認して次に進む) |
| io.yaml からアプリを生成できない | [初めての C++ アプリの 4 章](quickstart.md#4結果を確認して次に進む) |
| SIM が使用中で始められない | [初めての C++ アプリの 4 章](quickstart.md#4結果を確認して次に進む) |
| 「SIM OK」と出たのに、自分のアプリの出力が見当たらない | [初めての C++ アプリの 4 章](quickstart.md#4結果を確認して次に進む)、[診断の見方](diagnostics.md#標準の-ros-2-コマンドで確認する) |
| KDE の URL が分からない、またはブラウザで接続できない | [開発環境の症状と確認するコマンド](../../../dev-env/README.md#症状と確認するコマンド) |
| ブラウザに証明書の警告が出る | [開発環境の症状と確認するコマンド](../../../dev-env/README.md#症状と確認するコマンド)、[HTTPS とブラウザ](../Technical/Environment/18-workspace-details.md#https-とブラウザ) |
| 証明書の期限切れで `run-dev start` や `run-dev gui` が起動しない | [開発環境の症状と確認するコマンド](../../../dev-env/README.md#症状と確認するコマンド)、[HTTPS とブラウザ](../Technical/Environment/18-workspace-details.md#https-とブラウザ) |
| KDE に機種別のフォルダやアイコンがない | [開発環境の症状と確認するコマンド](../../../dev-env/README.md#症状と確認するコマンド) |
| `run-dev doctor` で `NG` の行が出る | [診断の内容](../../../dev-env/README.md#診断の内容) |
| 初回の `run-dev setup` が、NVENC の圧縮試験に失敗してエラーで終わる | [KDE の画面配信と NVENC](../Technical/Environment/05-simulation.md#kde-の画面配信と-nvenc) |
| 診断の `watchdog` が `stale` になる | [Watchdog と接続数の読み方](diagnostics.md#watchdog-と接続数の読み方) |
| S1 のアプリの `links` が診断に出てこない | [Watchdog と接続数の読み方](diagnostics.md#watchdog-と接続数の読み方) |
| S1 と Microduck の SIM を同時に動かしたら、トピックや診断が混ざった | [2 つの機種の SIM は /sim を共有する](../Technical/Environment/05-simulation.md#2-つの機種の-sim-は-sim-を共有する)、[診断の見方](diagnostics.md#パッケージの診断を見る) |

## RoboMaster S1

| 症状 | 見るところ |
|---|---|
| 「Connect exactly one authorized USB L1860」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Expected L1860 API 19 with root USB shell」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Unknown Scratch changes. Preserved backup and left device untouched.」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Connect the S1 to Wi-Fi before pairing」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Recovery marker present or SD check failed. Launcher setup skipped.」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「復元後に再起動していないため、セットアップを中止しました。」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Stop the active S1 session before provisioning or restoring.」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Launcher did not stay running」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「Updated launcher on disk. Reboot S1 to activate this version.」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 「TLS は接続済みですが、…/sdk/raw を受信できません」と出る | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| `s1 wifi-status` が機体に接続できない | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 機体の IP アドレスが変わった | [S1 の機体の識別](../Technical/RoboMaster-S1/04-robomaster-s1.md#機体の識別) |
| スマホの純正アプリが機体につながらない | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け) |
| 純正アプリの映像や画像認識を使いたい、または SDK が応答しない | [S1 の障害の切り分け](../Technical/RoboMaster-S1/04-robomaster-s1.md#障害の切り分け)、[純正状態への復旧](../Technical/RoboMaster-S1/04-robomaster-s1.md#純正状態への復旧) |
| SDK を機体から取り除きたい | [SDK を撤去する](../Technical/RoboMaster-S1/04-robomaster-s1.md#sdk-を撤去するs1-restore) |
| `s1 list` の一覧に機体がない | [S1 の配布結果の確認と障害の切り分け](../Technical/RoboMaster-S1/12-s1-deployment.md#08配布結果の確認と障害の切り分け) |
| 機体と TLS で接続できない | [S1 の配布結果の確認と障害の切り分け](../Technical/RoboMaster-S1/12-s1-deployment.md#08配布結果の確認と障害の切り分け) |
| TLS は通るのに `APP1` が拒否される | [S1 の配布結果の確認と障害の切り分け](../Technical/RoboMaster-S1/12-s1-deployment.md#08配布結果の確認と障害の切り分け) |
| アプリを転送したあと、機体からの応答が途切れた | [S1 の配布結果の確認と障害の切り分け](../Technical/RoboMaster-S1/12-s1-deployment.md#08配布結果の確認と障害の切り分け) |
| 機体でアプリの起動に失敗する | [S1 の配布結果の確認と障害の切り分け](../Technical/RoboMaster-S1/12-s1-deployment.md#08配布結果の確認と障害の切り分け) |
| アプリは起動中なのに、出力が出てこない | [S1 の配布結果の確認と障害の切り分け](../Technical/RoboMaster-S1/12-s1-deployment.md#08配布結果の確認と障害の切り分け) |
| `s1 project check` で「Deploy it again」と出る | [S1 07 の配布したファイルとログを調べる](RoboMaster-S1/07-deploy.md#配布したファイルとログを調べる) |
| `s1 sim` が途中で止まり、`sim.log` の最後の 30 行が出た | [S1 02 の端末の表示とログファイル](RoboMaster-S1/02-project.md#端末の表示とログファイル) |
| `s1 sim` の report.json の `counts` が 0 か、項目がない | [S1 02 の実機を使わず SIM で試す](RoboMaster-S1/02-project.md#実機を使わず-sim-で試す) |
| Lichtblick の一覧に実機が出てこない | [S1 の記録と問題の切り分け](../Technical/RoboMaster-S1/05-s1-lichtblick.md#5記録と問題の切り分け) |
| Lichtblick の一覧にトピックはあるのに、値が出ない | [S1 の記録と問題の切り分け](../Technical/RoboMaster-S1/05-s1-lichtblick.md#5記録と問題の切り分け) |
| Lichtblick に SIM のトピックしか見えない | [S1 の記録と問題の切り分け](../Technical/RoboMaster-S1/05-s1-lichtblick.md#5記録と問題の切り分け) |
| ボール追従の学習結果の確認で「確認に通らなかった項目: 数 件」と出て、vision.onnx と plan.onnx が作られない | [S1 00 の確認に通らないとき](RoboMaster-S1/00-start.md#確認に通らないとき) |
| 以前の SDK の MuJoCo で学習したボール追従の結果が、確認で「止まる大きさ」の前後の速さ（±0.15 m/s 未満）に通らない | 今の SDK で、新しい学習名で学習し直す（[S1 10 の学習にかかる時間の例](RoboMaster-S1/10-ball-pair.md#学習にかかる時間の例)） |
| ボール追従の 2 ノードで、`vision seen=` か `plan seen=` の行が出ない | [S1 10 の受信できないとき](RoboMaster-S1/10-ball-pair.md#受信できないとき) |
| ボール追従の 2 ノードで、片方のノードだけが機体に登録された | [S1 10 の受信できないとき](RoboMaster-S1/10-ball-pair.md#受信できないとき) |
| 機体のカメラ画像の更新が約 8.6 Hz に落ちる | [カメラ更新が約 8.6 Hz に落ちる現象](../Technical/RoboMaster-S1/15-ball-pair.md#カメラ更新が約-86-hz-に落ちる現象) |
| S1 の学習 API で自分の課題を学習しても、成功する台数が増えない | [S1 の学習のうまくいかなかった点と直し方](../Technical/RoboMaster-S1/13-training.md#うまくいかなかった点と直し方) |

## Microduck

| 症状 | 見るところ |
|---|---|
| `ssh` で robotd のソケットを調べても `ROBOTD_OK` が出ない | [Microduck 01 の 4 章](Microduck/01-drive.md#4実機を使う場合だけmicroduck-の接続を確認する) |
| `duck status` で「robotctl: not found」と出る | [Microduck 01 の 4 章](Microduck/01-drive.md#4実機を使う場合だけmicroduck-の接続を確認する) |
| `duck train` で「mygoal というプロジェクトはありません。」のように出る | [Microduck 02 の学習する](Microduck/02-mujoco.md#学習する) |
| `duck train` で「train.py の N 行目（自分のコード）でエラーになりました」と出る | [Microduck 02 の学習する](Microduck/02-mujoco.md#学習する) |
| 「Docker デーモンに接続できません」と出る | [Microduck 02 の学習する](Microduck/02-mujoco.md#学習する) |
| 「学習イメージ robot-dev-microduck:cuda12.9 がありません。」と出る | [Microduck 02 の学習する](Microduck/02-mujoco.md#学習する) |
| 「学習結果 … がすでにあります」と出る | [Microduck 02 の学習する](Microduck/02-mujoco.md#学習する) |
| 学習中に「中断しました」と出て止まった | [Microduck 02 の学習する](Microduck/02-mujoco.md#学習する) |
| 目標の 20〜30 cm 手前で止まったまま動かない | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| その場で回れず、後ろの目標に向かえない | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| 横や後ろの近い目標の周りを回り続ける | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| `duck sim` で、遠い目標の手前で止まる | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは)、[Microduck 04 の robotd SIM で測った値](Microduck/04-application.md#robotd-sim-で測った値) |
| MuJoCo を GPU で動かすと、メモリ不足で止まる | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| surrogate を `--device gpu` にしても速くならない | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| 学習の成功率は高いのに、`duck sim` では目標に着かない | [Microduck 02 の 8 章](Microduck/02-mujoco.md#8うまくいかないときは) |
| `duck sim` が「目標の試験は不合格です」と出して終わる | [Microduck 04 の robotd SIM で測った値](Microduck/04-application.md#robotd-sim-で測った値) |
| `duck sim` で「ビルドに失敗しました: workspace/microduck/app/アプリ名/app.hpp の N 行目…」と出る | [Microduck 04 の端末に出る表示とログファイル](Microduck/04-application.md#端末に出る表示とログファイル) |
| `duck sim` で「duck sim アプリ名: 失敗しました（終了コード N）」と出る | [Microduck 04 の端末に出る表示とログファイル](Microduck/04-application.md#端末に出る表示とログファイル) |
| `duck sim` で「終わりましたが、記録（MCAP）ができませんでした」と出る | [Microduck 04 の端末に出る表示とログファイル](Microduck/04-application.md#端末に出る表示とログファイル) |
| ログファイルに「intents went stale」などの英語のメッセージがたくさん出ている | [Microduck 04 のログファイルにある英語のメッセージ](Microduck/04-application.md#ログファイルにある英語のメッセージ) |
| 機体でアプリが止まっている、またはセンサーの値が更新されない | [Microduck 06 の機体とアプリを分けて診断する](Microduck/06-deploy.md#機体とアプリを分けて診断する) |
| `duck project deploy` の途中で「self-test failed」と出て止まる | [Microduck 09 の 4 章](Microduck/09-robot.md#4うまくいかないときは) |
| `deploy` は成功したのに、目標を送っても歩かない | [Microduck 09 の 4 章](Microduck/09-robot.md#4うまくいかないときは) |
| PC から `cmd_vel` を送っても機体が反応しない | [Microduck 09 の 4 章](Microduck/09-robot.md#4うまくいかないときは) |
| `duck project logs` に何も出ない | [Microduck 09 の 4 章](Microduck/09-robot.md#4うまくいかないときは) |
| 実機で目標の手前で止まる | [Microduck 09 の 4 章](Microduck/09-robot.md#4うまくいかないときは) |
| 機体で動いているアプリを止めたい | [Microduck 09 の 4 章](Microduck/09-robot.md#4うまくいかないときは) |
| 自作の制御に切り替えるとき、robotd を止められない、またはバスを別のプロセスが使っている | [B6 機体への切替と復旧](../Technical/Microduck/09-microduck-lwrcl-workflow.md#b6-機体への切替と復旧) |

## ビルドと LWRCL

| 症状 | 見るところ |
|---|---|
| ビルドの最初に「メッセージパッケージ foo_msgs は、…のビルドで使える SDK にありません」と出る | [信号の選び方の 6 章](signals.md#6ノードの間で信号をやり取りする) |
| Yocto のイメージ作りで「kas: command not found」と出る | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| BitBake が「required tools … unavailable in PATH」で止まる | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| BitBake が起動直後に、ユーザー名前空間のエラーで止まる | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| `push-lwrcl-yocto` が「no root filesystem」や「expected exactly one SDK installer」で止まる | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| `push-lwrcl-yocto` が「is older than commit」で止まる | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| `push-lwrcl-yocto` が「is already published」で止まる | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| `docker push` が `denied` で止まる | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
| イメージの公開後の確認で、2 つの値が違う | [LWRCL のイメージのうまくいかないとき](../Technical/Environment/16-lwrcl-images.md#うまくいかないとき) |
