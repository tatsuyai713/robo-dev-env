# 03　s1 コマンドリファレンス

RoboMaster S1 用 CLI `s1` の全コマンドを、目的別に一覧にした資料です。書式、主なオプションと既定値、実行場所、実機と SIM のどちらを対象にするか、実行すると何が起きるかが分かります。対象は、[ユーザーガイド](../../User/RoboMaster-S1/00-start.md) の手順を一度通した人と、保守を担当する人です。操作の順番は User の各章に書いてあり、この文書では繰り返しません。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 概要

`s1` は KDE のターミナルと VS Code の開発コンテナ（desktop）に入っており、どのディレクトリからでも実行できます。実体は [s1](../../../../sdk/s1) のシェルスクリプトで、多くのサブコマンドは [s1-project](../../../../sdk/tools/s1-project) などの Python に処理を渡します。ホストの端末で使う場合は、リポジトリ直下で `export PATH="$PWD/sdk:$PATH"` を実行してから同じコマンドを使います。実行場所の詳しい説明は [00 のコマンドの実行場所](../../User/RoboMaster-S1/00-start.md) にあります。

ヘルプは次の 3 段階で表示できます。

| コマンド | 表示する内容 |
|---|---|
| `s1 help` または `s1 --help` | 通常の開発で使うコマンド |
| `s1 help --all` | 上の一覧に、上級者向けと保守用のコマンドを加えたもの |
| `s1 COMMAND --help` | 個別のオプション（例 `s1 project new --help`、`s1 sim --help`） |

### 表の読み方

- `[ ]` は省略できる部分、`{a,b}` は a と b のどちらか 1 つを書く部分です。
- NAME はプロジェクト名、TRAINING は学習用プロジェクトの名前（学習名）、ID は登録済みの機体の ID、SERIAL は ADB の端末番号です。
- 「対象」の列は、SIM（PC 内の仮想機体）、実機（Wi-Fi）、実機（USB）、PC（機体も SIM も使わない）のどれかです。
- 実機の ID を省略すると、選択中の機体を使います（[04 の機体の識別](04-robomaster-s1.md)）。

### 名前の決まり

プロジェクト名は、英小文字で始まる 1〜49 文字の英小文字・数字・`_`・`-` です。`s1` のコマンド名（`train`、`sim` など）と、組み込みの往復サンプル `smooth-01` は使えません。`s1 build`、`s1 deploy`、`s1 play`、`s1 workflow` に渡す学習名は 45 文字までです。これらは推論アプリを `学習名-app` という名前で作るためです。

## 機体の登録と選択

| 書式 | 対象 | 何が起きるか |
|---|---|---|
| `s1 setup` | 実機（USB と Wi-Fi） | 初回登録と Launcher の更新。USB で 1 台の L1860 を確認し、機体のファイルを PC に退避してから、Launcher と鍵を置き、起動処理に Launcher の呼び出しを加えます。最後に Wi-Fi の TLS 接続、CPU 配置、`sdk/raw` と `imu` の Zenoh 受信を検査します。条件と置かれるものは [04](04-robomaster-s1.md) |
| `s1 restore` | 実機（USB） | SDK を撤去し、導入前の起動状態に戻します。`Yes` の入力で実行します。手順は [04 の純正状態への復旧](04-robomaster-s1.md) |
| `s1 list [--usb]` | PC | 登録済みの機体と、登録時の Wi-Fi IPv4 を表示します。`*` が選択中です。`--usb` は USB 接続中の 1 台からシリアル番号を読み直して登録を更新します（保守用） |
| `s1 select ID` | PC | 使う機体をワークスペースに保存します。環境変数 `S1_ID` が設定されていると拒否します |
| `s1 id` | PC | 選択中の機体の ID を表示します |
| `s1 info [ID]` | 実機（Wi-Fi） | 登録情報、PC から見える機体の ROS 2 ノード、`wifi-status` の結果を表示します。選択は変えません |
| `s1 wifi-status [ID] [--watch [--seconds N]]` | 実機（Wi-Fi） | Launcher に TLS で接続し、`TLS paired` と CPU 配置（`CPU app_probe=…`）を表示します。`--watch` は N 秒（1〜3500、既定 300）監視し、切断と再接続を表示します |

## 機体の管理

