# 03　RoboMaster S1｜開発環境と実機への配布

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

## s1 コマンドリファレンス

ブラウザで KDE のターミナルを開き、表の先頭に `s1` を付けます。例は `s1 wifi-status` です。ホストと記した操作は、PC 本体でリポジトリ直下を開き、先頭を `./sdk/s1` にします。実装は [s1](../../../../../sdk/s1) にあります。引数の一覧は `s1 help` でも確認できます。

`[ ]` 内は省略可能です。ID は Wi-Fi の機体 ID、SERIAL は ADB の端末番号、RUN は実験名、NAME は登録名です。以下の保存先は、特記がなければ KDE の `/workspace/artifacts/`、ホストの `dev-env/artifacts/` からの相対パスです。どちらも同じファイルを参照します。

### 初回登録と接続の確認

| s1 に続ける引数 | 処理と確認点 |
|---|---|
| `usb auto` または `usb /dev/bus/usb/BBB/DDD` | ホストの USB デバイスを s1-adb コンテナに割り当てます。auto は対象が 1 台の場合に使います。 |
| `devices` | ADB の一覧で L1860 が device になっているか確認します。 |
| `setup` | USB と Wi-Fi を維持します。バックアップを検証し、機体の起動設定を変更して Launcher を導入します。純正カメラと画像認識が停止します。最後に Wi-Fi 接続と CPU 設定を検査します。 |
| `list`、`id` | PC に保存した一覧と選択中の ID を表示します。複数台ある場合は `export S1_ID=機体ID` で選びます。 |
| `wifi-status [ID] [--watch --seconds N]` | Launcher に TLS で接続します。TLS paired と CPU の表示を確認したら USB を抜き、もう一度確認します。watch は N 秒間の監視です。 |

機体ごとの鍵、アドレス、USB 作業ごとのバックアップは `s1-pair/ID/` に残ります。登録情報があっても機体の電源が切れていれば通信できません。接続確認だけではカメラや車輪は動きません。

### 自作プロジェクトの作成と実行

PC の VS Code から Dev Containers で desktop に接続し、統合ターミナルで操作します。作成と同時に PC 側に登録され、名前を `s1` の次に指定できます。作成だけで機体に書き込むことはありません。[第 2 章](../../User/RoboMaster-S1/02-project.md) に編集と実行の例があります。

| s1 に続ける引数 | 処理と出力 |
|---|---|
| `project new app NAME` | 機体用の C++ アプリを作ります。入口は main.cpp、CMake の実行ターゲットは my_app です。 |
| `project new training NAME` | 学習用に project.json、training.json、train.py、model_io.py を作ります。training.json で engine、seed、physics_generations を設定します。 |
| `project new inference NAME --from TRAINING` | 学習結果を検証して重みを組み込む C++ app を作ります。学習が不要な場合は project new app を使います。 |
| `project list`、`project info NAME` | 登録済みの名前を列挙し、指定したプロジェクトの情報を確認します。 |
| `NAME build --sim` | 推論アプリを PC 用にコンパイルします。出力は `s1-sim/NAME/host/s1_policy` です。 |
| `NAME deploy --sim` | PC 内の `s1-sim/NAME/deployed/s1_policy` に実行用のコピーを配置します。 |
| `NAME run --sim [--live]` | 配置済みの推論アプリを仮想機体につなぎ、結果を `s1-sim/NAME/sil-日時/` に記録します。live は Lichtblick を開く指定です。 |
| `NAME build` | app の C++ コードを実機の ARMv7 向けにコンパイルします。機体への接続は不要です。 |
| `NAME deploy` | app を再ビルドして Wi-Fi で転送します。機体側のアプリ保存枠は 1 個で、前回の内容が置き換わります。 |
| `NAME run` | 転送済みの app を機体で起動します。動作は main.cpp の実装に依存します。 |
| `NAME train [--engine mujoco] [--seed 43]` | training の学習を開始します。Isaac を使う場合は `--engine isaac` を指定します。seed は乱数の初期値です。結果は `s1-training/NAME/` に保存します。 |
| `NAME export APPNAME` | 学習結果から新しい機体用 C++ プロジェクトを作ります。実行ターゲットは s1_policy です。以降は APPNAME で build、deploy、run を実行します。 |

