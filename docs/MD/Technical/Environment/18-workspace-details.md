# 18　ワークスペースの設定と操作

## 機種別の開発資料

[S1 の ROS 2・3D SIM・H.264 受信（ros-jazzy-ffmpeg-image-transport）](../../../../sdk/robot/s1/ros2/README.md) ｜ [API と実機試験 PDF](../../../PDF/Technical/RoboMaster-S1/07-s1-api.pdf)

[機種別ガイドと詳細技術資料](../../README.md)

[RoboMaster S1 ｜ 初回導入・Wi-Fi Launcher・CMake アプリ開発・純正復旧](../RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../../../PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

新規の `s1 project` は LWRCL の Zenoh で機体内のプロジェクト同士を直接接続します。Wi-Fi でもピアを探索します。PC では `s1 topic list -t` で確認します。

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](../Microduck/03-robotd-internals.md)（[PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf)）を見てください。

Microduck 開発環境と SDK の技術解説は、[PDF](../../../PDF/Technical/Microduck/01-microduck-architecture.pdf) と [Markdown・図と実装へのリンク](../Microduck/01-microduck-architecture.md) の両方で読めます。

[LWRCL Native・Yocto SDK・Android の使い方](../Microduck/11-lwrcl-yocto.md)

[Microduck アプリの作成・x86_64 SIL・ARM64 実機転送・バックエンド切替](../Microduck/06-microduck-app.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../Microduck/04-robotd.md)

このリポジトリは、Linux x86_64 の上でロボットのシミュレーション、ROS 2 による可視化、MCAP の記録、強化学習、ターゲット向けのクロスコンパイルを行うための開発ワークスペースです。Ubuntu 24.04、ROS 2 Jazzy、`rmw_zenoh_cpp` を基本の構成にしています。

## システム構成と収録内容

開発の処理は Docker Compose の中で実行します。ホストのコマンドが行うのはセットアップとコンテナの起動・停止の指示で、ブラウザには KDE と Lichtblick を表示します。

| 領域 | 含まれるもの |
|---|---|
| シミュレーション | Microduck の公式モデル・ONNX ポリシー・BAM、Isaac Sim / PhysX |
| GUI と記録 | KDE / Selkies、RViz、Lichtblick / MCAP Navigator、Foxglove WebSocket、ROS 2 MCAP |
| 通信 | ROS 2 Jazzy、Zenoh、tatsuyai713 の lwrcl、MuJoCo と Isaac の関節状態の観測 |
| 学習 | Microduck の mjlab GPU PPO、Isaac Lab の直立 PPO と学習ログ |
| ビルド | Ubuntu 24.04 開発環境、Android ARM64 用クロスビルド、固定版の依存ソース取得 |

コンテナの境界、通信経路、成果物の配置は [開発システム構成](01-system.md) に書いてあります。

## Microduck

- [robotd で自作の歩行モデルを評価する](../Microduck/08-microduck-robotd-workflow.md) ｜ [PDF](../../../PDF/Technical/Microduck/08-microduck-robotd-workflow.pdf)
- [LWRCL で機体の制御系を作る](../Microduck/09-microduck-lwrcl-workflow.md) ｜ [PDF](../../../PDF/Technical/Microduck/09-microduck-lwrcl-workflow.pdf)

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](../Microduck/05-microduck-control-workflows.md)

公式のモデルとポリシーを使った SIL、lwrcl、ライブ 3D 観測、学習を始めるときは、[Microduck 開発手順](../Microduck/10-microduck.md) を入口にしてください。

実機の OS、センサー、歩行推論、サーボ制御については、[Microduck 純正実機の内部構成](../Microduck/02-microduck-internals.md) で説明しています。

## フォルダ構成

- [`sdk/`](../../../../sdk/README.md) に実機向け制御、ROS 2、ツールチェーンとシミュレーション・強化学習のソースがあります。
- [`dev-env/`](../../../../dev-env/README.md) に Web デスクトップ、Compose、コンテナ定義、セットアップと共通設定、取得済み依存、生成物があります。
- [`samples/`](../../../../samples/README.md) に S1 と Microduck の記録、画像、アプリのサンプルがあります。

## HTTPS とブラウザ

初回の `setup` では、自己署名のローカル CA と、その CA で署名したサーバー証明書を生成します。CA の秘密鍵は発行のあとで破棄し、サーバーの秘密鍵は Docker ボリュームに保持します。正常な証明書で、残りの有効期間が 7 日を超えているものは再利用します。`run-dev start` と `run-dev gui` は、公開 CA がない場合や、CA またはサーバー証明書が期限切れの場合、サーバー証明書をその CA で検証できない場合に起動を中止します。