| 書式 | 対象 | 何が起きるか |
|---|---|---|
| `s1 shell [ID]` | 実機（Wi-Fi） | SDK 診断コンソール。`id`、`uptime`、`ps`、`df`、`installed`、`status NAME`、`logs NAME`、`check NAME`、`exit` だけを受け付けます。Android のシェルではありません |
| `s1 reboot [ID]`、`s1 poweroff [ID]` | 実機（Wi-Fi） | 機体の再起動、Android のシャットダウンを要求します。登録がない機体（復旧後など）には USB 接続で同じ要求を送ります |
| `s1 estop [{stop,status,reset}] [--id ID]` | 実機（Wi-Fi） | 走行許可とは別の TLS 接続（TCP 38653）でソフトウェア停止をかけます。既定は `stop`。停止中は新しい一時実行と走行許可の更新を拒否し、`reset` で解除します。`status` は状態（`LATCHED` か `CLEAR`）だけを表示します |
| `s1 speaker [ID] play FILE [--volume N]`、`s1 speaker [ID] volume N`、`s1 speaker [ID] stop` | 実機（Wi-Fi） | 音声ファイルを機体に送って再生、音量の設定（0〜80）、停止。仕様は [07](07-s1-api.md) |
| `s1 calib board [--output FILE]` | PC | 校正用の印刷板（SVG）を作ります |
| `s1 calib {start,status,save,check,on,off} [--id ID] [--size {1280x720,640x360}]` | 実機（Wi-Fi） | カメラ校正。`start` は撮影（`--headless`、`--new` で前の画像を退避）、`save` は計算と保存（`--square-mm`、`--replace`）、`check` は補正画像の出力、`on`／`off` は機体内の歪み補正の切り替えです。手順は [01 の 4.1](../../User/RoboMaster-S1/01-drive.md) |

## プロジェクトの作成とコード生成

プロジェクトは PC のワークスペースに作られ、作成しただけでは機体に何も書き込みません。io.yaml、USER CODE 区画、生成されるファイルの仕様は [ユーザーガイド 02](../../User/RoboMaster-S1/02-project.md) と [Robot SDK](../Robot-SDK.md) にあります。

