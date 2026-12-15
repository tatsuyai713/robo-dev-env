# 03　S1 の開発環境と実機への配布

SIM は標準で ROS Namespace `/sim` を使います。`io.yaml` には実機と共通の `/odom` などを指定し、SIM の通信用 CLI や MCAP では `/sim/odom` を参照します。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## s1 コマンドリファレンス

表の引数は、ブラウザで開いた KDE のターミナルで、先頭に `s1` を付けて実行します（例: `s1 wifi-status`）。「ホスト」と書いた操作だけは、PC 本体の端末でリポジトリ直下を開き、`export PATH="$PWD/sdk:$PATH"` でコマンドを有効にします。基本操作は `s1 help`、詳細な操作は `s1 help --all`、個別の引数は `s1 project new --help` などで表示できます。実装は [s1](../../../../../sdk/s1) にあります。

`[ ]` で囲んだ部分は省略できます。ID は登録済みの機体シリアル番号、SERIAL は ADB の端末番号、RUN は実験名、NAME は登録名を表します。保存先は、特に断りがなければ、KDE では `/workspace/artifacts/`、ホストでは `dev-env/artifacts/` からの相対パスで書いています。どちらのパスも同じファイルを指します。

### 初回登録と接続の確認

| s1 に続ける引数 | 処理と確認点 |
|---|---|
| `usb auto` または `usb /dev/bus/usb/BBB/DDD` | ホストの USB デバイスを s1-adb コンテナに割り当てます。auto は対象が 1 台の場合に使います。 |
| `devices` | ADB のデバイス一覧を表示します。L1860 が device になっていれば正常です。 |
| `setup` | USB と Wi-Fi の両方をつないだまま実行します。バックアップを検証してから機体の起動設定を変更し、Launcher を導入します。これにより純正カメラと画像認識が止まります。最後に Wi-Fi 接続と CPU 設定を検査します。 |
| `list [--usb]`、`id` | 登録一覧と選択中の機体を表示します。`s1 list --usb` で登録済みの 1 台から機体シリアル番号を取得して更新します。 |
| `select ID` | 登録済みの機体を選択します。選択はワークスペースに保存されます。`S1_ID` が設定済みならそちらが優先されます。 |
| `info [ID]` | 登録情報と接続状態を照会します。実機用ブリッジの稼働中は ROS 2 のドメイン、ポート、見えているノードを表示します。ID を指定しても選択は変わりません。 |
| `shell [ID]` | 登録済みの S1 を USB で 1 台接続します。ID が一致すると Android の root シェルが開きます。`exit` で終了します。 |
| `wifi-status [ID] [--watch --seconds N]` | Launcher に TLS で接続します。TLS paired と CPU の表示が出たら USB を抜き、もう一度実行して同じ表示を確かめます。watch を付けると N 秒間監視します。 |

機体ごとの鍵とアドレス、USB 作業のたびに取るバックアップは `s1-pair/ID/` に残ります。ただし、登録情報が PC にあっても、機体の電源が切れていれば通信はできません。なお、接続を確かめるだけならカメラや車輪は動きません。

### 自作プロジェクトの作成と実行

PC の VS Code から Dev Containers で desktop に接続し、統合ターミナルで操作します。プロジェクトは作成と同時に PC 側へ登録され、以後は `s1 project build myapp` のように操作の後に名前を指定します。作成しただけでは機体に何も書き込みません。編集と実行の例は [第 2 章](../../User/RoboMaster-S1/02-project.md) にあります。

