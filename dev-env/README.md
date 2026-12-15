# 開発環境

## ブラウザで始める

次のコマンドは `dev-env` ディレクトリで実行します。セットアップが済んでいれば、2 行目だけで構いません。

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

端末に KDE の URL が表示されるので、ブラウザで開き、ホストのユーザー名と setup で指定した KDE 用パスワードでログインします。機体をつながずに試すなら、**RoboMaster S1 → S1 Tour** を開いてください。録画を再生するだけであれば、ホストの [MCAP Navigator](https://127.0.0.1:8081/) からも開けます。

| 操作 | コマンド |
|---|---|
| 接続先をもう一度見る | `./scripts/run-dev urls` |
| コンテナと接続先を確認 | `./scripts/run-dev status` |
| 証明書・画面・サンプルを診断 | `./scripts/run-dev doctor` |
| S1 を記録付きで開始 | `./scripts/run-dev s1-sim --record`。終了は Ctrl+C |
| 終了 | `./scripts/run-dev stop`。事前に作業を保存 |
| 引数を確認 | `./scripts/run-dev --help`、`./scripts/run-dev setup --help` |

`doctor` は Docker と Compose の設定、開発イメージ、ローカル CA、サーバー証明書の残存期間（7 日）、S1 のモデルと記録サンプルを調べます。ゲートウェイ稼働中は公開ポートと Navigator への HTTPS 接続を確認し、KDE 稼働中はショートカットと Web 接続も調べます。WSL で Windows 側のブラウザを使う場合は、[Windows の CA 登録手順](docs/MD/Technical/Environment/18-workspace-details.md)も参照してください。

## 関連資料

[ドキュメント一覧](docs/MD/README.md)

[RoboMaster S1 の C++ アプリ開発](docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md)

S1 の C++ アプリは、Zenoh-Pico を使って ROS 2 トピックを購読・配信します。PC 側の ROS 2 ブリッジとルーターは、リポジトリ直下で実行する `./sdk/s1 launch` と `./sdk/s1 app-run` が自動で起動します。既定値は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](docs/MD/Technical/Microduck/03-robotd-internals.md)（[PDF](docs/PDF/Technical/Microduck/03-robotd-internals.pdf)）を見てください。

Microduck 開発環境と SDK の技術解説は、[PDF](docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) と [Markdown・図と実装へのリンク](docs/MD/Technical/Microduck/01-microduck-architecture.md) の両方で読めます。