| 書式 | 対象 | 何が起きるか |
|---|---|---|
| `s1 project new NAME` | PC | C++ アプリのひな形（`io.yaml`、`CMakeLists.txt`、`README.md`、`project.json`）を `workspace/s1/app/NAME/` に作ります。ビルドターゲットは `s1_app` です |
| `s1 project new NAME --training` | PC | 学習用プロジェクト（`io.yaml`、`training.json`、`README.md`）を `workspace/s1/training/NAME/` に作ります |
| `s1 project new NAME --training --example goal` | PC | 目標点に向かうサンプル（交差エントロピー法）一式を入れて作ります |
| `s1 project new NAME --training --algorithm {ppo,sac,bc} [--model {compact,wide}]`、`s1 project new NAME --training --example ppo` | PC | 目標追従の PPO、SAC、BC のサンプル（`model.py`、`task.py`、`reward.py`、`train.py` を含む）を入れて作ります。`--algorithm` を指定すると `--example ppo` と同じひな形を使います。`training.json` は engine mujoco、seed 43、parallel 32、device auto、iterations 50 です（Isaac で学習するときは `s1 train` に `--engine isaac` を付けます）。`--model` は隠れ層 compact（64）か wide（128、64）。BC は `demonstrations.npz` が必要です |
| `s1 project new NAME --training --from smooth-01` | PC | 往復サンプル `smooth-01` を複製します |
| `s1 project new NAME --from TRAINING [--io FILE]` | PC | 学習結果の `model.onnx` を C に変換し、学習時の PyTorch と出力が一致することを確かめてから推論アプリを作ります。変換の仕組みは [09](../../../../sdk/sim/learning/s1/README.md) |
| `s1 project export TRAINING NAME [--io FILE]` | PC | `s1 project new NAME --from TRAINING` と同じです |
| `s1 project node add NAME NODE` | PC | `s1 project new NAME` で作ったばかりのプロジェクトにノード（別のプログラム）を追加し、`workspace/s1/app/NAME/NODE/` に通常のアプリと同じ中身を作ります。ノードの `io.yaml` には `runtime: ipc_group: NAME` が入ります。`io.yaml` を編集済み・生成済みの 1 本のアプリには追加できません。ノード名は英小文字で始まる 16 文字以内（英小文字、数字、`_`）、プロジェクト名は 32 文字以内。`--from 学習名` を付けると、`s1 train` の学習結果を組み込んだノードになります（`io.yaml` は学習用プロジェクトのものを使い、`model.c` を生成します。`s1 project new APP --from 学習名` のノード版）。仕組みは [01 の第 5 節](01-s1-architecture.md) |
| `s1 project node list NAME` | PC | ノード、機体の登録名 `NAME-NODE`、フォルダの一覧を表示します |
| `s1 project new NAME --example {ball-follow,ball-drive} --from TRAINING` | PC | ボール追従の学習結果 `workspace/s1/results/ball-follow/TRAINING/`（`vision.json`、`plan.json`、`visual.json` と、`sdk/training/ball-follow/run TRAINING` が確認に通ったときに書く `gate.json`）から、ノード `vision`（認識）と `plan`（行動計画）を持つプロジェクトを作ります。`gate.json` がない結果、版が古い結果、確認の後でファイルが変わった結果は受け付けません。`--backend` はここでは指定せず、`s1 project build` と `deploy` の `--backend` で決めます。`ball-drive` は車輪とジンバルを動かす版で、`s1 project start NAME --supervised` で 30 秒実行します。仕組みは [15](15-ball-pair.md) |
| `s1 project generate NAME` | PC | `io.yaml` からコードを生成します。USER CODE 区画は残します。学習用では `model.py` と `train.py` を作ります |
| `s1 project migrate NAME [--dry-run] [--replace]` | PC | 指定したアプリの `CMakeLists.txt` と生成コードを今のひな形に更新します。元のファイルは `.bak` に残ります |
| `s1 project new NAME`（既存の名前） | PC | 同じ種類で作り直します。USER CODE 区画と `io.yaml` は残し、自動生成の部分だけを置き換えます |
| `s1 project list [--training] [--app]` | PC | 組み込み、学習用、アプリのプロジェクトを一覧にします |
| `s1 project info NAME` | PC | 場所、`project.json`、`io.yaml`、`training.json`、学習結果の `manifest.json` などを表示します |
| `s1 project delete NAME [--results]` | PC | プロジェクトのフォルダー、学習結果、ビルドしたプログラムとビルドの途中のファイルを、一覧を表示して `Yes` の入力で消します（`duck project delete` と同じ）。SIM に常駐登録したアプリ（ノードを持つプロジェクトでは `NAME-NODE` のどれか）がある場合は、何も消さずに中止し、先に `s1 project remove NAME --sim` を実行するよう表示します。`--results` は学習結果だけを消します |
| `s1 io` | PC | `io.yaml` で選べる信号の一覧（ひな形）を表示します |

## 学習と評価

学習と評価は PC のコンテナで動き、機体は使いません。学習の構成と出力物は [09](../../../../sdk/sim/learning/s1/README.md)、共通の解説は [強化学習](../Environment/06-learning.md) と [Isaac Lab と PPO](../Isaac-PPO.md) にあります。Isaac を使うコマンドは、NVIDIA の使用条件に同意する場合だけ先頭に `ACCEPT_EULA=Y` を付けます。