### 組み込みの往復サンプル

`shuttle` は desktop コンテナで動く組み込みの Python プログラムです。01 の動作確認と 09 の往復試験で使います。RUN は試験結果をまとめる実験名です。

| s1 に続ける引数 | 処理と出力 |
|---|---|
| `shuttle train RUN` | MuJoCo で速度モデルを学習し、`s1-shuttle/RUN/shuttle.json` に保存します。同名の有効な結果は再利用します。 |
| `shuttle sim RUN [--live]` | 仮想機体で往復させます。live で KDE の Lichtblick を開きます。 |
| `shuttle bench RUN --raised --live` | **実機の四輪が回ります。** 四輪を浮かせて機体を固定し、周囲を空けてから実行します。Wi-Fi で映像とセンサー値を受け取ります。中断は Ctrl+C です。停止を目視確認します。 |

記録先は `s1-shuttle/RUN/` です。試験ごとのフォルダに report.json と recording が残ります。実機の往復試験では四輪の角度変化から前後の仮想距離を求めます。床上の移動量は測れません。

[起動スクリプト](../../../../../sdk/tools/s1-shuttle) は ROS 2 環境を読み、Python の実験プログラムを起動します。sim と bench では専用の Zenoh ルーター、Foxglove ブリッジ、ROS 2 ドライバー、MCAP レコーダーを起動します。bench では Wi-Fi ゲートウェイも起動し、ドライバーから機体へ速度を送ります。同じ機体で別のゲートウェイを同時に起動しないでください。

### 機体内で動く C++ アプリ

PROJECT は CMakeLists.txt のあるディレクトリ、TARGET は add_executable の名前です。標準テンプレートは my_app です。以下は既存のフォルダを直接指定する場合のコマンドです。登録した app と同じ機体側の保存枠を使います。

| s1 に続ける引数 | 機体への影響と保存先 |
|---|---|
| `app-new DIRECTORY` | 指定した新規フォルダに C++ テンプレートを展開します。 |
| `app-build PROJECT TARGET [-- -D...]` | NDK コンテナで ARMv7 用にビルドします。生成先は `bin/s1/users/` 以下のプロジェクト別フォルダです。 |
| `app-deploy [ID] PROJECT TARGET` | ビルド後に Wi-Fi で転送し、機体のアプリを置き換えます。PC は `s1-pair/ID/deployed.sha256` に照合用の値を保存します。 |
| `wifi-deploy [ID] BINARY` | 既存の実行ファイルを同じ保存枠に転送します。 |
| `app-run [ID] [--seconds N]` | 保存済みの実行ファイルを照合して機体で起動します。PC 側では ROS 2 とゲートウェイが起動します。動作はアプリに依存します。 |
| `launch [ID] PROJECT TARGET [--seconds N] [-- -D...]` | ビルド、転送、実行を順に行います。前のアプリは置き換わります。 |

### 映像、ROS 2、診断

| s1 に続ける引数 | 処理 |
|---|---|
| `lichtblick prepare`、`lichtblick view` | 表示用の URDF とメッセージを s1-lichtblick に準備、または表示画面を開きます。 |
| `lichtblick real [ID] --seconds N` | 実機の映像とセンサーを N 秒間観測します。車輪への走行指令は送りません。記録先は s1-real-日時-番号です。 |
| `lichtblick sim`、`lichtblick record`、`lichtblick test` | SIM の表示、記録のみ、接続試験を選びます。sim と real は `--no-record` で記録を、`--no-view` で画面の起動を省けます。 |
| `ros2 build`、`ros2 sim`、`ros2 real` | colcon で構築するか、ROS 2 ドライバーを起動します。KDE のビルド先は s1-ros2-container-jazzy、ホストは s1-ros2-jazzy です。 |
| `ros2 router`、`ros2 topic list`、`ros2 ros2 ARGS` | Zenoh ルーター起動、トピック一覧、ROS 2 CLI 呼び出しです。観測対象と同じドメインとポートを指定します。 |
| `ros2 samples`、`ros2 check-samples`、`ros2 smoke`、`ros2 video-test` | サンプル生成と検査、起動試験、映像再生試験です。サンプル生成は書き込めるホスト側から行います。 |
| `wifi-gateway [ID] --ros2 --seconds N` | TLS と Zenoh の中継と ROS 2 を起動します。`--camera live` で映像を連続取得します。 |
| `gateway [ID] --sensors`、`client sensors` | センサー中継を起動し、別端末から購読します。client の led と tone は実機の発光、発音を伴います。 |
| `speaker [ID] play FILE`、`speaker [ID] stop` | 機体で再生、停止します。音量は `speaker [ID] volume N` で 0～80 を指定します。 |
| `policy train RUN --engine mujoco`、`policy sil RUN` | ホストで目標追従モデルを学習、検証します。結果は s1-training/RUN に保存します。deploy は転送、real は機体での推論です。 |

