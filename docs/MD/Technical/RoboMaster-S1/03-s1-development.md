# 03　S1 の開発環境と実機への配布

SIM は標準で ROS Namespace `/sim` を使います。`io.yaml` には実機と共通の `/odom` などを指定し、SIM の通信用 CLI や MCAP では `/sim/odom` を参照します。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## s1 コマンドリファレンス

表の引数は、ブラウザで開いた KDE のターミナルで、先頭に `s1` を付けて実行します（例: `s1 wifi-status`）。「ホスト」と書いた操作だけは、PC 本体の端末でリポジトリ直下を開き、`export PATH="$PWD/sdk:$PATH"` でコマンドを有効にします。基本操作は `s1 help`、詳細な操作は `s1 help --all`、個別の引数は `s1 project new --help` などで表示できます。実装は [s1](../../../../sdk/s1) にあります。

`[ ]` で囲んだ部分は省略できます。ID は登録済みの機体シリアル番号、SERIAL は ADB の端末番号、RUN は実験名、NAME は登録名を表します。保存先は、特に断りがなければ、KDE では `/robo-dev-env/dev-env/artifacts/`、ホストでは `dev-env/artifacts/` からの相対パスで書いています。どちらのパスも同じファイルを指します。

通常の開発で USB を使うのは `setup` と `restore` です。登録後の `project` 操作と `bench` は Wi-Fi を使います。PC 内の `--sim` 操作には機体との接続が不要です。[転送先とプロセスの構成](12-s1-deployment.md) も参照してください。

### 初回登録と接続の確認

| s1 に続ける引数 | 処理と確認点 |
|---|---|
| `usb auto` または `usb /dev/bus/usb/BBB/DDD` | ホストの USB デバイスを s1-adb コンテナに割り当てます。auto は対象が 1 台の場合に使います。 |
| `devices` | ADB のデバイス一覧を表示します。L1860 が device になっていれば正常です。 |
| `setup` | USB と Wi-Fi の両方をつないだまま実行します。バックアップを検証してから機体の起動設定を変更し、Launcher を導入します。これにより純正カメラと画像認識が止まります。最後に Wi-Fi 接続と CPU 設定を検査します。 |
| `list [--usb]`、`id` | 登録一覧と選択中の機体を表示します。`s1 list --usb` で登録済みの 1 台から機体シリアル番号を取得して更新します。 |
| `select ID` | 登録済みの機体を選択します。選択はワークスペースに保存されます。`S1_ID` が設定済みならそちらが優先されます。 |
| `info [ID]` | 登録情報と機体の接続先、PC から見える ROS 2 グラフを照会します。 |
| `shell [ID]` | Wi-Fi 診断コンソール。`id`、`uptime`、`ps`、`df`、`installed`、`status NAME`、`logs NAME`、`check NAME` に対応し、`exit` で終了します。Android の root シェルは保守用の `shell --usb` でのみ開けます。 |
| `reboot [ID]`、`poweroff [ID]` | Wi-Fi で登録機体の再起動または Android のシャットダウンを要求します。 |
| `wifi-status [ID] [--watch --seconds N]` | Launcher に TLS で接続します。TLS paired と CPU の表示が出たら USB を抜き、もう一度実行して同じ表示を確かめます。watch を付けると N 秒間監視します。 |

機体ごとの鍵とアドレス、USB 作業のたびに取るバックアップは `s1-pair/ID/` に残ります。ただし、登録情報が PC にあっても、機体の電源が切れていれば通信はできません。なお、接続を確かめるだけならカメラや車輪は動きません。

### 自作プロジェクトの作成と実行

PC の VS Code から Dev Containers で desktop に接続し、統合ターミナルで操作します。プロジェクトは作成と同時に PC 側へ登録され、以後は `s1 project build myapp` のように操作の後に名前を指定します。作成しただけでは機体に何も書き込みません。編集と実行の例は [第 2 章](../../User/RoboMaster-S1/02-project.md) にあります。

