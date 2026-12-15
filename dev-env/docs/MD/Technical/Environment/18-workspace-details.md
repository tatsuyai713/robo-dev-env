# 18　ワークスペースの構成と開発コマンド

## 機種別の開発資料

[S1 の ROS 2・3D SIM・H.264 受信（ros-jazzy-ffmpeg-image-transport）](../../../../../sdk/robot/s1/ros2/README.md) ｜ [API と実機試験 PDF](../../../PDF/Technical/RoboMaster-S1/07-s1-api.pdf)

[機種別ガイドと詳細技術資料](../../README.md)

[RoboMaster S1 ｜ 初回導入・Wi-Fi Launcher・CMake アプリ開発・純正復旧](../RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../../../PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

S1 の C++ アプリは Zenoh-Pico で ROS 2 トピックを購読・配信します。`./sdk/s1 launch` と `./sdk/s1 app-run` は PC の ROS 2 ブリッジとルーターを自動起動します。既定は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

**robotd の通信・サーボ・IMU・Zenoh 接続**　[図解と仕様](../Microduck/03-robotd-internals.md) ｜ [PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf)

**Microduck 開発環境と SDK の技術解説**　[PDF](../../../PDF/Technical/Microduck/01-microduck-architecture.pdf) ｜ [Markdown・図と実装へのリンク](../Microduck/01-microduck-architecture.md)

[LWRCL Native・Yocto SDK・Android の使い方](../Microduck/11-lwrcl-yocto.md)

[Microduck アプリの作成・x86_64 SIL・ARM64 実機転送・バックエンド切替](../Microduck/06-microduck-app.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../Microduck/04-robotd.md)

Linux x86_64 上でロボットのシミュレーション、ROS 2 可視化、MCAP 記録、強化学習、ターゲット向けクロスコンパイルを行う開発ワークスペースです。基本構成は Ubuntu 24.04、ROS 2 Jazzy、`rmw_zenoh_cpp` です。

## システム構成と収録内容

開発処理は Docker Compose の中で実行します。ホストのコマンドはセットアップとコンテナの起動・停止を指示し、ブラウザは KDE と Lichtblick を表示します。

| 領域 | 含まれるもの |
|---|---|
| シミュレーション | Microduck の公式モデル・ONNX ポリシー・BAM、倒立振子の C++ SIL、Isaac Sim / PhysX |
| GUI と記録 | KDE / Selkies、RViz、Lichtblick / MCAP Navigator、Foxglove WebSocket、ROS 2 MCAP |
| 通信 | ROS 2 Jazzy、Zenoh、tatsuyai713 の lwrcl、MuJoCo と Isaac の関節状態の観測 |
| 学習 | SB3 の CPU PPO、Microduck の mjlab GPU PPO、Isaac Lab の直立 PPO と学習ログ |
| ビルド | Ubuntu 24.04 開発環境、Android ARM64 用クロスビルド、固定版の依存ソース取得 |

コンテナの境界、通信経路、成果物の配置は [開発システム構成](01-system.md) に記載しています。

## Microduck

- [robotd で自作の歩行モデルを評価する](../Microduck/08-microduck-robotd-workflow.md) ｜ [PDF](../../../PDF/Technical/Microduck/08-microduck-robotd-workflow.pdf)
- [LWRCL で機体の制御系を作る](../Microduck/09-microduck-lwrcl-workflow.md) ｜ [PDF](../../../PDF/Technical/Microduck/09-microduck-lwrcl-workflow.pdf)

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](../Microduck/05-microduck-control-workflows.md)

公式モデル・ポリシーを使った SIL、lwrcl、ライブ 3D 観測、学習の入口は [Microduck 開発手順](../Microduck/10-microduck.md) を参照してください。

実機の OS、センサー、歩行推論、サーボ制御については [Microduck 純正実機の内部構成](../Microduck/02-microduck-internals.md) を参照してください。

## フォルダ構成

- [`sdk/`](../../../../../sdk/README.md) に実機向け制御、ROS 2、ツールチェーンとシミュレーション・強化学習のソースがあります。
- [`dev-env/`](../../../../README.md) に Web デスクトップ、Compose、コンテナ定義、セットアップと共通設定、取得済み依存、生成物があります。
- [`samples/`](../../../../../samples/README.md) に公開 MCAP、Microduck の記録、画像、学習済みポリシーがあります。

## HTTPS とブラウザ