公開 CA 証明書は、Ubuntu ホストのシステム信頼ストア、実行ユーザーの Chrome の NSS データベース、既存の Firefox プロファイル、KDE の Chrome に登録します。初回と更新のときは、ホスト側で管理者認証が必要です。これは KDE のログイン用パスワードとは別のものです。証明書を更新したときも、登録は `setup` が行います。認証を中断した場合や、ブラウザのプロファイルを追加した場合は、`dev-env` で `./scripts/trust-host-ca` を実行し、ブラウザを再起動してください。ホストに登録できているかは、`curl -fsS https://127.0.0.1:8081/api/health` で確かめられます。

`./scripts/setup-gateway --check [秒数]` は Docker ボリューム内のサーバー証明書を公開 CA で検証し、指定した秒数の経過後も有効かを確認します。既定は 0 秒です。証明書を更新するには引数なしで `./scripts/setup-gateway` を実行し、続けて `./scripts/trust-host-ca` で CA を登録します。ゲートウェイが稼働中なら、`setup-gateway` が nginx に証明書を読み直させます。

WSL と Windows では信頼ストアが別です。Windows のブラウザを使う場合は、WSL で `./scripts/trust-host-ca --windows-guide` を実行し、表示された `certutil.exe -addstore -user Root …` を Windows のユーザー端末で実行します。登録後はブラウザを再起動してください。

Linux 側の NSS 登録で `~/.local/share/pki` が root 所有と表示された場合は、`sudo chown -R "$(id -un)" "$HOME/.local/share/pki"` で所有者を戻し、通常ユーザーで `./scripts/trust-host-ca` を実行し直します。既存の NSS データベースはそのまま使えます。保存先を変更している場合は警告に表示されたパスを使ってください。