| 書式 | 対象 | 何が起きるか |
|---|---|---|
| `s1 train NAME [--engine {planar,mujoco,isaac}] [--seed N] [--physics-generations N] [--iterations N] [--parallel N] [--device {auto,cpu,gpu}]` | PC | 学習して `workspace/s1/results/training/NAME/` に保存します。同じ名前の結果があれば中止します。既定は mujoco、seed 43、physics-generations 3、parallel 16、device auto です。`--iterations` は PPO、SAC、BC 用（既定 50）。`smooth-01` 型の往復パッケージはオプションを受け付けません |
| `s1 evaluate NAME [--engine {mujoco,planar}] [--scenario {transfer,extended}] [--episodes N] [--seed N] [--json]` | PC | 保存した ONNX だけを使って目標追従を評価し、`workspace/s1/results/evaluation/NAME/` に保存します。端末には成功数と判定を日本語で要約し、`--json` で全数値を出します。既定は mujoco、transfer、64 回（PPO、SAC、BC の transfer では並列数が上限）、seed 20261214。episodes は 1〜256 です |
| `s1 workflow NAME [--algorithm {ppo,sac,bc,cem}] [--model {compact,wide}] [--engine {isaac,mujoco}] [--parallel N] [--iterations N] [--device …] [--seed N] [--until {train,evaluate,export,sim}] [--resume] [--dry-run] [--min-success R] [--teacher TEACHER] [--live] [--x X --y Y]` | PC と SIM | 目標追従の学習、評価、推論アプリ `NAME-app` の生成、C++ SIM までを順に実行します。既定は ppo、学習エンジン mujoco（`--engine isaac` は `ACCEPT_EULA=Y` が必要）、`--until sim`。`--dry-run` は実行するコマンドだけを表示します |
| `s1 demonstrate TEACHER STUDENT [--samples N] [--seed N]` | PC | 学習済みの教師 ONNX の入出力を、未学習の STUDENT の `demonstrations.npz` に保存します（BC 用。既定 4096 組） |
| `s1 experiments [--engine …] [--algorithm …] [--json] [--html FILE]` | PC | 学習結果を一覧にします。`--html` は外部通信の要らない HTML を新規ファイルに書きます |
| `s1 results [NAME] [--compare OTHER] [--compare-c] [--json]` | PC | 学習、独立評価、関連する SIM 記録を読み取って表示します |
| `s1 review NAME [--compare OTHER] [--json]` | PC | `s1 results --compare-c` と同じです。MuJoCo の観測で ONNX と生成した C の出力を比べます |
| `s1 play NAME [--engine {mujoco,isaac}] [--live] [--no-live] [--x X --y Y]` | SIM | 学習名から推論アプリ `NAME-app` を（なければ作って）SIM で実行し、MCAP に記録します。既定は mujoco、表示なし、目標 x 0.2 m、y 0.1 m |

## SIM と実機での一時実行

一時実行では、ビルドしたアプリを一時的に配置して動かし、記録したうえで撤去します。常駐登録は残りません。

| 書式 | 対象 | 何が起きるか |
|---|---|---|
| `s1 sim NAME [--engine {mujoco,isaac}] [--live] [--no-live] [--x X --y Y] [--seconds N] [--verbose]` | SIM | PC 用にビルドし、仮想機体と一緒に実行して MCAP に記録します。engine と live の既定は `s1 config` の `sim.engine`（mujoco）と `sim.live`（false）。`--x`、`--y` は推論アプリだけで使え、出発点から 5 cm より遠く 30 cm 以内（省略時 0.2、0.1）。目標の試験をしないアプリは `--seconds`（1〜3600、既定 10）で止めます。ビルド先は `dev-env/artifacts/s1-sim/NAME/host` です。アプリは SIM が `/sim/connected` に true を出してから起動します。SIM の走行許可は常に有効です。端末にはアプリの出力と結果だけを出し、SIM、記録、Lichtblick の中継の出力は実行フォルダ `workspace/s1/results/sessions/NAME/sim-日時/` の `sim.log` に書きます。失敗したときは `sim.log` の最後の 30 行を表示します。`--verbose`（環境変数 `S1_VERBOSE=1`）を付けると、これらも端末に出し、`sim.log` は作りません。アプリの出力は同じフォルダの `app.log`、結果は `report.json` で、成功すると `SIM OK` と `report.json` の場所を表示します |
| `s1 sim NAME`（ノードを持つプロジェクト） | SIM | 各ノードを `dev-env/artifacts/s1-sim/NAME-NODE/host` に別々にビルドし、SIM を 1 つだけ起動します。ノードを追加した順に ROS ノード名 `NAME_NODE` で起動し、最後のノードにだけ `S1_ONESHOT=1` を渡します（機体の `start --supervised` と同じ）。最後のノードが終わるか、`--seconds`（既定 10）が過ぎるか、どれかのノードが 0 以外の終了コードで終わると、逆の順に止めます（エラー終了したノードがあれば、`s1 sim` も失敗として終わります）。MCAP は 1 つ、ログはノードごとに `NAME-NODE.log` で、実行フォルダ `sim-日時/` に置き、終了時に画面にも表示します。`sim.log` と `--verbose` の扱いは上の行と同じです。`--x`、`--y` は使えません。仕組みは [01 の第 5 節](01-s1-architecture.md) |
| `s1 sim NAME --world ball [--ball {static,circle,line}] [--ball-at X,Y] [--ball-color COLOR]` | SIM | 床にボールを 1 個置いた世界で実行します。`--ball` は動き方（既定 static）、`--ball-at` は位置か経路の中心（出発時の車体から見て X が前、Y が左の m。既定 0.8,0）、`--ball-color` は red、green、blue、yellow、magenta、cyan か R,G,B（既定 red）。これらは `--world ball` と一緒にだけ指定できます。正解の位置は SIM だけのトピック `sim/ball` です（[06 の第 4 節](06-s1-topics.md)） |
| `s1 sim reset [--dry-run]` | SIM | SIM の常駐アプリ、SIM 用のビルド、SIM の記録を削除します。`Yes` の入力で実行します。ソース、学習結果、実機の登録と記録は残ります |
| `s1 bench NAME --raised [--live] [--no-camera]` | 実機（Wi-Fi） | **車輪が回ります。** 機体用にビルドし、Wi-Fi で一時配置して機体内で実行し、PC で観測・記録します。PC は 0.1 秒ごとに走行許可を更新し、0.4 秒以上途切れると機体は走行をやめます。終了時に一時コピーを撤去します。機体での一時名と ROS のノード名は `once_` と 16 進 24 文字（実行ごとに変わる。[s1_once.py](../../../../sdk/tools/s1_once.py)）です。`--raised` は四輪を浮かせて固定したことの確認で、省略できません。`--no-camera` は往復サンプルだけで使えます |
| `s1 verify NAME [--sim]` | 実機（Wi-Fi）または PC | 目標追従モデルの静止推論試験。速度指令は配信しません。`--sim` は PC 上で C++ の参照値試験だけを行います |
| `s1 demo` | SIM | KDE で MuJoCo の SIM を起動し、Lichtblick の表示と MCAP の記録を行うデモです。引数はありません |