[lwrcl Yocto SDK・ARM64 コンテナの使い方](docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

このディレクトリの `compose.yaml` は、Web デスクトップ、ROS 2、観測、学習、クロスコンパイルを起動するための構成です。`containers/` にはイメージ、`config/` には共通設定、`scripts/` にはセットアップと操作のコマンドが入っています。実機とシミュレーションのソースは、ここではなく [SDK](../sdk/README.md) にあります。

セットアップでは、`dev-env/` で `./scripts/run-dev setup` を実行し、KDE 用パスワードを指定します。KDE は既定で英語表示ですが、日本語入力は使えます。表示も日本語にしたいときは `--language ja` を付けてください。

パスワードはセットアップのたびに入力し、BuildKit のシークレットとしてビルドに渡すので、平文をファイルに保存することはありません。Web ログイン用のユーザーイメージには PBKDF2-HMAC-SHA256 のハッシュを保存します。旧方式のイメージは `./scripts/run-dev setup` で再ビルドしてください。`gui` で起動するときに設定し直す必要もありません。対話できない環境では、`--password-file /dev/stdin` を付けると標準入力から読み込めます。既存のファイルを指定した場合も、そのファイルは変更しません。

セットアップが済んだら `./scripts/run-dev gui` で起動し、[KDE デスクトップ](https://127.0.0.1:6443/) をホストと同じユーザー名で開きます。共通イメージを GHCR から取得する場合や公開する場合の手順は、[KDE イメージの構成と配布](containers/webtop/README.md) を見てください。

KDE のホスト名は `robot-desktop` です。変えたいときは `dev-env/.env` に `ROBOT_DESKTOP_HOSTNAME` を設定し、作業を保存してから `./scripts/run-dev gui` を実行してください。

| KDE のアイコン | 操作 |
|---|---|
| Home / Trash | Dolphin でホームディレクトリまたはゴミ箱を開く |
| Host Shared Files | ホストとの共有先 `/host/shared` を Dolphin で開く |
| Robot Development Terminal | 開発環境のディレクトリで Konsole を起動 |
| Robot Control Center | Compose サービスの起動、停止、リソース使用量、ログ、シェル |
| Google Chrome | ブラウザ用コンテナを起動して新しいウィンドウを開く |
| Lichtblick / MCAP Navigator | ライブ観測用 WSS に接続、または収録ファイルの一覧を開く |
| RoboMaster S1 → S1 Tour | 同梱の tour.mcap を Navigator で再生 |
| RoboMaster S1 → S1 MuJoCo SIM | 専用コンテナで SIM とライブ画面を開く |
| RoboMaster S1 → S1 SIM + Record MCAP | SIM と同時に記録を開始。Ctrl+C で確定 |
| RoboMaster S1 → S1 Live | 起動中の S1 セッションを表示 |
| RoboMaster S1 → S1 MCAP Navigator | 保存した記録を選択 |
| Microduck → Microduck Live / Microduck MCAP Navigator | ライブ表示と記録再生 |
| Microduck → Microduck SIL | ビルド済みの制御プログラムを選び、MuJoCo、Lichtblick、MCAP 記録を開始 |
| Microduck → Microduck robotd SIL | [純正制御](docs/MD/Technical/Microduck/04-robotd.md) の立位・前進を選択。稼働中なら観測画面を再度開く |
| MuJoCo SIL | 振子用プログラムを選んで 1500 ステップ実行 |
| Microduck → Microduck Isaac Sim | Konsole でライセンス確認後、GPU コンテナの PhysX を実行 |
| Commit Container | 確認後に Desktop の変更をイメージに保存。共有ファイルは含まれない |
| Flatten Container | 確認後にイメージを単一レイヤーに統合。同じタグの内容を更新するため、空き容量と保存先を確認する |
| Stop Container | 確認後、Desktop だけを停止する。再開はホストの `./scripts/run-dev gui` |
| Enable USB Devices | 確認後、Desktop 内で USB とシリアルのデバイスノードを作成。以後は接続の変化を監視する |

これらのアイコンがそろっているかは、ホストの `dev-env/` で `./scripts/check-desktop` を実行すると調べられます。機種別フォルダを含むショートカット、アイコン画像、依存コマンド、標準バイナリ、操作対象の Desktop を検査するだけで、停止、イメージの変更、USB の有効化は行いません。なお、コンテナを管理する各操作は、Compose のサービス ID と実行中の PID 名前空間を照合し、一致しなければ中止します。

KDE の `~/host_home` からは、ホストユーザーのホーム全体を読み書きできます。`/host_home` も同じ場所を指します。隠しファイルや認証情報まで含まれるので、信頼できるユーザーだけで使ってください。マウントする場所を変えるには、`dev-env/.env` の `ROBOT_HOST_HOME` に別のディレクトリの絶対パスを指定します。`ROBOT_HOST_HOME_READ_ONLY=true` を設定すると、このマウントだけが読み取り専用になります。どちらの設定も、作業を保存してから `./scripts/run-dev gui` を実行すると反映されます。

ホストの `~/repos` は、KDE では `~/host_home/repos` として見えます。開発用ターミナルは `/workspace` で開きます。

Host Shared Files の共有先は、既定ではホストの `$HOME/robot-dev-share` です。別のフォルダを使うときは、`ROBOT_HOST_SHARE=/absolute/path ./scripts/run-dev gui` のように指定して起動します。

KDE の中では、`/workspace` が開発環境、`/sdk` がソース、`/samples` が読み取り専用のサンプルです。Docker の操作にはホストのソケットを使うため、KDE のユーザーにもホストの Docker デーモンを操作する権限が付きます。