ブラウザ向けに公開している入口は、[KDE](https://127.0.0.1:6443/)、[Lichtblick](https://127.0.0.1:8080/)、[MCAP Navigator](https://127.0.0.1:8081/) です。直接接続するときは `wss://127.0.0.1:8765` を使います。TLS は gateway で終端し、内部の Compose ネットワークでは HTTP と WS を使います。GUI を起動したあと、`dev-env` で `./scripts/check-web` を実行すると、開発用 CA を使って KDE、API、2 系統の WSS 接続を検証できます。

KDE の既定ブラウザは、専用コンテナで動く Google Chrome です。Chrome の名前空間サンドボックスと seccomp は有効にしてあります。ブラウザ専用の [seccomp 設定](../../../../dev-env/config/chrome-seccomp.json) は、[Moby の既定プロファイル](https://github.com/moby/profiles/blob/main/seccomp/default.json) に、Chrome の名前空間生成と chroot の許可を追加したものです。ブラウザには Docker ソケットを渡していませんが、KDE と X11 を共有しているので、開くのは信頼できる開発用のページだけにしてください。

## クイックスタート

Linux x86_64、Docker Engine、Docker Compose v2 が必要です。

```bash
cd dev-env
./scripts/run-dev setup
./scripts/run-dev gui
```

NVIDIA に対応した Linux 環境では、初回のセットアップで [KDE 配信用の NVENC](05-simulation.md#kde-の画面配信と-nvenc) を自動で検出し、H.264 の圧縮を試験します。これは Chrome の WebGL 設定とは独立に動きます。

KDE/Selkies のベースには、tatsuyai713 の GHCR にある Ubuntu 24.04 amd64 版を使います。ローカルに取得済みであれば、それを再利用します。このベースをもとに、このプロジェクトの GUI ユーザーイメージ `robot-dev-desktop:kde` を作り、ROS 2、MuJoCo/PPO、RViz、lwrcl、Android NDK を導入します。Lichtblick と Isaac Lab のイメージも、このときに準備します。初回のビルドには、Docker のデータ領域に十分な空き容量が必要です。2 回目以降は、`./scripts/run-dev gui` だけで KDE と Lichtblick を起動できます。

[KDE デスクトップ](https://127.0.0.1:6443/) には、ホストと同じユーザー名と、初回のセットアップで入力したパスワードでログインします。KDE は英語表示で起動しますが、日本語入力は有効になっていて、`setup --language ja` を使えば表示も日本語にできます。Robot Control Center、Workspace、Projects and Results、Lichtblick は、KDE のデスクトップアイコンから開けます。

KDE の **Microduck** フォルダから **Microduck SIL** を起動します。ホストの端末から `./scripts/run-dev microduck` を実行しても、KDE のデスクトップに MuJoCo のウィンドウが開きます。

Lichtblick には、関節、シミュレーション時刻、制御出力がライブで配信されます。記録は `workspace/microduck/results/recordings/` に MCAP として保存され、[MCAP Navigator](https://127.0.0.1:8081/) の左ペインから開けます。[rclone の接続設定](07-mcap-navigator.md#rclone-経由の読み取り) を追加すれば、クラウド上の録画も選べます。WebSocket で直接接続する方法やプロットの手順は、[SIL・GUI・MCAP](05-simulation.md#lichtblick-で-sil-をライブ観測)を見てください。

### CMake で Microduck アプリを開発する

次のコマンドは、リポジトリ直下で実行します。コンパイル、テスト、実行は、コンテナの中で行います。これは以前の形式の CMake アプリの手順です。新しく作るアプリは `duck project new 名前` で作ります（[クイックスタート](../../User/quickstart.md)）。

```bash
duck new my_duck
./sdk/build my_duck --target sil
duck sil duck_node --backend robotd
./sdk/build my_duck --target stock
./sdk/build my_duck --target yocto
```

`stock` は純正 OS の robotd と接続する静的 ARM64 版で、`yocto` は GHCR 版 Zenoh＋lwrcl の独自構成向けです。この先の手順は、[実機への deploy、check、run とドライバー変更](../Microduck/06-microduck-app.md)を見てください。単体の C++ や歩行ポリシー用のビルド手順は、[SDK](../../../../sdk/README.md) にあります。

### Robot Control Center

KDE の **Robot Control Center** は用途別に分かれています。**Development** でガイド、SDK、サンプル、成果物を開きます。**Microduck** と **RoboMaster S1** から機種別に SIM を起動できます。**Test and Replay** では SDK の単体テスト、Lichtblick、MCAP Navigator を利用できます。コンテナの保存・統合・停止と USB の設定はデスクトップの **Container Tools** にあります。

一覧に出るのはこのプロジェクトの Compose サービスだけで、状態とリソース使用量を 3 秒ごとに更新します。行を選ぶと、直近 100 行のログが表示されます。**Start** はビルド済みのサービスを起動し、**Shell** は選択したコンテナのターミナルを開きます。KDE と gateway の停止と再起動は、ホストから行ってください。

ヘッドレス環境だけを用意する場合は、初回に `./scripts/run-dev setup --headless` を、起動するときに `./scripts/run-dev start` を実行します。これで ROS 2、Zenoh、Foxglove、Lichtblick が起動します。開発シェルに入るには `./scripts/run-dev shell`、稼働状況を見るには `./scripts/run-dev status`、停止するには `./scripts/run-dev stop` を使います。SIL を実行するときは、次のコマンドを使います。

```bash
./scripts/run-dev start
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ./scripts/run-microduck /robo-dev-env/workspace/microduck/results/recordings/microduck-demo --steps 300
```

| 作業 | 手順 |
|---|---|
| 記録の再生とストレージの設定 | [MCAP Navigator で記録を見る](07-mcap-navigator.md) |
| SIL、ROS 2、MCAP、GUI | [シミュレーションと記録](05-simulation.md) |
| MuJoCo PPO、Isaac Sim / Isaac Lab、学習 MCAP | [強化学習](06-learning.md) |
| Android ARM64 | [クロスコンパイル](04-cross.md) |
| tatsuyai713 の既存プロジェクト、OSS、設計との対応 | [依存と構成](02-components.md) |

`./scripts/workspace` は、初回の実行時に UID/GID を設定した `.env` を作ります。ポートや ROS ドメインを変えたいときは、このファイルを編集します。VS Code の Dev Containers を使う場合は、GUI のセットアップを済ませたあとで **Reopen in Container** が使えます。`.devcontainer/devcontainer.json` の `initializeCommand` は、ホスト側の `dev-env/scripts/workspace` で起動設定を解決し、router、desktop、foxglove、lichtblick が起動するまで待ちます。稼働中の Desktop は再利用します。VS Code ではリポジトリ直下の `robo-dev-env/` を開きます。接続後もリポジトリ全体が `/robo-dev-env` で開きます。`dev-env/` は別途 `/robo-dev-env/dev-env` にマウントされます。[WSL での手順](../../../../dev-env/VSCode-WSL.md) を参照してください。

作業を保存して `./scripts/run-dev stop` を実行すると、開発・観測サービスに加え、robotd セッション、S1 の観測・KDE セッション、Compose の一時実行コンテナ（Isaac、学習など）も停止します。S1 の KDE セッションでは記録を先に終了します。`artifacts/` はホストに残ります。

Microduck の SIL は公式のモデルとポリシーを使います。