## ビルドと常駐登録

`--sim` を付けると PC 内の SIM の常駐サービスが対象になり、付けないと選択中の実機が Wi-Fi で対象になります。自動起動を有効にしたアプリは、機体の起動時に起動し、PC を切断しても動き続けます。配布データの構造と機体内の展開は [12](12-s1-deployment.md) にあります。

| 書式 | 何が起きるか |
|---|---|
| `s1 project build NAME [--sim] [--backend {zenoh,native}]` | ビルドだけを行います。`--sim` なしは Android API 19、ARMv7 用、`--sim` は PC 用です。`--backend` の既定は `s1 config` の `lwrcl.backend`（zenoh）。native には io.yaml の `relay`（中継する信号名）か、グループ内だけで通信する `runtime.ipc_group` のどちらかが必要で、どちらもなければ中止します。ノードを持つプロジェクトでは全ノードを順にビルドします |
| `s1 project deploy NAME [--sim] [--backend {zenoh,native}]` | ビルドして配布し、常駐登録します。新規・更新ともに停止状態で自動起動は無効です。ノードを持つプロジェクトでは、ノードごとに 1 つの配布物を作り、`NAME-NODE` の名前で 1 件ずつ登録します |
| `s1 project start NAME --supervised [--seconds N]` | 登録済みのファイルを SHA-256 で照合し、通信を監視しながら実行します。切断・終了・Ctrl+C・`--seconds` の時間切れで実行を止め、登録は残します。`all` とは併用できません。ノードを持つプロジェクトでは、最後のノード以外を通常どおり追加順に起動し、最後のノードを監視付きで実行し、その終了後にほかのノードを逆順に停止します |
| `s1 project start NAME --supervised --sim` | SIM に常駐登録した停止中のアプリを、`S1_ONESHOT=1` で前面で実行し、終わるか、Ctrl+C、SIGTERM、SIGHUP（端末を閉じる）、`--seconds N`（1〜86400）の時間切れまで待ってから出力を表示します。共有の SIM はこのセッションの間だけ走行を許可します。`--supervised` なしで起動したアプリの車輪とジンバルの指令は、実機と同じく、ほかのセッションが許可を持っていても実行されず、`sdk/ack` に `{"applied":false,"error":"resident app: motion needs s1 project start NAME --supervised"}` が返ります（1 秒に 1 回まで。[01 の第 6 節](01-s1-architecture.md)）。ノードを持つプロジェクトの扱いは上の行と同じです |
| `s1 project installed [--sim]` | 常駐登録したアプリ、PID、自動起動を一覧にします |
| `s1 project {start,stop,restart,status,remove} NAME [--sim]` | 起動、停止、再起動、状態表示、登録と実行ファイルの削除。ノードを持つプロジェクトでは全ノードが対象で、`start`、`status` などは追加した順、`stop`、`remove`、`disable` は逆の順です。1 つだけ操作するときは登録名 `NAME-NODE` を指定します |
| `s1 project {enable,disable} NAME [--now] [--sim]` | 次回起動時の自動起動を切り替えます。`--now` は今のプロセスにも反映します |
| `s1 project check NAME [--sim]` | 配置したファイルを配布時の SHA-256 と照合します |
| `s1 project logs NAME [-n N] [--sim]` | アプリの直近の出力を表示します（1〜500 行、既定 100） |
| `s1 build TRAINING [--sim] [--backend …]`、`s1 deploy TRAINING [--sim] [--backend …]` | 学習名から推論アプリ `TRAINING-app` を（なければ作って）ビルド、配布します |
| `s1 deploy NAME`、`s1 check NAME` | `s1 project deploy NAME`、`s1 project check NAME` の短縮形です |

