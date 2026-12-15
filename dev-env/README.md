# 開発環境

## ブラウザで始める

以下は `dev-env` ディレクトリで実行します。既にセットアップ済みなら 2 行目から開始します。

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

端末に表示された KDE の URL を開き、ホストのユーザー名と setup で指定した KDE 用パスワードを使います。機体を接続せずに試すには **RoboMaster S1 → S1 Tour** を開きます。録画の再生だけならホストの [MCAP Navigator](https://127.0.0.1:8081/) からも利用できます。

| 操作 | コマンド |
|---|---|
| 接続先をもう一度見る | `./scripts/run-dev urls` |
| コンテナと接続先を確認 | `./scripts/run-dev status` |
| 証明書・画面・サンプルを診断 | `./scripts/run-dev doctor` |
| S1 を記録付きで開始 | `./scripts/run-dev s1-sim --record`。終了は Ctrl+C |
| 終了 | `./scripts/run-dev stop`。事前に作業を保存 |
| 引数を確認 | `./scripts/run-dev --help`、`./scripts/run-dev setup --help` |

## 関連資料

[機種別ガイドと詳細技術資料](docs/MD/README.md)

[RoboMaster S1 ｜ Android C++ アプリの作成・Wi-Fi 転送・ROS 2 トピック](docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md)

S1 の C++ アプリは Zenoh-Pico で ROS 2 トピックを購読・配信します。`./sdk/s1 launch` と `./sdk/s1 app-run` は PC の ROS 2 ブリッジとルーターを自動起動します。既定は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

**robotd の通信・サーボ・IMU・Zenoh 接続**　[図解と仕様](docs/MD/Technical/Microduck/03-robotd-internals.md) ｜ [PDF](docs/PDF/Technical/Microduck/03-robotd-internals.pdf)

**Microduck 開発環境と SDK の技術解説**　[PDF](docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) ｜ [Markdown・図と実装へのリンク](docs/MD/Technical/Microduck/01-microduck-architecture.md)

[lwrcl Yocto SDK・ARM64 コンテナの使い方](docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

`compose.yaml` は Web デスクトップ、ROS 2、観測、学習、クロスコンパイルを起動するための構成です。`containers/` はイメージ、`config/` は共通設定、`scripts/` はセットアップと操作コマンドを含みます。実機・シミュレーションのソースは [SDK](../sdk/README.md) にあります。

`dev-env/` で `./scripts/run-dev setup` を実行し、KDE 用パスワードを指定します。既定は英語表示で、日本語入力も利用できます。`--language ja` で日本語表示に切り替えられます。セットアップのたびに入力したパスワードは BuildKit のシークレットとして渡します。平文をファイルに保存しません。`gui` 起動時の再設定は不要です。非対話環境では `--password-file /dev/stdin` で標準入力から読み込めます。指定した既存ファイルは変更しません。`./scripts/run-dev gui` で起動し、[KDE デスクトップ](https://127.0.0.1:6443/) をホストと同じユーザー名で開きます。

共通イメージを GHCR から取得する場合や公開する場合は [KDE イメージの構成と配布](containers/webtop/README.md) を参照してください。

KDE のホスト名は `robot-desktop` です。変更する場合は `dev-env/.env` の `ROBOT_DESKTOP_HOSTNAME` を設定し、作業を保存してから `./scripts/run-dev gui` を実行してください。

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

ホストの `dev-env/` で `./scripts/check-desktop` を実行すると、機種別フォルダを含むショートカット、アイコン画像、依存コマンド、標準バイナリ、操作対象の Desktop を検査します。停止、イメージ変更、USB の有効化は実行しません。コンテナ管理の各操作は、Compose のサービス ID と実行中の PID 名前空間を照合し、一致しない場合に中止します。

KDE の `~/host_home` からホストユーザーのホーム全体に読み書きできます。`/host_home` も同じ場所を指します。隠しファイルや認証情報も含むため、信頼できるユーザーだけで利用してください。`dev-env/.env` の `ROBOT_HOST_HOME` に別のディレクトリの絶対パスを指定したり、`ROBOT_HOST_HOME_READ_ONLY=true` でこのマウントだけを読み取り専用にできます。設定変更は作業を保存してから `./scripts/run-dev gui` で反映します。

ホストの `~/repos` は KDE の `~/host_home/repos` で参照します。開発用ターミナルは `/workspace` で起動します。

Host Shared Files の共有先は既定でホストの `$HOME/robot-dev-share` です。別のフォルダは `ROBOT_HOST_SHARE=/absolute/path ./scripts/run-dev gui` で指定できます。`/workspace` は開発環境、`/sdk` はソース、`/samples` は読み取り専用のサンプルです。Docker 操作はホストのソケットを使い、KDE ユーザーにもホスト Docker デーモンの操作権限が付きます。