初回の `setup` で自己署名のローカル CA と、その CA で署名したサーバー証明書を生成します。CA の秘密鍵は発行後に破棄し、サーバー秘密鍵は Docker ボリュームに保持します。残り有効期間が 7 日を超える正常な証明書は再利用し、`gui` では発行しません。Ubuntu ホストのシステム信頼ストア、実行ユーザーの Chrome の NSS データベース、既存の Firefox プロファイル、KDE の Chrome に公開 CA 証明書を登録します。初回と更新時はホスト側で管理者認証が必要です。KDE のログイン用パスワードとは別です。ブラウザで公開する入口は [KDE](https://127.0.0.1:6443/) 、[Lichtblick](https://127.0.0.1:8080/)、[MCAP Navigator](https://127.0.0.1:8081/) です。直接接続には `wss://127.0.0.1:8765` を使用します。TLS は gateway で終端し、内部は Compose ネットワークで HTTP / WS を使用します。GUI 起動後に `dev-env` で `./scripts/check-web` を実行すると、開発用 CA を使って KDE、API、2 系統の WSS 接続を検証できます。証明書更新時も `setup` が登録します。認証を中断した場合やブラウザのプロファイルを追加した場合は `dev-env` で `./scripts/trust-host-ca` を実行し、ブラウザを再起動してください。ホストの登録確認には `curl -fsS https://127.0.0.1:8081/api/health` を使えます。

KDE の既定ブラウザは専用コンテナの Google Chrome です。Chrome の名前空間サンドボックスと seccomp を有効にしています。ブラウザ専用の [seccomp 設定](../../../../config/chrome-seccomp.json) は [Moby の既定プロファイル](https://github.com/moby/profiles/blob/main/seccomp/default.json) に Chrome の名前空間生成と chroot の許可を追加したものです。ブラウザには Docker ソケットを渡していませんが、KDE と X11 を共有するため、信頼できる開発用ページに利用を限定してください。

## クイックスタート

Linux x86_64、Docker Engine、Docker Compose v2 が必要です。

```bash
cd dev-env
./scripts/run-dev setup
./scripts/run-dev gui
```

NVIDIA 対応 Linux 環境では、初回セットアップで [KDE 配信用の NVENC](05-simulation.md#kde-の画面配信と-nvenc) を自動検出し、H.264 の圧縮をテストします。Chrome の WebGL 設定とは独立して動作します。

KDE/Selkies のベースは tatsuyai713 の GHCR にある Ubuntu 24.04 amd64 版を使用します。ローカルに取得済みなら再利用します。そのベースを使い、このプロジェクトの GUI ユーザーイメージ `robot-dev-desktop:kde` を作成します。ROS 2、MuJoCo/PPO、RViz、lwrcl、Android NDK を導入し、Lichtblick と Isaac Lab のイメージも準備します。初回ビルドには Docker のデータ領域に十分な空き容量が必要です。2 回目以降は `./scripts/run-dev gui` だけで KDE と Lichtblick を起動できます。

[KDE デスクトップ](https://127.0.0.1:6443/) にホストと同じユーザー名と、初回セットアップで入力したパスワードでログインします。KDE は英語表示で起動します。日本語入力は有効で、`setup --language ja` で表示も日本語にできます。Robot Control Center、共有フォルダー、Lichtblick、Isaac は KDE のデスクトップアイコンから開けます。[Lichtblick](https://127.0.0.1:8080/) を開き、KDE のアプリメニューから **Microduck SIL** または **MuJoCo SIL** を起動します。ホストの端末から `./scripts/run-dev sil` を実行しても、KDE のデスクトップに MuJoCo のウィンドウが開きます。

Lichtblick には関節、シミュレーション時刻、制御・報酬がライブ配信されます。記録は `artifacts/` に MCAP として保存され、[MCAP Navigator](https://127.0.0.1:8081/) の左ペインから開けます。[rclone の接続設定](07-public-mcap.md#rclone-経由の読み取り) を追加すると、クラウド上の録画も選択できます。WebSocket の直接接続やプロット手順は [SIL・GUI・MCAP](05-simulation.md#lichtblick-で-sil-をライブ観測)を参照してください。

### CMake で Microduck アプリを開発する

リポジトリのトップで実行します。コンパイル、テスト、実行はコンテナ内で行います。

```bash
./sdk/microduck new my_duck
./sdk/build my_duck --target sil
./sdk/microduck sil duck_node --backend robotd
./sdk/build my_duck --target stock
./sdk/build my_duck --target yocto
```

`stock` は純正 OS の robotd と接続する静的 ARM64 版、`yocto` は GHCR 版 Zenoh＋lwrcl の独自構成向けです。[実機への deploy、check、run とドライバー変更](../Microduck/06-microduck-app.md)を参照してください。単体 C++ や歩行ポリシー用のビルド手順は [SDK](../../../../../sdk/README.md) にあります。

### Robot Control Center

KDE の **Robot Control Center** を開くと、上段から S1 Tour、S1 MuJoCo SIM、S1 SIM + Record MCAP、S1 Live、Microduck SIL、MuJoCo SIL、Isaac Sim、Lichtblick、MCAP Navigator、Run Program を起動できます。Lichtblick は起動時に WSS に接続します。記録の再生は別ウィンドウで行えます。

一覧はこのプロジェクトの Compose サービスだけを対象に、3 秒ごとに状態とリソース使用量を更新します。行を選ぶと直近 100 行のログを表示します。**Start** はビルド済みのサービスを起動し、**Shell** は選択したコンテナの端末を開きます。KDE と gateway の停止・再起動はホストから操作してください。

ヘッドレス環境だけ用意する場合は、初回に `./scripts/run-dev setup --headless`、起動時に `./scripts/run-dev start` を実行します。ROS 2・Zenoh・Foxglove・Lichtblick が起動します。開発シェルは `./scripts/run-dev shell`、稼働状況は `./scripts/run-dev status`、停止は `./scripts/run-dev stop` です。SIL を実行する場合は次のコマンドを使います。

```bash
./scripts/run-dev
./scripts/workspace exec dev ./scripts/run-sil
```

| 作業 | 手順 |
|---|---|
| 公開 MCAP の取得元と再生確認 | [公開 MCAP サンプル](07-public-mcap.md) |
| SIL、ROS 2、MCAP、GUI | [シミュレーションと記録](05-simulation.md) |
| MuJoCo PPO、Isaac Sim / Isaac Lab、学習 MCAP | [強化学習](06-learning.md) |
| Android ARM64 | [クロスコンパイル](04-cross.md) |
| tatsuyai713 の既存プロジェクト、OSS、設計との対応 | [依存と構成](02-components.md) |

`./scripts/workspace` は初回に UID/GID を設定した `.env` を作ります。ポートや ROS ドメインはこのファイルで変更できます。VS Code Dev Containers では GUI セットアップ後に **Reopen in Container** を使えます。停止は `./scripts/workspace --profile '*' down` で行い、`artifacts/` はホストに残ります。

倒立振子 SIL は PC 用の C++ サンプルを使い、Microduck SIL は公式モデルとポリシーを使います。