| s1 に続ける引数 | 処理と出力 |
|---|---|
| `project new NAME` | 機体用の C++ アプリのひな形（io.yaml、CMakeLists.txt、README.md）を作ります。CMake の実行ターゲットは s1_app です。 |
| `project generate NAME` | io.yaml からコードを生成します。アプリでは node.hpp、app.hpp、main.cpp、signals.cmake を生成します。再生成するときは node.hpp と app.hpp の同名の USER CODE 区画を残します。学習用では model.py（PyTorch のモデル）と train.py を作ります。 |
| `project new NAME --training [--example goal]` | 学習用のひな形（io.yaml、training.json、README.md）を作ります。`--example goal` を付けると、モデルと報酬のサンプルも入ります。engine、seed、physics_generations は training.json で設定します。 |
| `project new NAME --from TRAINING` | 学習結果の model.onnx を onnx2c で C のコードに変換し、学習時の PyTorch と出力が一致するかを確かめてから、それを組み込んだ C++ app を生成します。学習が要らない場合は project new NAME を使います。 |
| `project list` | 組み込みの smooth-01、学習用、実行用をまとめて表示します。 |
| `project list --app`、`project info NAME` | 実行用の一覧と詳細を表示します。 |
| `project list --training`、`project info NAME` | 学習用の一覧と詳細を表示します。 |
| `project build NAME --sim` | アプリを PC 用にコンパイルします。出力は `s1-sim/NAME/host/s1_app` です。 |
| `project deploy NAME [--sim]` | ビルドして常駐登録。初回は起動と次回の自動起動を有効にします。 |
| `project build NAME` | Android API 19 ARMv7 用にコンパイルします。 |
| `project start / stop / restart NAME [--sim]` | 登録済みプロセスを起動、停止、再起動します。 |
| `project enable / disable NAME [--sim] [--now]` | 次回起動の設定を変更。now 指定時は現在のプロセスにも反映します。 |
| `project installed [--sim]`、`project status NAME [--sim]` | 登録一覧と個別の稼働状態を照会します。 |
| `project check NAME [--sim]` | 配布時の SHA-256 と配置先のファイルを照合します。 |
| `project logs NAME [-n N] [--sim]` | アプリのログを末尾から N 行表示します。既定は 100 行です。 |
| `project remove NAME [--sim]` | 対象を停止し、登録と実行ファイルを削除します。 |
| `train NAME [--engine mujoco] [--seed 43]` | 指定した学習用プロジェクトで学習を始めます。Isaac を使う場合は `--engine isaac` を付けます。seed は乱数の初期値です。結果は `workspace/s1/results/training/NAME/` に保存されます。 |
| `project export NAME APPNAME` | `project new APPNAME --from NAME` と同じです。以降の build、deploy、start は APPNAME に対して実行します。 |

### 組み込みの往復サンプル

往復サンプル `smooth-01` は PC で学習し、C++ を実行先ごとにビルドします。以下の RUN はパッケージ名です。通常の C++ アプリと推論アプリも `sim` と `bench` で一度だけ実行できます。

| s1 に続ける引数 | 処理と出力 |
|---|---|
| `train RUN` | MuJoCo で速度モデルを学習し、`workspace/s1/results/training/RUN/model.json` に保存します。同じ名前の有効な結果があれば再利用します。 |
| `sim RUN [--live]` | 仮想機体を往復させます。live を付けると KDE の Lichtblick が開きます。 |
| `bench RUN --raised [--live]` | **実機の車輪が回ります。** 四輪を浮かせ機体を固定します。Wi-Fi で一時配置し、機体内で実行。Wi-Fi で観測し、終了時に一時コピーを撤去します。 |

記録先は `workspace/s1/results/training/RUN/` で、試験ごとのフォルダに report.json と recording が残ります。実機の往復試験で求めるのは、四輪の角度変化から計算した前後方向の仮想距離です。床の上を実際に動いた量は測れません。