| s1 に続ける引数 | 処理と出力 |
|---|---|
| `project new NAME` | 機体用の C++ アプリを作ります。入口は main.cpp、CMake の実行ターゲットは my_app です。 |
| `project new NAME --training` | 学習用に project.json、training.json、train.py、model_io.py を作ります。engine、seed、physics_generations は training.json で設定します。 |
| `project new NAME --from TRAINING` | 学習結果を検証し、その重みを組み込んだ C++ app を作ります。学習が要らない場合は project new NAME を使います。 |
| `project list` | 組み込みの smooth-01、学習用、実行用をまとめて表示します。 |
| `project list --app`、`project info NAME` | 実行用の一覧と詳細を表示します。 |
| `project list --training`、`project info NAME` | 学習用の一覧と詳細を表示します。 |
| `project build NAME --sim` | 推論アプリを PC 用にコンパイルします。出力は `s1-sim/NAME/host/s1_policy` です。 |
| `project deploy NAME --sim` | PC 内の `s1-sim/NAME/deployed/s1_policy` に実行用のコピーを置きます。 |
| `project run NAME --sim [--live]` | 配置済みの推論アプリを仮想機体につなぎ、結果を `s1-sim/NAME/sil-日時/` に記録します。live を付けると Lichtblick が開きます。 |
| `project build NAME` | app の C++ コードを実機の ARMv7 向けにコンパイルします。機体につながっていなくても実行できます。 |
| `project deploy NAME` | 実機用に再ビルドし、登録済みの機体に USB で転送します。 |
| `project run NAME` | USB 接続した機体で、転送済みのアプリを起動します。切断後も動作します。 |
| `project stop NAME` | 同じ機体に USB で接続し、指定したアプリを停止します。 |
| `train NAME [--engine mujoco] [--seed 43]` | 指定した学習用プロジェクトで学習を始めます。Isaac を使う場合は `--engine isaac` を付けます。seed は乱数の初期値です。結果は `s1-training/NAME/` に保存されます。 |
| `project export NAME APPNAME` | 学習結果から新しい機体用 C++ プロジェクトを作ります。実行ターゲットは s1_policy です。以降の build、deploy、run は APPNAME に対して実行します。 |

### 組み込みの往復サンプル

`smooth-01` は desktop コンテナで動く組み込みの Python プログラムで、01 の動作確認と 09 の往復試験で使います。RUN には往復パッケージ名（例 `smooth-01`）を指定します。

| s1 に続ける引数 | 処理と出力 |
|---|---|
| `train RUN` | MuJoCo で速度モデルを学習し、`s1-shuttle/RUN/shuttle.json` に保存します。同じ名前の有効な結果があれば再利用します。 |
| `sim RUN [--live]` | 仮想機体を往復させます。live を付けると KDE の Lichtblick が開きます。 |
| `bench RUN --raised --live` | **実機の四輪が回ります。** 四輪を浮かせて機体を固定し、周囲を空けてから実行します。映像とセンサー値は Wi-Fi で受け取ります。中断は Ctrl+C です。車輪が止まったことは目で見て確かめます。 |

記録先は `s1-shuttle/RUN/` で、試験ごとのフォルダに report.json と recording が残ります。実機の往復試験で求めるのは、四輪の角度変化から計算した前後方向の仮想距離です。床の上を実際に動いた量は測れません。

[起動スクリプト](../../../../../sdk/tools/s1-shuttle) は ROS 2 環境を読み込んでから、Python の実験プログラムを起動します。sim と bench では、専用の Zenoh ルーター、Foxglove ブリッジ、ROS 2 ドライバー、MCAP レコーダーも一緒に立ち上げます。bench ではさらに Wi-Fi ゲートウェイを起動し、ドライバーから機体へ速度を送ります。同じ機体に対して、別のゲートウェイを同時に起動しないでください。

### 映像、ROS 2、診断