## 観測と ROS 2

観測の構成と記録先は [05](05-s1-lichtblick.md)、ROS 2 パッケージは [08](../../../../sdk/robot/s1/ros2/README.md) にあります。

| 書式 | 対象 | 何が起きるか |
|---|---|---|
| `s1 live [ID] [--sim]` | 実機（Wi-Fi）または SIM | 動いているアプリを Lichtblick で表示します。Ctrl+C で終了し、アプリは止めません |
| `s1 record [ID] [--sim] [--seconds N] [--live]` | 実機（Wi-Fi）または SIM | 動いているアプリを MCAP に保存します。秒数を省略すると Ctrl+C まで続けます |
| `s1 topic {list,info,echo} ARGS`、`s1 node {list,info} ARGS` | 実機（Wi-Fi） | 登録済みの機体の Zenoh ピアに直接つないで、ROS 2 CLI を実行します |
| `s1 topic {list,info,echo,hz} ARGS --sim`、`s1 node {list,info} ARGS --sim` | SIM | この PC の ROS 2 グラフ（SIM の名前空間 `/sim`）で ROS 2 CLI を実行します。SIM のトピックは `/sim/...` の名前です |
| `s1 lichtblick {prepare,sim,view,record,test} [--seconds N] [--no-view] [--no-record]`、`s1 lichtblick real [ID] …` | SIM または実機 | S1 専用の ROS 2 グラフ、読み取り専用ブリッジ、記録をまとめて起動します。詳細は [05](05-s1-lichtblick.md) |
| `s1 ros2 {build,stale,sim,router,test,smoke,samples,check-samples,topic,node,ros2} …` | SIM | PC の ROS 2 パッケージのビルド、SIM ドライバーの起動、試験、サンプル生成。詳細は [08](../../../../sdk/robot/s1/ros2/README.md) |

## 設定（s1 config）

`s1 config` は SIM と学習の既定値を `workspace/settings/s1.json` に保存します。書式は `s1 config [list | path | get KEY | set KEY VALUE | reset [KEY]]` です。保存した `train.*` は `training.json` より優先され、コマンドのオプションはさらに優先されます。

| キー | 既定値 | 値と意味 |
|---|---|---|
| `lwrcl.backend` | zenoh | 機体用アプリの通信方式。zenoh か native |
| `sim.engine` | mujoco | `s1 sim` の物理エンジン。mujoco か isaac |
| `sim.live` | false | `s1 sim` で Lichtblick を開くか |
| `sim.camera` | robot | SIM カメラのレンズ。robot は選択中の機体の校正値、pinhole は歪みなし |
| `train.engine` | mujoco | 学習エンジン。planar、mujoco、isaac |
| `train.seed` | 43 | 乱数シード（0〜4294967295） |
| `train.physics_generations` | 3 | 物理シミュレーターで学習する世代数（1〜10000） |
| `train.parallel` | 16 | 同時に進める車体の数。mujoco と isaac は 4096、planar は 1048576 まで |
| `train.device` | auto | 計算に使う装置。auto、cpu、gpu |

## 環境変数