[起動スクリプト](../../../../sdk/tools/s1-policy) は実験の準備を担当します。往復の速度を計算するのは各環境で動く C++ アプリです。実機では、PC は機体に Zenoh で接続し、計測値を MCAP に記録します。表示には読み取り専用の Foxglove ブリッジを使います。

### 映像、ROS 2、診断

| s1 に続ける引数 | 処理 |
|---|---|
| `lichtblick prepare`、`lichtblick view` | prepare は表示用の URDF とメッセージを s1-lichtblick に準備し、view は表示画面を開きます。 |
| `lichtblick real [ID] --seconds N` | 実機のセンサーを N 秒間観測します。車輪への走行指令は送りません。記録先は s1-real-日時-番号です。 |
| `lichtblick sim`、`lichtblick record`、`lichtblick test` | 順に、SIM の表示、記録のみ、接続試験です。sim と real では、`--no-record` で記録を、`--no-view` で画面の起動を省けます。 |
| `ros2 build`、`ros2 sim` | build は colcon でビルドし、sim はシミュレーション用の ROS 2 ドライバーを起動します。ビルド先は KDE では s1-ros2-container-jazzy、ホストでは s1-ros2-jazzy です。 |
| `ros2 router`、`ros2 topic list`、`ros2 ros2 ARGS` | 順に、Zenoh ルーターの起動、トピック一覧の表示、ROS 2 CLI の呼び出しです。ROS 2 の既定ドメインを使います。 |
| `ros2 samples`、`ros2 check-samples`、`ros2 smoke` | 順に、サンプルの生成、その検査、起動試験です。サンプルの生成は、書き込みのできるホスト側で実行します。 |
| `speaker [ID] play FILE`、`speaker [ID] stop` | 機体で FILE を再生し、stop で止めます。音量は `speaker [ID] volume N` で 0～80 を指定します。 |
| `policy train RUN --engine mujoco`、`policy sil RUN` | ホストで目標追従モデルを学習し、検証します。結果は workspace/s1/results/training/RUN に保存されます。機体への配布には project deploy を使います。 |

### 保守と USB ADB 経路

`s1 devices` と `s1 usb auto` は導入・復元に使う ADB の確認用です。`s1 list --usb` は登録情報を再取得する保守操作です。通常は `s1 list` で機体を選択し、`s1 project installed` で Wi-Fi のアプリ管理機能まで確認します。Wi-Fi の認証や配布に失敗しても USB に自動で切り替わりません。

保守のために `S1_APP_TRANSPORT=usb` を明示すると、配布と一時実行に USB を使います。通常の Wi-Fi 運用に戻すには、その端末で `unset S1_APP_TRANSPORT S1_BENCH_OBSERVATION` を実行します。

- FAT32 microSD の直下に空の `S1SAFE.TXT` を置くと、次回起動時に SDK の自動起動を抑止できます。機体内のファイルは復元しません。
- 純正状態に戻す場合は対象の機体だけを USB で接続し、`s1 restore` を実行します。手順は [復旧手順](04-robomaster-s1.md) を見てください。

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

記録の保存先は、端末に出る `/robo-dev-env/workspace/s1/results/recordings/s1-sim-…` です。なお、S1 MuJoCo SIM アイコンだけで起動した場合は、機体は指令を待って静止したままになります。

## 3　もう一度見る

