# 開発環境

## ブラウザで始める

次のコマンドは `dev-env` ディレクトリで実行します。セットアップが済んでいれば、2 行目だけで構いません。

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

Windows からは [VS Code で WSL の起動済み desktop に接続する手順](VSCode-WSL.md) を参照してください。

端末に KDE の URL が表示されるので、ブラウザで開き、ホストのユーザー名と setup で指定した KDE 用パスワードでログインします。機体をつながずに試すなら、**RoboMaster S1 → S1 Tour** を開いてください。録画を再生するだけであれば、ホストの [MCAP Navigator](https://127.0.0.1:8081/) からも開けます。

| 操作 | コマンド |
|---|---|
| 接続先をもう一度見る | `./scripts/run-dev urls` |
| コンテナと接続先を確認 | `./scripts/run-dev status` |
| 証明書・画面・サンプルを診断 | `./scripts/run-dev doctor` |
| S1 を記録付きで開始 | `./scripts/run-dev s1-sim --record`。終了は Ctrl+C |
| 終了 | `./scripts/run-dev stop`。事前に作業を保存 |
| 引数を確認 | `./scripts/run-dev --help`、`./scripts/run-dev setup --help` |

`doctor` は Docker と Compose の設定、開発イメージ、ローカル CA、サーバー証明書の残存期間（7 日）、S1 のモデルと記録サンプルを調べます。ゲートウェイ稼働中は公開ポートと Navigator への HTTPS 接続を確認し、KDE 稼働中はショートカットと Web 接続も調べます。WSL で Windows 側のブラウザを使う場合は、[Windows の CA 登録手順](../docs/MD/Technical/Environment/18-workspace-details.md)も参照してください。

## 関連資料

[ドキュメント一覧](../docs/MD/README.md)

[RoboMaster S1 の C++ アプリ開発](../docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md)

新規の `s1 project` は LWRCL の Zenoh で機体内のプロジェクト同士を直接接続します。Wi-Fi でもピアを探索します。PC では `s1 topic list -t` で確認します。

robotd の通信、サーボ、IMU、Zenoh 接続については、[図解と仕様](../docs/MD/Technical/Microduck/03-robotd-internals.md)（[PDF](../docs/PDF/Technical/Microduck/03-robotd-internals.pdf)）を見てください。

Microduck 開発環境と SDK の技術解説は、[PDF](../docs/PDF/Technical/Microduck/01-microduck-architecture.pdf) と [Markdown・図と実装へのリンク](../docs/MD/Technical/Microduck/01-microduck-architecture.md) の両方で読めます。

[lwrcl Yocto SDK・ARM64 コンテナの使い方](../docs/MD/Technical/Microduck/11-lwrcl-yocto.md)

このディレクトリの `compose.yaml` は、Web デスクトップ、ROS 2、観測、学習、クロスコンパイルを起動するための構成です。`containers/` にはイメージ、`config/` には共通設定、`scripts/` にはセットアップと操作のコマンドが入っています。実機とシミュレーションのソースは、ここではなく [SDK](../sdk/README.md) にあります。

セットアップでは、`dev-env/` で `./scripts/run-dev setup` を実行し、KDE 用パスワードを指定します。KDE は既定で英語表示ですが、日本語入力は使えます。表示も日本語にしたいときは `--language ja` を付けてください。

パスワードはセットアップのたびに入力し、BuildKit のシークレットとしてビルドに渡すので、平文をファイルに保存することはありません。Web ログイン用のユーザーイメージには PBKDF2-HMAC-SHA256 のハッシュを保存します。旧方式のイメージは `./scripts/run-dev setup` で再ビルドしてください。`gui` で起動するときに設定し直す必要もありません。対話できない環境では、`--password-file /dev/stdin` を付けると標準入力から読み込めます。既存のファイルを指定した場合も、そのファイルは変更しません。

セットアップが済んだら `./scripts/run-dev gui` で起動し、[KDE デスクトップ](https://127.0.0.1:6443/) をホストと同じユーザー名で開きます。共通イメージを GHCR から取得する場合や公開する場合の手順は、[KDE イメージの構成と配布](containers/webtop/README.md) を見てください。

KDE のホスト名は `robot-desktop` です。変えたいときは `dev-env/.env` に `ROBOT_DESKTOP_HOSTNAME` を設定し、作業を保存してから `./scripts/run-dev gui` を実行してください。

### 開発を始める

まず **Robot Control Center → Development** を開きます。[最初の C++ アプリ](../docs/MD/User/quickstart.md) を **New C++ App** で作成し、編集して保存したら **Run in SIM** を選びます。SDK、サンプル、ユーザーガイド、信号選択の手順は **SDK and Guides** にあります。ホストの VS Code を使う場合は、[Dev Containers への接続手順](VSCode-WSL.md) に従い、リポジトリ直下を開くと、接続後に **ターミナル → タスクの実行** が使えます。

| 目的 | Robot Control Center での操作 |
|---|---|
| Microduck のサンプルを動かす | **Microduck → Build Sample** の完了後、**App SIL** で `microduck_sample` と `robotd` を選択 |
| S1 を試す | **RoboMaster S1 → S1 Tour** でサンプル録画を再生。自分で収録する場合は **S1 SIM + Record MCAP** を開き、端末で Ctrl+C を押して終了 |
| コードをテストする | **Test and Replay → SDK Unit Tests**。依存パッケージがないテストは SKIP として表示 |
| 結果を確認する | **Test and Replay → MCAP Navigator** で収録を再生。ログは下段で対象のサービスを選択 |
| ファイルを探す | デスクトップの **Workspace**。機種ごとに、アプリは `app/`、学習コードと YAML は `training/`、学習結果と記録は `results/`。[フォルダの一覧](../docs/MD/Technical/Environment/20-workspace-data.md) |

### デスクトップのショートカット

| KDE のアイコン | 操作 |
|---|---|
| Home / Trash | Dolphin でホームディレクトリまたはゴミ箱を開く |
| Workspace | 自分のアプリ、学習設定、結果、機体の設定を置く `/robo-dev-env/workspace` を開く |
| Build Cache | 作り直せるビルド結果とキャッシュを保存する `/robo-dev-env/dev-env/artifacts` を開く |
| Robot Development Terminal | 開発環境のディレクトリで Konsole を起動 |
| Robot Control Center | Compose サービスの起動、停止、リソース使用量、ログ、シェル |
| Google Chrome | ブラウザ用コンテナを起動して新しいウィンドウを開く |
| Lichtblick / MCAP Navigator | ライブ表示用のアプリ、または収録ファイルの一覧を開く。接続先を自動選択するには機種別フォルダの Live を使う |
| RoboMaster S1 → S1 Tour | 同梱の tour.mcap を Navigator で再生 |
| RoboMaster S1 → S1 MuJoCo SIM | 専用コンテナで SIM とライブ画面を開く |
| RoboMaster S1 → S1 SIM + Record MCAP | SIM と同時に記録を開始。Ctrl+C で確定 |
| RoboMaster S1 → S1 Live | 起動中の S1 セッションを表示 |
| RoboMaster S1 → S1 MCAP Navigator | 保存した記録を選択 |
| Microduck → Microduck Live / Microduck MCAP Navigator | ライブ表示と記録再生 |
| Microduck → Microduck SIL | ビルド済みの制御プログラムを選び、MuJoCo、Lichtblick、MCAP 記録を開始 |
| Microduck → Microduck robotd SIL | [純正制御](../docs/MD/Technical/Microduck/04-robotd.md) の立位・前進を選択。稼働中なら観測画面を再度開く |
| Microduck → Microduck Isaac Sim | Konsole でライセンス確認後、GPU コンテナの PhysX を実行 |
| Container Tools → Commit Container | 確認後に Desktop の変更をイメージに保存。共有ファイルは含まれない |
| Container Tools → Flatten Container | 確認後にイメージを単一レイヤーに統合。同じタグの内容を更新するため、空き容量と保存先を確認する |
| Container Tools → Stop Container | 確認後、Desktop だけを停止する。再開はホストの `./scripts/run-dev gui` |
| Container Tools → Enable USB Devices | 確認後、Desktop 内で USB とシリアルのデバイスノードを作成。以後は接続の変化を監視する |

これらのアイコンがそろっているかは、ホストの `dev-env/` で `./scripts/check-desktop` を実行すると調べられます。機種別フォルダを含むショートカット、アイコン画像、依存コマンド、標準バイナリ、操作対象の Desktop を検査するだけで、停止、イメージの変更、USB の有効化は行いません。なお、コンテナを管理する各操作は、Compose のサービス ID と実行中の PID 名前空間を照合し、一致しなければ中止します。

KDE の `~/host_home` からは、ホストユーザーのホーム全体を読み書きできます。`/host_home` も同じ場所を指します。隠しファイルや認証情報まで含まれるので、信頼できるユーザーだけで使ってください。マウントする場所を変えるには、`dev-env/.env` の `ROBOT_HOST_HOME` に別のディレクトリの絶対パスを指定します。`ROBOT_HOST_HOME_READ_ONLY=true` を設定すると、このマウントだけが読み取り専用になります。どちらの設定も、作業を保存してから `./scripts/run-dev gui` を実行すると反映されます。

ホストのホームディレクトリは、KDE では標準で `~/host_home` に見えます。開発用ターミナルは `/robo-dev-env/dev-env` で開きます。

共有フォルダ `/host/shared` の接続先は、既定ではホストの `$HOME/robot-dev-share` です。別のフォルダを使うときは、`ROBOT_HOST_SHARE=/absolute/path ./scripts/run-dev gui` のように指定して起動します。

KDE の中では、`/robo-dev-env/dev-env` が開発環境、`/sdk` がソース、`/samples` が読み取り専用のサンプルです。Docker の操作にはホストのソケットを使うため、KDE のユーザーにもホストの Docker デーモンを操作する権限が付きます。

## Lichtblick の配色

アプリ設定の配色を **System（システム）** にすると、KDE のウィンドウ配色に数秒で追従します。Light または Dark を選ぶと、その設定が優先されます。更新前から開いていた画面は一度再読み込みしてください。MCAP Navigator でも同じ動作です。

Chrome は KDE と別のコンテナで動くため、KDE ログイン時に [配色の監視処理](scripts/desktop-color-scheme) を起動します。公開する値は明暗の区分だけです。連動しないときは KDE のターミナルで `cat /robo-dev-env/dev-env/artifacts/s1-lichtblick/model/desktop-theme.txt` を確認してください。配色を取得できない場合はブラウザの設定を使います。