| s1 に続ける引数 | 処理 |
|---|---|
| `lichtblick prepare`、`lichtblick view` | prepare は表示用の URDF とメッセージを s1-lichtblick に準備し、view は表示画面を開きます。 |
| `lichtblick real [ID] --seconds N` | 実機の映像とセンサーを N 秒間観測します。車輪への走行指令は送りません。記録先は s1-real-日時-番号です。 |
| `lichtblick sim`、`lichtblick record`、`lichtblick test` | 順に、SIM の表示、記録のみ、接続試験です。sim と real では、`--no-record` で記録を、`--no-view` で画面の起動を省けます。 |
| `ros2 build`、`ros2 sim`、`ros2 real` | build は colcon でビルドし、sim と real は ROS 2 ドライバーを起動します。ビルド先は KDE では s1-ros2-container-jazzy、ホストでは s1-ros2-jazzy です。 |
| `ros2 router`、`ros2 topic list`、`ros2 ros2 ARGS` | 順に、Zenoh ルーターの起動、トピック一覧の表示、ROS 2 CLI の呼び出しです。ドメインとポートは観測対象と同じ値を指定します。 |
| `ros2 samples`、`ros2 check-samples`、`ros2 smoke`、`ros2 video-test` | 順に、サンプルの生成、その検査、起動試験、映像再生試験です。サンプルの生成は、書き込みのできるホスト側で実行します。 |
| `wifi-gateway [ID] --ros2 --seconds N` | TLS と Zenoh の中継と ROS 2 を起動します。`--camera live` を付けると映像を連続で取得します。 |
| `gateway [ID] --sensors`、`client sensors` | gateway でセンサー中継を起動し、別の端末から client で購読します。client の led と tone を実行すると、実機が光り、音が鳴ります。 |
| `speaker [ID] play FILE`、`speaker [ID] stop` | 機体で FILE を再生し、stop で止めます。音量は `speaker [ID] volume N` で 0～80 を指定します。 |
| `policy train RUN --engine mujoco`、`policy sil RUN` | ホストで目標追従モデルを学習し、検証します。結果は s1-training/RUN に保存されます。deploy は機体への転送、real は機体での推論です。 |

### 保守と USB ADB 経路

- ホストで `pause CARD` または `restore CARD` を実行すると、FAT32 microSD の直下に S1SAFE.TXT を作ります。CARD にはカードのマウント先を指定します。このファイルがあると、setup を適用済みの機体は次回の起動時に SDK を起動しません。`restore-check CARD` はこの印があるかどうかを調べ、`resume CARD` は印を削除します。
- USB で機体を保守するときは、`restore-check --usb [SERIAL]` で状態を調べます。`pause`、`resume`、`restore` にも同じ USB 指定があり、こちらは機体側の状態を変更します。手順は [復旧手順](04-robomaster-s1.md) を見てください。

以下の手順では、まず PC 上のシミュレーター（SIM）で動かしてみます。1～3 は実機がなくても最後まで進められます。実機を初めて接続するのは 4 です。

## 1　PC をセットアップしてログインする

Ubuntu 24.04（x86_64）の PC に Docker Engine と Compose v2 を用意します。初回はネット接続が必要です。ファイル管理画面でダウンロード済みのプロジェクトを開き、`sdk` と `dev-env` が並ぶ場所の余白を右クリックして **端末で開く** を選びます。この場所を以後「リポジトリ直下」と呼びます。

初回だけ、次の行を端末に貼り付けて Enter を押します。KDE は、ブラウザで開く開発用デスクトップのことです。

```bash
./dev-env/scripts/run-dev setup
```

「KDE 用パスワード」と表示されたら、自分で決めたパスワードを入力して Enter を押し、確認のためにもう一度入力します。入力した文字は画面に出ませんが、そのまま打って構いません。このセットアップでは Isaac のイメージも一緒に作るので、エラーが出ずに入力待ちへ戻るまで待ってください。

起動するときは毎回、同じ端末で次を実行します。

```bash
./dev-env/scripts/run-dev gui
```