| 変数 | 意味 |
|---|---|
| `S1_ID` | 使う機体の ID。`s1 select` の保存値より優先されます |
| `S1_IP` | TLS 接続（管理、`wifi-status`）の接続先 IPv4 を一時的に置き換えます。Zenoh の観測は登録時の `address` を使います |
| `ACCEPT_EULA=Y` | Isaac Sim の使用条件への同意。Isaac を使うコマンドの先頭に付けます |
| `S1_SIM_CAMERA` | SIM カメラの解像度とフレームレート（`WIDTHxHEIGHT@FPS`、既定 `1280x720@30`） |
| `S1_SIM_LENS` | SIM カメラのレンズ（`pinhole` で歪みなし）。その端末の起動だけに効きます |
| `S1_SIM_WORLD`、`S1_SIM_BALL`、`S1_SIM_BALL_AT`、`S1_SIM_BALL_SPAN`、`S1_SIM_BALL_SPEED`、`S1_SIM_BALL_COLOR` | SIM の世界（`arena` か `ball`）とボールの動き、位置、経路の大きさ、速さ、色。`s1 sim --world ball` などのオプションはこれらを設定します。値は [06 の第 4 節](06-s1-topics.md) |
| `S1_ROS_WS` | ROS 2 パッケージのビルド先。既定は KDE で `dev-env/artifacts/s1-ros2-container-jazzy`、ホストで `dev-env/artifacts/s1-ros2-jazzy` |
| `S1_ROS_PORT` | SIM 用 Zenoh ルーターのポート（既定 7448） |
| `S1_APP_TRANSPORT` | 保守用。`usb` にすると配布と一時実行に USB ADB を使います（既定 `wifi`）。Wi-Fi で失敗しても USB へは自動で切り替わりません |
| `S1_BENCH_OBSERVATION` | 保守用。USB 経路の一時実行での観測経路（`auto`、`wifi`、`usb`）。`usb` は `S1_APP_TRANSPORT=usb` が必要です |

保守用の変数を解除して通常の Wi-Fi 運用に戻すには、同じ端末で `unset S1_APP_TRANSPORT S1_BENCH_OBSERVATION` を実行します。

## 保存先

`workspace` は KDE とコンテナでは `/robo-dev-env/workspace/`、ホストではリポジトリ直下の `workspace/` です。`dev-env/artifacts` も同様です。

| 場所 | 中身 |
|---|---|
| `workspace/s1/app/NAME/` | C++ アプリと推論アプリのソース。ノードを持つプロジェクトでは `NAME/NODE/` ごとに 1 本のアプリ |
| `workspace/s1/results/ball-follow/TRAINING/` | ボール追従の学習結果（`visual.json`、`vision.json`、`plan.json` など）。確認（`sdk/training/ball-follow/run TRAINING`）に通ると `vision.onnx`、`plan.onnx` と `gate.json` ができます。`s1 project new NAME --example ball-follow --from TRAINING`（`ball-drive` も同じ）は、今の版の `gate.json` がある結果だけを読みます |
| `workspace/s1/training/NAME/` | 学習用プロジェクトのソース |
| `workspace/s1/results/training/NAME/` | 学習結果（`model.onnx`、`manifest.json` など）。往復サンプルでは `model.json` と試験ごとの `sim-日時/`、`bench-日時/` |
| `workspace/s1/results/sessions/NAME/` | `s1 sim`、`s1 bench`、`s1 verify` の実行ごとのフォルダ（通常アプリは `sim-日時/`、`bench-日時/`、推論アプリの SIM は `sil-日時/`、`verify-日時/`）。中に `report.json` と `recording/` |
| `workspace/s1/results/evaluation/NAME/` | `s1 evaluate` の結果（`summary.json`） |
| `workspace/s1/results/recordings/` | `s1 lichtblick`、`s1 demo`、`s1 record` の MCAP |
| `workspace/settings/s1-pair/ID/` | 機体ごとのペアリング鍵、登録時のアドレス、バックアップ、カメラ校正値（[04](04-robomaster-s1.md)） |
| `workspace/settings/s1.json` | `s1 config` の保存値 |

## 上級者・保守用コマンド

`s1 help --all` にだけ表示されるコマンドです。通常の開発では使いません。USB ADB を使うものは、対象の S1 を 1 台だけ USB で接続し、`s1 usb auto` で ADB 用コンテナに割り当ててから実行します。

### 学習と SIM の内部処理