[MCAP Navigator](https://127.0.0.1:8081/) で **Refresh → bags → workspace → s1 → results → recordings** を展開し、先ほどのフォルダの `_0.mcap` を開きます。下部の ▶ で再生し、最初に動いた時刻で一時停止してグラフを見比べます。

開けないときは、`./dev-env/scripts/run-dev urls` で実際の URL を確かめてください。それでも接続できなければ、`./dev-env/scripts/run-dev doctor` でどの項目が失敗しているかを調べます。

## 4　実機を使う場合だけ、S1 を登録する

| 作業 | PC と S1 の接続 |
|---|---|
| PC のセットアップ、シミュレーション、学習、記録の再生 | 機体への接続は不要。初回のダウンロードにはインターネットが必要 |
| 初回の機体登録 | 先に S1 を Wi-Fi に接続。PC から機体に届く状態で USB もつなぎ、登録完了まで両方を維持 |
| 常駐登録・起動・停止 | Wi-Fi。常駐アプリの起動後は PC を切断可能 |
| bench | 一時配置から撤去まで Wi-Fi を維持 |
| 映像受信・ネットワーク上のピアとの通信 | Wi-Fi |
| Launcher 更新・SDK 撤去 | 更新は USB と Wi-Fi、撤去は USB。microSD による起動抑止はどちらも不要 |

この節の操作は KDE のターミナルで行います。初めて登録するときは手順 1 から始めます。登録済みなら、USB を外した状態で手順 4 に進みます。

1. スマホで RoboMaster アプリを開き、S1 の初期設定を済ませます。ルーターモードでは機体を PC と同じ LAN に接続し、アプリに機体の電池残量が表示されることを確かめます。
2. 初回登録には、USB ADB が使える L1860（Android 4.4.4、管理者権限の USB シェル）が必要です。対象の S1 を 1 台だけ、データ通信対応の USB ケーブルで PC に接続します。下の 2 行を実行し、一覧で L1860 が `device` と表示されるのを確かめてから次へ進みます。

   ```bash
   s1 usb auto
   s1 devices
   ```

3. **ここで機体の起動設定が変わります。** 次のコマンドは、PC にバックアップを保存した後、機体に Launcher を導入します。Launcher が動いている間は純正カメラと画像認識が止まりますが、スマホとの通信サービスは動いたままです。Launcher の更新にもこのコマンドを使います。

   ```bash
   s1 setup
   ```

4. 初回は USB をつないだまま、KDE で次の 2 行を実行します。1 行目は PC に保存した機体 ID を表示し、2 行目は Wi-Fi の通信をテストします。

```bash
s1 list
s1 wifi-status
```

USB を外すのはここです。`setup` が完了し、`wifi-status` に `TLS paired` と表示されたら、PC と S1 をつなぐ USB ケーブルを抜きます。抜いた状態でもう一度 `s1 wifi-status` を実行し、同じ表示が出れば、センサーの観測は Wi-Fi だけで行えます。機体シリアル番号を控えてください。手順 6 のアプリ管理にも Wi-Fi を使います。

この表示が出ないうちは、ID が表示されていても通信の確認は終わっていません。PC と S1 の接続先、機体の電源、登録した IP アドレスを見直してください。機体が一覧に出ない場合は、登録を進めないでください。その場合も PC のデモは続けられます。純正映像に戻す場合は [導入・復旧ガイドの第 5 節](04-robomaster-s1.md) を見てください。


## 5　ROS 2 を使って PC でトピックを確認する

この節の例は、ホストの端末でリポジトリ直下から実行します。

ここからは、ホスト PC に ROS 2 Jazzy Desktop と colcon を導入済みの方に向けた内容です。KDE だけで進める場合は [05　Lichtblick による観測と記録](05-s1-lichtblick.md) へ進んでください。依存パッケージの一覧は [ROS 2 の環境構築](../../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) にあります。以下のコマンドはリポジトリ直下で実行します。SIM は PC だけで動くので、機体に接続する前に、ここでトピックの型と単位を確かめておきます。

```bash
# 端末 A
s1 ros2 build
s1 ros2 test
s1 ros2 smoke
s1 ros2 sim rviz:=false
```

```bash
# 端末 B
s1 ros2 topic list -t
s1 ros2 topic info /sim/odom --verbose
s1 ros2 topic echo /sim/odom --once
s1 ros2 topic echo /sim/sdk/watchdog --once
s1 ros2 ros2 interface show robomaster_msgs/msg/WheelSpeeds
```

| 結果 | 判断と次の操作 |
|---|---|
| /sim/odom が表示されない | 端末 A の起動ログ、ドメイン、ポート、名前空間を確認 |
| 型は見えるが受信できない | publisher 数と QoS を比較。別の robomaster_msgs が混在していないか確認 |
| watchdog が simulation | SIM に接続中。機体の通信状態とは独立 |
| /sim/odom が更新され位置が一定 | 静止中の正常な例。header.stamp と速度も確認 |

確かめ終わったら、端末 A を Ctrl+C で終了します。GUI で見たい場合は、端末 A の SIM と同時には起動せず、代わりに `s1 lichtblick sim` を使います。Live で観測しておき、後で MCAP を開いて同じ区間を比べます。

## 6　プロジェクトを機体に配布する

まず PC 上で通常アプリの通信を確認します。ここまでは実機不要です。

```bash
s1 project new myapp
```

[ユーザーガイド 02 の手順 2](../../User/RoboMaster-S1/02-project.md) に従い、`/robo-dev-env/workspace/s1/app/myapp/io.yaml` で入力の `raw` と出力の `hello` を有効にして保存します。

```bash
s1 project generate myapp
```

生成された `node.hpp` が購読と配信を担当します。`app.hpp` の `App::control()` にある `USER CODE BEGIN control` と `USER CODE END control` の間に、同じ手順の文字列を送る処理を書いて保存します。次に SIM で試してから、実機向けにビルドします。

```bash
s1 sim myapp
s1 project build myapp
```

PC と登録済みの機体を同じ Wi-Fi に接続し、一覧のシリアル番号を選択します。**初回の配布でアプリが起動します。四輪を浮かせて固定し、周囲を空けてください。**

```bash
s1 list
s1 select シリアル番号
s1 id
s1 project deploy myapp
s1 project status myapp
```

起動後に PC を切断してもプロジェクトは動作します。別名で作成したアプリを並行して起動できます。停止時は同じ機体に Wi-Fi で接続して `s1 project stop myapp` を実行します。[通信の仕組みと更新手順](04-robomaster-s1.md) も確認してください。

### 機体内と SIM の起動管理

初回 deploy で起動と自動起動を有効にします。各プロジェクトの unit.json に登録状態を保存し、実行中は PID、開始時刻と実行ファイルを照合します。起動時に有効なものを順に起動します。Android の systemd デーモンは不要です。[操作と更新手順](../../User/RoboMaster-S1/02-project.md) を参照してください。

機体内の `s1_hw` は OS から読み取った JSON を `sdk/raw` に配信します。各配信プロセスは TCP 17674～17677 で接続を受け付けます。機体内アプリは Zenoh SHM を利用できます。S1、Microduck、SIM は ROS 2 の既定ドメイン（0）を使います。`ROS_DOMAIN_ID` の設定は不要です。

## 7　学習プロジェクトから推論アプリを生成し、SIM に配置する

ホストの VS Code から Dev Containers で desktop を開き、統合ターミナルで次を実行します。ここで使うプロジェクトは、学習コードを管理する mytraining と、推論を実行する mycontroller の 2 つです。名前はどちらも自由に決められますが、先頭は英小文字、それ以降は英小文字、数字、ハイフン、下線とし、全体を 49 文字以内に収めます。既存の名前と組み込みコマンド名は避けてください。

### 7.1　学習コードと重み

```bash
s1 project new mytraining --training --example goal
s1 train mytraining
```

`/usr/local/bin/s1` は、受け取った引数を `s1` に渡します。[プロジェクト管理処理](../../../../sdk/tools/s1-project) は、`s1 project new mytraining --training` で io.yaml と README.md だけのひな形を作ります。io.yaml にモデルの入出力を書いて `s1 project generate mytraining` を実行すると、model.py と train.py ができます。上の `--example goal` は、目標点へ向かうサンプル一式を最初から入れる指定です。学習の設定は `s1 project info mytraining`、実行用のアプリは `s1 project list --app` で確認できます。

```text
/robo-dev-env/workspace/s1/
├── training/mytraining/
│   ├── project.json    種別と形式の版
│   ├── README.md       このフォルダの使い方と制約
│   ├── io.yaml         使う信号と、モデルの入出力
│   ├── training.json   学習条件
│   ├── model.py        モデル（PyTorch の torch.nn.Module）
│   └── train.py        課題、報酬、重みの探し方
└── results/training/mytraining/
    ├── model.onnx      学習済みモデル（計算と重み）。torch.onnx.export で書き出した ONNX
    ├── model.pt        同じ重みの PyTorch 形式（state_dict）
    ├── reference.npz   検査用の入力 64 組と、そのときの PyTorch の出力
    ├── manifest.json   学習条件、入出力、各ファイルの識別情報
    ├── metrics.jsonl   train.py が run.log() で記録した値
    └── io.yaml、model.py、train.py   学習時のソースの写し
```

学習は複数の車体を同時に進めます。[学習の実行部](../../../../sdk/sim/learning/s1/s1_learning.py) の `run.envs()` が、training.json の `parallel`（`--parallel N`、既定 16）台の車体を 1 つの環境として返し、入力、出力、位置を車体ごとに 1 行の配列で受け渡します。[同時実行の実装](../../../../sdk/sim/learning/s1/batch.py) はシミュレーターごとに違います。平面は numpy でまとめて計算します。MuJoCo は、S1 の 1 ステップに Python の処理が多くスレッドでは並列にならないので、CPU のコアごとの別プロセスに車体を分けます。車体は各プロセスに同じ数ずつ分けるので、性能の違うコアが混ざる CPU（Intel の P コアと E コアなど）では、遅いコアのプロセスが各ステップの終わりを決めます。プロセス間の受け渡しの時間はほぼ 0 で、時間のほとんどは各プロセスの物理計算です。Isaac は 1 つの PhysX シーンに全部の車体を置き、1 回の物理計算で進めます。計算に使う装置は training.json の `device`（`--device auto|gpu|cpu`、既定 auto）で選びます。gpu のときは、Kit と PhysX を `cuda:0` で起動し、train.py に渡す `run.torch_device` も `cuda:0` になります（ひな形とサンプルは `Model().to(run.torch_device)` でモデルを置きます）。auto は、エンジンと並列数から測って速いほうを選びます（しきい値は [設定の定義](../../../../sdk/tools/robot_config.py) の `S1_AUTO_GPU` だけにあります）。平面は 16384 台から GPU、Isaac は上限の 4096 台まで CPU のほうが速かったので CPU、MuJoCo の物理は常に CPU です。学習の実行部は、開始時に PyTorch から CUDA を使えるかを調べ、使えなければその旨を表示して cpu に切り替えます。PyTorch が CPU 版で、GPU のほうが速い並列数のときは、CUDA 版の入れ方（`S1_SIM_TORCH=cu128`）も表示します。manifest.json の `device` には、実際に使った装置を記録します。車体の位置と入出力は、どちらの装置でも毎ステップ numpy の配列に直して train.py に渡します。

学習用のシミュレーターは、車体のほかに、ジンバルと LED を持ちます。io.yaml の出力に `gimbal`（`yaw_speed`、`pitch_speed`）と `led_color`（`r`、`g`、`b`）を、入力に `joints`（`position.4`、`position.5`、`velocity.4`、`velocity.5`）を使えます。ジンバルは、指令された角速度を足していく計算で、実機の指令処理と同じ制限（合成した速さは 180 度/s まで、ヨーは ±250 度、ピッチは上 35 度から下 20 度、指令が 0.3 秒途切れると停止）をかけます。LED は最後に指令された色を覚えます。この 2 つは [学習の実行部](../../../../sdk/sim/learning/s1/s1_learning.py) の `Envs` が全部のシミュレーターに共通で計算し、train.py からは `envs.gimbal_yaw`、`envs.gimbal_pitch`、`envs.led` で読めます。ジンバルと LED を使うモデルは `run.envs()` で学習します（1 台用の `run.env()` は対応していません）。WSL2 では NVIDIA のドライバーが `libcuda.so.1` だけを提供し、PhysX が開く `libcuda.so` が無いため、[Compose の isaac サービス](../../../../dev-env/compose.yaml) の entrypoint が起動時にリンクを作ります。これが無いと PhysX は CPU に切り替わります。

作成直後にあるのは、上段のソース一式だけです。学習条件を変えるときは training.json を、学習処理を変えるときは train.py を編集します。`train` は設定を読み、MuJoCo または Isaac の学習環境に処理を渡して、下段のファイルを生成します。既定値は MuJoCo、乱数シード 43、物理シミュレーションでの追加学習 3 世代です。`--engine`、`--seed`、`--physics-generations` を付けると、指定した項目だけが今回の実行に限って変わります。

### 7.2　重みを組み込んだ C++ ソース

```bash
s1 project new mycontroller --from mytraining
s1 project info mycontroller
```

`--from` には既存の学習プロジェクト名を指定します。[生成処理](../../../../sdk/sim/learning/s1/s1_learning.py) が、学習結果の整合性を確かめ、model.onnx を [onnx2c](https://github.com/kraiskil/onnx2c) で C のソースに変換し（[変換処理](../../../../sdk/policy/onnx_c.py)）、それを PC でコンパイルして reference.npz の入力を与え、PyTorch の出力との差が 1e-4 以内であることを確かめたうえで、[io.yaml から C++ を生成する処理](../../../../sdk/policy/app_io.py) を使って推論用のソースを新しいプロジェクトに展開します。この時点ではコンパイルしません。また、元の学習結果を後から変更しても、展開済みの model.c には自動では反映されません。

```text
/robo-dev-env/workspace/s1/app/mycontroller/
├── project.json       app 型、形式の版、ターゲット名 s1_app、元の学習名
├── README.md          このフォルダの使い方と制約
├── CMakeLists.txt     ビルドするソースとリンク先
├── io.yaml            信号の選択と、モデルの入出力
├── node.hpp           rclcpp::Node を継承したクラス App。購読、配信、io.yaml の timers のタイマー
├── app.hpp            タイマーから呼ばれる関数（既定は App::control()）。ユーザーが書く処理
├── policy.hpp         受信した値 → x → model::forward() → y → 送信
├── main.cpp           App を作って rclcpp::spin()
├── signals.cmake      リンクするメッセージパッケージと、モデルのソース名（model.c）
├── model.c            onnx2c が model.onnx から生成した C のソース。計算と重み
├── model.hpp          model.c の関数を呼ぶ model::forward(x, y)
└── model.json         元の学習、入出力、model.c と model.hpp の識別情報
```

onnx2c は `dev-env/config/sources.lock` に固定した版を、初回の変換時に `dev-env/scripts/build-onnx2c` が `dev-env/artifacts/onnx2c/` へビルドします（ビルドに使う protobuf も同じ場所で静的にリンクします）。生成される model.c は C99 で、C の数学関数だけを使うので、S1（Android 4.4、ARMv7）でも追加のライブラリなしで動きます。学習と ONNX の書き出しに使う Python のパッケージは、学習用のイメージに入れてあります。MuJoCo 用（`dev-env/containers/S1Simulation.Dockerfile`）は PyTorch 2.9.1（CPU 版）と onnx 1.19.1、Isaac 用（`dev-env/containers/Isaac.Dockerfile`）は Isaac Sim 付属の PyTorch に加えて onnx と PyYAML を明示して導入し、ビルド時に import を検査します。開発用のデスクトップイメージには、`dev-env/config/simulation.requirements.txt` から onnx が入ります（`s1 project new --from` での変換と検査に使うのは numpy と C/C++ コンパイラ、onnx2c です）。

生成されるコードは rclcpp の API と C++ 標準ライブラリだけを使います。SIM と実機では同じソースを RobotSDK::lwrcl にリンクし、ROS 2 の rclcpp でもそのままビルドできます。名前空間とノード名は、起動する側が環境変数 `S1_NAMESPACE` と `S1_PROJECT_NODE` で渡すので、コードは動作環境を区別しません。動作時間の制限もコードには入っておらず、`s1 sim` と `s1 bench` は、決めた時間が過ぎたら外からアプリを止めます。

生成されるファイルは STM32CubeMX と同じ決まりで書き分けます。`// USER CODE BEGIN 区画名` から `// USER CODE END 区画名` までの間がユーザーのコードで、`s1 project generate` や、同じ名前での `s1 project new` はこの間を残し、それ以外を [io.yaml](../../User/RoboMaster-S1/02-project.md) から作り直します。区画は、app.hpp の `includes` とタイマーの関数名（既定は `control`）、node.hpp の `includes`、`init`、`members` です。タイマーは io.yaml の `timers:` に「関数名: 周期 ms」で書き、行ごとに `create_wall_timer` と App のメンバー関数を生成します。`timers:` のない io.yaml は `control: 50` として扱います。推論アプリでは、最初の行の関数の区画に `policy::step(*this);` を入れます。学習用プロジェクトでは、SDK が使うクラスと関数（model.py の `Model` と `forward`、train.py の `train` と `evaluate`）の定義と入出力の受け渡しを生成し、その中身（model.py は `layers` と `compute`）と `definitions` を区画にしています。policy.hpp、main.cpp、signals.cmake は全体が自動生成です。ビルドの前に、区画の外が io.yaml と一致するかを検査します。

学習済みモデルを使うアプリでは、node.hpp が io.yaml の `model.trigger`（既定は `model.inputs` の最初の `pose` か `odom`）の購読コールバックから、最初のタイマーの関数（`control()`）を呼びます。前回の呼び出しから「周期 − 受信間隔の半分」たっていない受信は間引くので、`control: 50` と 20 Hz の odom では受信ごとに、100 ms と 50 Hz では 5 回に 1 回呼びます。タイマーは見張りとして残り、受信が周期の 1.5 倍より遅れている間だけ `control()` を呼びます。`policy::step` の `timeout_ms` の判定はそのままなので、受信が止まれば以前と同じく 0 を送ります。`trigger: timer` は以前のタイマーだけの呼び出しを生成します。以前のひな形のアプリは `generate` の検査で以前の生成結果と比べて受け入れ、build と sim がメモを出します。`s1 project migrate` が `USER CODE` の区画を残して今のひな形にします。

MuJoCo の S1 を 1 台使い、同じ目標追従モデル（seed 43）で前 0.2 m、左 0.15 m の目標に向かう試験を各 10 回行いました。MCAP の記録時刻から、速度指令 `/sim/rl/cmd_vel` の直前に届いた `/sim/odom` が何 ms 前の値だったかを求めました。これは通信と記録の順序の影響も受けます。意図的にオドメトリを止める試験が終わり、配信を再開したあとの区間が対象です。

| モデルを呼ぶ時点 | 1 回あたりの指令数 | 各回の中央値（ms） | 各回の p95（ms） |
|---|---:|---:|---:|
| odom 受信時 | 39〜40 | 0.34〜0.67 | 0.80〜50.39 |
| タイマー | 39〜41 | 1.50〜48.58 | 5.94〜53.47 |

### 7.3　ビルドと一時実行

```bash
s1 project build mycontroller --sim
s1 sim mycontroller --live
```

1 行目では PC 用のコンパイルだけを確認できます。2 行目は単独でも使えます。ビルドと一時配置を行い、仮想機体に接続して結果を記録します。終了すると一時コピーを削除します。`/robo-dev-env/workspace/s1/results/sessions/mycontroller/sil-日時/` に残る `report.json`、`topics.json`、`recording/` を照合してください。

### 7.4　実機に配置する

実機に一時配置するときは [初回の実機試験](../../User/RoboMaster-S1/01-drive.md)、常駐登録するときは [配布と観測](../../User/RoboMaster-S1/07-deploy.md) を参照してください。実機では機体内の `odom` を購読できます。目標値など、機体が配信しない入力は別途必要です。

次は [04　S1 での C++ アプリの実行](04-robomaster-s1.md) に進みます。