1. 端末に表示された KDE の URL を、同じ PC のブラウザで開きます。標準は [KDE を開く](https://127.0.0.1:6443/) です。
2. 表示されたユーザー名と、先ほど決めたパスワードでログインします。デスクトップが見えたら、ブラウザは開いたままにしておきます。
3. 画面が出ないときは、PC で `./dev-env/scripts/run-dev urls` を実行して接続先を確かめます。起動そのものに失敗した場合は、`./dev-env/scripts/run-dev doctor` でどの項目が失敗したかを調べます。

## 2　RoboMaster S1 を動かす

ブラウザ内の KDE でターミナルを開きます。同じ機種の SIM を先に起動していた場合は、Ctrl+C で終了しておきます。

```bash
s1 demo
```

KDE に Lichtblick が開きます。機体は 3 秒待ってから、毎秒 6 cm で 3 秒前進して停止します。最後に Wheels の四輪速度がゼロに戻り、Image の景色が止まれば成功です。端末には変位が約 0.18 m と表示されます。

記録の保存先は、端末に出る `/workspace/artifacts/s1-sim-…` です。なお、S1 MuJoCo SIM アイコンだけで起動した場合は、機体は指令を待って静止したままになります。

## 3　もう一度見る

[MCAP Navigator](https://127.0.0.1:8081/) で **Refresh → bags → recordings** を展開し、先ほどのフォルダの `_0.mcap` を開きます。下部の ▶ で再生し、最初に動いた時刻で一時停止してグラフを見比べます。

開けないときは、`./dev-env/scripts/run-dev urls` で実際の URL を確かめてください。それでも接続できなければ、`./dev-env/scripts/run-dev doctor` でどの項目が失敗しているかを調べます。

## 4　実機を使う場合だけ、S1 を登録する

| 作業 | PC と S1 の接続 |
|---|---|
| PC のセットアップ、シミュレーション、学習、記録の再生 | 機体への接続は不要。初回のダウンロードにはインターネットが必要 |
| 初回の機体登録 | 先に S1 を Wi-Fi に接続。PC から機体に届く状態で USB もつなぎ、登録完了まで両方を維持 |
| プロジェクトの転送・起動・停止 | 登録済みの機体を USB で接続。起動後は取り外し可能 |
| 映像受信・ネットワーク上のピアとの通信 | Wi-Fi |
| Launcher 更新・SDK 撤去 | 更新は USB と Wi-Fi、撤去は USB。microSD による起動抑止はどちらも不要 |

この節の操作は KDE のターミナルで行います。初めて登録するときは手順 1 から始めます。登録済みなら、USB を外した状態で手順 4 に進みます。

1. スマホで RoboMaster アプリを開き、S1 の初期設定を済ませます。ルーターモードでは機体を PC と同じ LAN に接続し、アプリに機体の電池残量が表示されることを確かめます。
2. 初回登録には、USB ADB が使える L1860（Android 4.4.4、管理者権限の USB シェル）が必要です。対象の S1 を 1 台だけ、データ通信対応の USB ケーブルで PC に接続します。下の 2 行を実行し、一覧で L1860 が `device` と表示されるのを確かめてから次へ進みます。

   ```bash
   s1 usb auto
   s1 devices
   ```

3. **ここで機体の起動設定が変わります。** 次のコマンドは、PC にバックアップを保存した後、機体に Launcher を導入します。Launcher が動いている間は純正カメラと画像認識が止まりますが、スマホとの通信サービスは動いたままです。このコマンドを実行するのは初回だけです。

   ```bash
   s1 setup
   ```

4. 初回は USB をつないだまま、KDE で次の 2 行を実行します。1 行目は PC に保存した機体 ID を表示し、2 行目は Wi-Fi の通信をテストします。

```bash
s1 list --usb
s1 wifi-status
```

USB を外すのはここです。`setup` が完了し、`wifi-status` に `TLS paired` と表示されたら、PC と S1 をつなぐ USB ケーブルを抜きます。抜いた状態でもう一度 `s1 wifi-status` を実行し、同じ表示が出れば、センサーの観測は Wi-Fi だけで行えます。機体シリアル番号を控えてください。手順 6 では USB を再接続します。

この表示が出ないうちは、ID が表示されていても通信の確認は終わっていません。PC と S1 の接続先、機体の電源、登録した IP アドレスを見直してください。機体が一覧に出ない場合は、登録を進めないでください。その場合も PC のデモは続けられます。純正映像に戻す場合は [導入・復旧ガイドの第 5 節](04-robomaster-s1.md) を見てください。


## 5　ROS 2 を使って PC でトピックを確認する

この節の例は、ホストの端末でリポジトリ直下から実行します。

ここからは、ホスト PC に ROS 2 Jazzy Desktop と colcon を導入済みの方に向けた内容です。KDE だけで進める場合は [05　Lichtblick による観測と記録](05-s1-lichtblick.md) へ進んでください。依存パッケージの一覧は [ROS 2 の環境構築](../../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) にあります。以下のコマンドはリポジトリ直下で実行します。SIM は PC だけで動くので、機体に接続する前に、ここでトピックの型と単位を確かめておきます。

```bash
# 端末 A
s1 ros2 build
s1 ros2 test
s1 ros2 smoke
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
s1 ros2 sim rviz:=false
```

```bash
# 端末 B
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
s1 ros2 topic list -t
s1 ros2 topic info /odom --verbose
s1 ros2 topic echo /odom --once
s1 ros2 topic echo /sdk/watchdog --once
s1 ros2 interface show robomaster_msgs/msg/WheelSpeeds
```

| 結果 | 判断と次の操作 |
|---|---|
| /odom が表示されない | 端末 A の起動ログ、ドメイン、ポート、名前空間を確認 |
| 型は見えるが受信できない | publisher 数と QoS を比較。別の robomaster_msgs が混在していないか確認 |
| watchdog が simulation | SIM に接続中。機体の通信状態とは独立 |
| /odom が更新され位置が一定 | 静止中の正常な例。header.stamp と速度も確認 |

確かめ終わったら、端末 A を Ctrl+C で終了します。GUI で見たい場合は、端末 A の SIM と同時には起動せず、代わりに `s1 lichtblick sim` を使います。Live で観測しておき、後で MCAP を開いて同じ区間を比べます。

## 6　プロジェクトを機体に配布する

まず PC 上で通常アプリの通信を確認します。ここまでは実機不要です。

```bash
s1 project new myapp
s1 sim myapp
s1 project build myapp
```

登録済みの機体を USB で 1 台だけ接続し、一覧のシリアル番号を選択します。

```bash
s1 list --usb
s1 select シリアル番号
s1 id
s1 project deploy myapp
s1 project run myapp
```

起動後に USB を外してもプロジェクトは動作します。別名で作成したアプリを並行して起動できます。停止時は同じ機体を USB で接続して `s1 project stop myapp` を実行します。[通信の仕組みと更新手順](04-robomaster-s1.md) も確認してください。

## 7　学習プロジェクトから推論アプリを生成し、SIM に配置する

ホストの VS Code から Dev Containers で desktop を開き、統合ターミナルで次を実行します。ここで使うプロジェクトは、学習コードを管理する mytraining と、推論を実行する mycontroller の 2 つです。名前はどちらも自由に決められますが、先頭は英小文字、それ以降は英小文字、数字、ハイフン、下線とし、全体を 49 文字以内に収めます。既存の名前と組み込みコマンド名は避けてください。

### 7.1　学習コードと重み

```bash
s1 project new mytraining --training
s1 train mytraining
```

`/usr/local/bin/s1` は、受け取った引数を `s1` に渡します。[プロジェクト管理処理](../../../../../sdk/tools/s1-project) は、`s1 project new mytraining --training` で学習用のファイルを作成します。学習の設定は `s1 project info mytraining`、実行用のアプリは `s1 project list --app` で確認できます。

```text
/workspace/artifacts/
├── s1-training-packages/mytraining/
│   ├── project.json    種別と起動する Python ファイル
│   ├── io.yaml         推論アプリに引き継ぐ信号の選択
│   ├── training.json   学習条件
│   ├── train.py        学習と評価の処理
│   └── model_io.py     モデル定義の入出力
└── s1-training/mytraining/
    ├── policy.npy      学習済みパラメーター
    ├── model.json      モデル構造・入出力・重みの情報
    ├── manifest.json   学習条件と結果の識別情報
    └── metrics.jsonl   世代ごとの評価値
```

作成直後にあるのは、上段のソース一式だけです。学習条件を変えるときは training.json を、学習処理を変えるときは train.py を編集します。`train` は設定を読み、MuJoCo または Isaac の学習環境に処理を渡して、下段のファイルを生成します。既定値は MuJoCo、乱数シード 43、物理シミュレーションでの追加学習 3 世代です。`--engine`、`--seed`、`--physics-generations` を付けると、指定した項目だけが今回の実行に限って変わります。

### 7.2　重みを組み込んだ C++ ソース

```bash
s1 project new mycontroller --from mytraining
s1 project info mycontroller
```

`--from` には既存の学習プロジェクト名を指定します。[生成処理](../../../../../sdk/tools/s1-export-app) が学習結果と重みの整合性を確かめたうえで、推論用のソースを新しいプロジェクトに展開します。この時点ではコンパイルしません。また、元の学習結果を後から変更しても、展開済みの weights.hpp には自動では反映されません。

```text
/workspace/artifacts/s1-projects/mycontroller/
├── project.json       app 型、推論テンプレート、ターゲット名 s1_policy
├── CMakeLists.txt     ビルドするソースとリンク先
├── io.yaml、io.hpp     ロボットの入出力定義と生成されたトピック名
├── main.cpp           SIM と実機で共通の LWRCL ノード
├── control.hpp        ユーザーが編集する制御関数
├── robot_policy.hpp   制御関数と推論 API の接続
├── policy.hpp         推論計算
├── weights.hpp        policy.npy から変換した配列
├── model.json         モデルの定義
└── model.sha256       元の重みのハッシュ
```

上に挙げたのは主要なファイルです。入力に対する処理は control.hpp の `control()` に書きます。`model.predict(state)` がモデルを評価して速度を返すので、その値を制御関数の中で調整できます。SIM と実機の両方で RobotSDK::lwrcl にリンクします。両者は [YAML から生成した入出力設定](../../User/RoboMaster-S1/02-project.md) と control.hpp を共有します。

### 7.3　コンパイル、配置、起動の境界

```bash
s1 project build mycontroller --sim
s1 project deploy mycontroller --sim
s1 project run mycontroller --sim --live
```

3 行とも必ず `--sim` を付けてください。`--sim` を省くと、deploy は実機へ転送し、run は実機のアプリを起動します。通常の `project new NAME` で作ったプロジェクトでも同じ 3 操作が使えます。その場合、標準のターゲット名は my_app、結果は app-日時/ で、/sim/sdk/raw と /sim/odom の記録と正常終了を検査します。

1. build は CMake で推論ターゲットを PC 用にコンパイルし、RobotSDK::lwrcl とリンクします。通常の app も同じバックエンドを使います。
2. deploy は、SIM が実行するファイルを配置します。ソースを修正したら build と deploy をやり直します。
3. run は、配置済みのファイルを ROS 2 の仮想機体に接続します。`--live` を付けると、KDE の Lichtblick で映像とトピックを観測できます。

```text
/workspace/artifacts/s1-sim/mycontroller/
├── host/s1_policy        コンパイラーが生成した PC 用実行ファイル
├── deployed/s1_policy    SIM 実行用のコピー
└── sil-日時/
    ├── report.json       この試験の判定と測定値
    └── recording/        ROS 2 の時系列記録
```

実行が終わったら、今回の日時に対応する report.json を開き、成功判定と、到達・位置情報途絶時の応答を照合します。機体で動かすときは、PC 用のファイルを流用せず、前述の `project build NAME`、`project deploy NAME`、`project run NAME` で ARMv7 用のビルドからやり直します。

### 7.4　機体への転送

手順 6 の `myapp` を `mycontroller` に置き換えます。新規の通常・推論アプリは同じ LWRCL の Zenoh バックエンドを使います。実機センサー・指令ブリッジには未接続です。入力の配信元と出力の購読先は、機体内または同じネットワークに接続したピアで用意してください。

次は [04　S1 での C++ アプリの実行](04-robomaster-s1.md) に進みます。