| 書式 | 何が起きるか |
|---|---|
| `s1 policy train RUN [--pass JSON] …`、`s1 policy run RUN …` | `s1 train` が内部で呼ぶ学習処理。`--pass` は評価の合格基準（`{"min": {…}, "max": {…}}`） |
| `s1 policy build RUN`、`s1 policy sil RUN [--live] [--x X --y Y]` | 学習結果の C++ ビルドと、隔離した Zenoh ルーター上での SIL |
| `s1 policy sim-build PROJECT`、`s1 policy sim-deploy PROJECT`、`s1 policy sim-run`、`s1 policy sim-test` | `s1 project build --sim`、`s1 project deploy --sim` などが内部で呼ぶ処理 |
| `s1 ros2 router`、`s1 ros2 smoke`、`s1 ros2 samples [SCENE]`、`s1 ros2 check-samples` | SIM 用ルーターの単独起動、起動試験、同梱 MCAP の生成と検査（[08](../../../../sdk/robot/s1/ros2/README.md)） |
| `s1 ros2 stale` | PC の ROS 2 パッケージ（`s1_ros2` と `s1_onboard`）のビルドが要るかを調べる。要るときは理由（初回なら `first`、変わったソースのパス）を 1 行出して終了コード 0、要らないときは何も出さず 1。`s1 sim` が起動前にこれでビルドの要否を端末に知らせる（[cli](../../../../sdk/robot/s1/ros2/cli)） |
| `s1 lichtblick record`、`s1 lichtblick test` | 動作中の SIM の記録だけ、ブリッジの接続試験 |

### USB ADB の保守

| 書式 | 何が起きるか |
|---|---|
| `s1 usb auto`、`s1 usb /dev/bus/usb/BBB/DDD` | DJI の USB 機器（2ca3:001f）を `s1-adb` コンテナに割り当てます。`auto` は 1 台だけのときに使います |
| `s1 devices` | ADB の機器一覧。割り当て済みの USB 番号が変わっていれば付け替えます |
| `s1 connect IP:PORT`、`s1 disconnect IP:PORT` | ADB over TCP の接続と切断 |
| `s1 services SERIAL {status,recover,verify-boot}` | 純正サービスの状態表示、停止中の `dji_camera`、`dji_vision`、`dji_sw_uav` の起動、SDK 起動状態の検査。起動ファイルは変えません。使い方は [04](04-robomaster-s1.md) |
| `s1 shell --usb [ID]`、`s1 reboot --usb [ID]`、`s1 poweroff --usb [ID]` | USB で Android の root シェルを開く、電源操作をする。機体の鍵が登録と一致する場合だけ実行します |
| `s1 inventory SERIAL`、`s1 probe SERIAL` | 読み取り専用の調査。inventory はサービス、カメラ、プロセスの一覧を `dev-env/artifacts/s1-inventory-*.txt` に保存し、probe は Android API と ABI を表示します |
| `s1 firmware directory ROOT`、`s1 firmware device SERIAL [--runtime]` | 純正の映像・通信関係のファイルを、展開済みのディレクトリか機体から読み取り、`dev-env/artifacts/s1-firmware-*/` に保存します |
| `s1 hdvt-audit SERIAL`、`s1 uart --serial SERIAL [--seconds N] [--wait-stopped N]`、`s1 uart --replay FILE` | 計測経路の調査。どちらもサービスの状態を変えません |
| `s1 session SERIAL {hello,video-info,trial,activate,run,rollback,stock,status,recover} [--frames N] [--sensors] [--app {s1_node,s1_health}]` | 起動ファイルを変えずに USB で有限時間のセッションを動かす試験用の経路 |
| `s1 photo SERIAL OUTPUT.jpg` | 純正機能に静止画を 1 枚撮らせて回収します（元画像は SD カードに残ります） |
| `s1 snapshot SERIAL /dev/videoN` | V4L2 から直接撮影します。L1860 では試験中に機体が再起動した記録があるため使いません（[純正プロセスの解析](../../Research/RoboMaster-S1/stock-analysis.md)） |

## 関連

- 操作手順: [00 開発ガイド](../../User/RoboMaster-S1/00-start.md)、[01 セットアップとデモ](../../User/RoboMaster-S1/01-drive.md)、[02 アプリと学習](../../User/RoboMaster-S1/02-project.md)、[07 配布と観測](../../User/RoboMaster-S1/07-deploy.md)
- 機種共通の CLI（`robot s1 …`）: [Robot SDK](../Robot-SDK.md)
- 実装: [s1](../../../../sdk/s1)、[s1-project](../../../../sdk/tools/s1-project)、[units.py](../../../../sdk/robot/s1/wifi/units.py)、[s1_onboard.py](../../../../sdk/tools/s1_onboard.py)、[s1_session.py](../../../../sdk/tools/s1_session.py)、[robot_config.py](../../../../sdk/tools/robot_config.py)