### 保守と従来の ADB 経路

- ホストで `pause CARD` または `restore CARD` を使うと FAT32 microSD の直下に S1SAFE.TXT を作成します。CARD はカードのマウント先です。対応機体の次回起動時に SDK の起動を抑止します。`restore-check CARD` は印の確認、`resume CARD` は印の削除です。
- USB で機体を保守するときは `restore-check --usb [SERIAL]` で確認します。`pause`、`resume`、`restore` にも同じ USB 指定があり、機体側の状態を変更します。[復旧手順](04-robomaster-s1.md) を参照してください。
- 従来の ADB 用サンプルには `new DIRECTORY` と `build DIRECTORY [ABI]` を使います。`deploy SERIAL [NAME]` は転送、`check SERIAL [NAME]` は照合、`exec SERIAL NAME` は機体上で実行します。Wi-Fi アプリの保存枠とは別の経路です。
- `router PC_WIFI_IP` と `observe PC_WIFI_IP ROBOT_WIFI_IP [FRAMES]` は旧経路の PC 側プロセスです。`stop` は専用ルーター、オブザーバー、ADB コンテナを停止します。実機の車輪を停止するコマンドとしては使えません。

まず PC 上のシミュレーター（SIM）で動作を確認します。実機がなくても 1～3 を完了できます。実機の初回接続は 4 で行います。

## 1　PC をセットアップしてログインする

Ubuntu 24.04（x86_64）に Docker Engine と Compose v2 を用意します。初回はネット接続が必要です。ファイル管理画面でダウンロード済みのプロジェクトを開き、`sdk` と `dev-env` が並ぶ場所の余白を右クリックして **端末で開く** を選びます。この場所を以後「リポジトリ直下」と呼びます。

**初回のみ**　次の行を端末に貼り付けて Enter を押します。KDE はブラウザで開く開発用デスクトップです。

```bash
./dev-env/scripts/run-dev setup
```

「KDE 用パスワード」に自分で決めたパスワードを入力して Enter を押し、確認用にもう一度入力します。入力中に文字が表示されなくても正常です。Isaac のイメージも作成します。エラーが出ずに入力待ちに戻るまで待ちます。

**毎回の起動**　同じ端末で次を実行します。

```bash
./dev-env/scripts/run-dev gui
```

1. 端末に表示された KDE の URL を同じ PC のブラウザで開きます。標準は [KDE を開く](https://127.0.0.1:6443/) です。
2. 表示されたユーザー名と先ほど決めたパスワードでログインします。デスクトップが見えたらブラウザを開いたままにします。
3. 画面が出ないときは PC で `./dev-env/scripts/run-dev urls` を実行して接続先を確認します。起動に失敗したら `./dev-env/scripts/run-dev doctor` で失敗した項目を確認します。

## 2　RoboMaster S1 を動かす

ブラウザ内の KDE でターミナルを開きます。先に起動した同じ機種の SIM は Ctrl+C で終了しておきます。

```bash
s1 demo
```

KDE に Lichtblick が開きます。3 秒待機し、毎秒 6 cm で 3 秒前進して停止します。Wheels の四輪速度がゼロに戻り、Image の景色が止まることを確認します。端末に変位が約 0.18 m と表示されます。

保存先は端末に出る `/workspace/artifacts/s1-sim-…` です。S1 MuJoCo SIM アイコンだけで起動した場合は指令待ちで静止します。

## 3　もう一度見る

[MCAP Navigator](https://127.0.0.1:8081/) で **Refresh → bags → recordings** を展開し、先ほどのフォルダの `_0.mcap` を開きます。下部の ▶ で再生します。最初に動いた時刻で一時停止してグラフを見比べます。

**開けないとき**　`./dev-env/scripts/run-dev urls` で実際の URL を確認します。接続できなければ `./dev-env/scripts/run-dev doctor` で失敗した項目を調べます。

## 4　実機を使う場合だけ、S1 を登録する

| 作業 | PC と S1 の接続 |
|---|---|
| PC のセットアップ、シミュレーション、学習、記録の再生 | 機体への接続は不要。初回のダウンロードにはインターネットが必要 |
| 初回の機体登録 | 先に S1 を Wi-Fi に接続。PC から機体に届く状態で USB もつなぎ、登録完了まで両方を維持 |
| 登録後のアプリ転送・実行・映像受信 | Wi-Fi のみ。次回の電源投入時も USB は不要 |
| Launcher 更新・SDK 撤去 | 更新は USB と Wi-Fi、撤去は USB。microSD による起動抑止はどちらも不要 |

KDE のターミナルを使います。初回は手順 1 から始めます。登録済みなら USB を外した状態で手順 4 に進みます。

1. スマホで RoboMaster アプリを開き、S1 の初期設定を済ませます。ルーターモードでは PC と同じ LAN に接続し、アプリに機体の電池残量が表示されることを確認します。
2. 初回登録には USB ADB が利用できる L1860（Android 4.4.4、管理者権限の USB シェル）が必要です。対象の S1 を 1 台だけデータ通信対応の USB ケーブルで PC に接続します。下の 2 行を実行し、一覧で L1860 が `device` と表示されることを確認します。

   ```bash
   s1 usb auto
   s1 devices
   ```

3. **ここで機体の起動設定が変わります。** PC にバックアップを保存した後、機体に Launcher を導入します。Launcher の稼働中は純正カメラと画像認識が停止します。スマホとの通信サービスは維持します。初回のみ次を実行します。

   ```bash
   s1 setup
   ```

4. 初回は USB をつないだまま、KDE で次の 2 行を実行します。1 行目は PC に保存した機体 ID の確認、2 行目が Wi-Fi の通信テストです。

```bash
s1 list
s1 wifi-status
```

**ここで USB を外します。** `setup` が完了し、`wifi-status` に `TLS paired` と表示されたら、PC と S1 をつなぐ USB ケーブルを抜きます。もう一度 `s1 wifi-status` を実行し、同じ表示が出れば Wi-Fi だけで作業できます。機体 ID は控えておきます。

**表示されないとき**　ID が表示されても通信の確認は完了していません。PC と S1 の接続先、機体の電源、登録した IP アドレスを確認します。機体が一覧に出ない場合は登録を進めず、PC のデモを続けられます。純正映像に戻す場合は [導入・復旧ガイドの第 5 節](04-robomaster-s1.md) を参照してください。


## 5　ROS 2 を使って PC でトピックを確認する

以降の `./sdk/` で始まる例はホストの端末で、リポジトリ直下から実行します。

ここからはホスト PC に ROS 2 Jazzy Desktop と colcon を導入済みの方向けです。KDE だけで進める場合は [05　画面操作](05-s1-lichtblick.md) へ進みます。依存パッケージの一覧は [ROS 2 の環境構築](../../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) にあります。以下はリポジトリ直下で実行します。SIM は PC だけで動作します。機体に接続する前に、型と単位を確かめます。

```bash
# 端末 A
./sdk/s1 ros2 build
./sdk/s1 ros2 test
./sdk/s1 ros2 smoke
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 sim rviz:=false
```

```bash
# 端末 B
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic list -t
./sdk/s1 ros2 topic info /odom --verbose
./sdk/s1 ros2 topic echo /odom --once
./sdk/s1 ros2 topic echo /sdk/watchdog --once
./sdk/s1 ros2 interface show robomaster_msgs/msg/WheelSpeeds
```

| 結果 | 判断と次の操作 |
|---|---|
| /odom が表示されない | 端末 A の起動ログ、ドメイン、ポート、名前空間を確認 |
| 型は見えるが受信できない | publisher 数と QoS を比較。別の robomaster_msgs が混在していないか確認 |
| watchdog が simulation | SIM に接続中。機体の通信状態とは独立 |
| /odom が更新され位置が一定 | 静止中の正常な例。header.stamp と速度も確認 |

端末 A を Ctrl+C で終了します。GUI で確認する場合は同時起動を避け、代わりに `./sdk/s1 lichtblick sim` を使います。Live で観測し、後で MCAP を開いて同じ区間を比較します。

## 6　一般権限のアプリを配布する

手順 4 の機体登録が済んでいることを確認します。ここからは Wi-Fi を使用します。アプリ枠は 1 つです。以前のアプリを戻せるようビルド成果物を保存してください。

```bash
./sdk/s1 list
./sdk/s1 id
./sdk/s1 wifi-status
./sdk/s1 app-new my_s1_app
./sdk/s1 app-build ./my_s1_app my_app
```

list には保存済みの全機体が出ます。登録が複数なら id の前に対象の ID を S1_ID に設定します。ビルドだけでは機体は変わりません。再実行では app-new を省きます。

```bash
# 購読側と実行側の両端末に設定
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
# 実行側
./sdk/s1 launch ./my_s1_app my_app --seconds 60
# 購読側で SDK READY 表示後に実行
./sdk/s1 ros2 topic echo /user/hello --once
```

テンプレートは /sdk/raw を 3 件受け取り /user/hello を 3 件送って終了します。USER EXIT 0 と購読側の文字列を個別に確認します。購読が遅れた場合は app-run で再実行します。

| 変更内容 | 選ぶコマンド |
|---|---|
| ソースを編集した | `./sdk/s1 launch ./my_s1_app my_app` |
| ビルドと配布だけ済ませる | `./sdk/s1 app-deploy ./my_s1_app my_app` |
| 配布済みのアプリを動かす | `./sdk/s1 app-run --seconds 60` |
| 状態と映像を見る | アプリ終了後に `./sdk/s1 lichtblick real --camera 120 --seconds 40` |

## 7　学習プロジェクトから推論アプリを生成し、SIM に配置する

ホストの VS Code から Dev Containers で desktop を開き、統合ターミナルで次を実行します。ここで使うのは **学習コードを管理する mytraining** と **推論を実行する mycontroller** の 2 つです。どちらの名前も任意です。先頭は英小文字、以降は英小文字・数字・ハイフン・下線で全体を 49 文字以内にします。既存の名前と組み込みコマンド名は避けてください。

### 7.1　学習コードと重み

```bash
s1 project new training mytraining
s1 mytraining train
```

`/usr/local/bin/s1` が `/sdk/s1` に引数を渡します。[プロジェクト管理処理](../../../../../sdk/tools/s1-project) が `new` の第 1 引数 training からテンプレートを選び、第 2 引数 mytraining をフォルダ名にします。以後は `s1 mytraining` でこのフォルダの project.json を読み、type に応じて次の引数を解釈します。

```text
/workspace/artifacts/
├── s1-projects/mytraining/
│   ├── project.json    種別と起動する Python ファイル
│   ├── training.json   学習条件
│   ├── train.py        学習と評価の処理
│   └── model_io.py     モデル定義の入出力
└── s1-training/mytraining/
    ├── policy.npy      学習済みパラメーター
    ├── model.json      モデル構造・入出力・重みの情報
    ├── manifest.json   学習条件と結果の識別情報
    └── metrics.jsonl   世代ごとの評価値
```

作成直後にあるのは上段のソース一式です。学習条件を変えるときは training.json、学習処理を変えるときは train.py を編集します。`train` は設定を読み、MuJoCo または Isaac の学習環境に処理を渡して下段のファイルを生成します。既定値は MuJoCo、乱数シード 43、物理シミュレーションでの追加学習 3 世代です。`--engine`、`--seed`、`--physics-generations` は指定した項目だけを今回の実行に適用します。

### 7.2　重みを組み込んだ C++ ソース

```bash
s1 project new inference mycontroller --from mytraining
s1 project info mycontroller
```

`--from` は既存の学習プロジェクト名です。[生成処理](../../../../../sdk/tools/s1-export-app) が学習結果と重みの整合性を確認し、推論用のソースを新しいプロジェクトに展開します。ここではコンパイルは行いません。既存の学習結果を後で変更しても、展開済みの weights.hpp には自動反映されません。

```text
/workspace/artifacts/s1-projects/mycontroller/
├── project.json       app 型、推論テンプレート、ターゲット名 s1_policy
├── CMakeLists.txt     ビルドするソースとリンク先
├── main.cpp           起動・入力の受信・出力の送信
├── control.hpp        ユーザーが編集する制御関数
├── robot_policy.hpp   制御関数と推論 API の接続
├── policy.hpp         推論計算
├── weights.hpp        policy.npy から変換した配列
├── model.json         モデルの定義
└── model.sha256       元の重みのハッシュ
```

主要なファイルを示しています。入力に対する処理は control.hpp の `control()` に書きます。`model.predict(state)` がモデルを評価し、返された速度を制御関数で調整できます。機体との通信処理まで変更する場合は main.cpp を開きます。

### 7.3　コンパイル、配置、起動の境界

```bash
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

**3 行とも `--sim` を付けます。** この手順は機体のアプリ保存枠を変更しません。`--sim` を省いた deploy は実機へ転送し、run は実機のアプリを起動します。通常の `project new app` でも同じ 3 操作が使えます。標準のターゲット名は my_app、結果は app-日時/ です。通常アプリでは /sdk/raw と /odom の記録と正常終了を検査します。

1. build は CMake で推論ターゲットを PC 用にコンパイルし、Zenoh-Pico とリンクします。
2. deploy は SIM が実行するファイルを配置します。ソースを修正したら build と deploy を繰り返します。
3. run は配置済みファイルを ROS 2 の仮想機体に接続します。`--live` を付けると KDE の Lichtblick で映像とトピックを観測できます。

```text
/workspace/artifacts/s1-sim/mycontroller/
├── host/s1_policy        コンパイラーが生成した PC 用実行ファイル
├── deployed/s1_policy    SIM 実行用のコピー
└── sil-日時/
    ├── report.json       この試験の判定と測定値
    └── recording/        ROS 2 の時系列記録
```

実行後は今回の日時に対応する report.json を開き、成功判定と到達・位置情報途絶時の応答を照合します。機体で動かすときは PC 用ファイルを流用せず、前述の `NAME build`、`NAME deploy`、`NAME run` で ARMv7 用のビルドから実施します。

### 7.4　既存の policy コマンドで実験を管理する

以下は PC 本体のリポジトリ直下で、実験名 goal-01 を直接指定する方法です。上記の mycontroller の操作はここまでで完了です。下の deploy と real は実機が必要です。

```bash
./sdk/s1 policy train goal-01 --seed 43
./sdk/s1 policy sil goal-01 --live
./sdk/s1 policy deploy goal-01
./sdk/s1 policy real goal-01 --live
```

一括実行の `./sdk/s1 policy run goal-02` は SIL までです。機体のアプリ枠を更新して推論まで進める場合は新しい名前で `./sdk/s1 policy run goal-03 --wifi --live` とします。実出力試験は別操作です。

| 段階 | dev-env/artifacts/s1-training/goal-01 内の証拠 | 判断 |
|---|---|---|
| train | manifest.json、metrics.jsonl | 重みの SHA-256、世代ごとの成績 |
| sil | evaluation.json、sil.json | 128 条件で到達、接触ゼロ、位置途絶でゼロ出力 |
| deploy | deployment.json | serial 欄は選択した機体 ID。ARM バイナリのハッシュを確認 |
| real | real.json、real-日時/device.log | 実際のモデル ID、推論方式、正常終了 |
| bench | bench.json | PC 推論による短時間の回転と停止、各輪の角度差 |

### 結果を読み違えないために

評価件数と SIL の到達結果、機体内の推論方式、浮上試験での車輪角度は別々に確認します。浮上時の角度差から地上の移動距離を保証することはできません。

機体内推論と実出力は排他です。実出力の条件と停止判定は [強化学習ガイド](../../../PDF/Technical/RoboMaster-S1/09-s1-learning.pdf) を確認します。古い実験の serial 欄に USB シリアルが残っている場合は、実験記録を書き換えず、対象機を確認して再配布と real をやり直します。


次は [04　C++ アプリの導入と復旧](04-robomaster-s1.md) に進みます。
