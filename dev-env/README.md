# 開発環境のコンテナ構成と run-dev コマンド

この文書は、`dev-env/` に入っている開発環境（Docker Compose のコンテナ群）の構成、`run-dev` と補助スクリプトのコマンド一覧、KDE デスクトップのショートカット一覧をまとめたリファレンスです。対象は、セットアップを終えた利用者と開発環境の保守担当者です。

初めて使う人は、[リポジトリ直下の README](../README.md) と、機種別の [Microduck のセットアップとデモ](../docs/MD/User/Microduck/01-drive.md)、[RoboMaster S1 のセットアップとデモ](../docs/MD/User/RoboMaster-S1/01-drive.md) の手順から始めてください。Windows から VS Code で接続する手順は [VS Code と WSL の接続](VSCode-WSL.md) にあります。

## ディレクトリの構成

| 場所 | 中身 |
|---|---|
| `compose.yaml` | Compose プロジェクト `robot-dev-env` の定義。サービスの一覧は [01　開発環境のシステム構成](../docs/MD/Technical/Environment/01-system.md) |
| `compose.*-nvidia.yaml`、`compose.isaac-build.yaml` | NVIDIA GPU がある場合と Isaac イメージの構築時に、`scripts/workspace` が追加する設定 |
| `.env.example`、`.env` | ポートとホスト名の既定値。`.env` は `scripts/workspace` の初回実行時に `.env.example` から作られ、UID と GID が追記されます。設定項目は [18　開発環境の設定](../docs/MD/Technical/Environment/18-workspace-details.md) |
| `containers/` | 各イメージの Dockerfile。KDE イメージは [Webtop の構成](containers/webtop/README.md) |
| `config/` | 共通設定（Zenoh のルーターとセッション、gateway の nginx、Chrome の seccomp、取得元の固定版 `sources.lock` など） |
| `scripts/` | セットアップと操作のコマンド |
| `vendor/` | Git サブモジュールと `sources.lock` から取得した外部ソース。[02　外部プロジェクトと版の管理](../docs/MD/Technical/Environment/02-components.md) |
| `artifacts/` | ビルド結果とキャッシュ。消してもセットアップとビルドをやり直せば戻ります |

実機とシミュレーションのソースは [SDK](../sdk/README.md)、利用者が作るアプリ・学習設定・結果は `workspace/`（[20　作業データの置き場所](../docs/MD/Technical/Environment/20-workspace-data.md)）にあります。

## run-dev のコマンド

`./dev-env/scripts/run-dev コマンド` の形で、ホストの端末から実行します。引数を省略すると `start` と同じです。各コマンドの引数は `--help` で表示できます。

| コマンド | 処理 |
|---|---|
| `setup [--language ja\|en] [--password-file FILE] [--without-isaac]` | 証明書、全イメージ、S1 の SIM と Android SDK、Yocto 環境、サンプルのビルド、KDE イメージを用意します。既定では Isaac Lab イメージも構築します |
| `setup --headless` | KDE を除いて同じものを用意します |
| `gui`（別名 `run`） | KDE を含むサービスを起動し、デスクトップのショートカットを同期して、接続先を表示します |
| `start` | KDE なしで router、dev、gateway、lichtblick、mcap-navigator、foxglove、microduck-observer を起動します |
| `urls` | 接続先（KDE、MCAP Navigator、Lichtblick、WebSocket）とログイン名を表示します |
| `status` | 全プロファイルのコンテナの状態と接続先を表示します |
| `doctor` | 下の「診断の内容」を確認します。実機には接続しません |
| `stop` | 開発サービスと、robotd セッション、S1 の観測・KDE セッション、`compose run` で起動した一時コンテナ（Isaac、学習など）を止めます。先に作業を保存してください |
| `shell` | dev コンテナで Bash を開きます |
| `microduck` | KDE で Microduck の SIL を実行します（KDE の起動が必要） |
| `robotd`、`robotd-live SOCKET` | 純正 robotd と模擬機体、または転送済みの robotd ソケットを使うセッションを起動します |
| `s1-sim [--record]` | KDE で S1 の SIM を実行します。`--record` で MCAP に記録し、Ctrl+C で確定します |
| `s1 setup` | S1 の PC 用 SDK と SIM だけを用意します |
| `s1 ...`、`duck ...` | SDK の `s1` と `duck` に引数を渡します（`s1 help`、`duck help`） |
| `lwrcl-yocto setup\|test\|BACKEND NAME` | Yocto 環境の準備、検査、実行。[lwrcl の Yocto SDK と実行環境](../docs/MD/Technical/Microduck/11-lwrcl-yocto.md) |

### setup の処理とパスワード

GUI 用の `setup` は、`scripts/setup-desktop` が次の 5 段階で進めます。

1. ゲートウェイの TLS 証明書を作り、ローカル CA をホストに登録します（管理者認証を求められる場合があります）
2. Microduck の資産を取得し、router、dev、lichtblick のイメージを構築します
3. S1 の SIM と Android SDK を用意します
4. robotd と microduck-app のイメージ、Yocto 環境、Microduck のサンプルアプリを構築します
5. KDE イメージを構築し、画面配信のエンコーダーを試験します。`--without-isaac` を付けなければ Isaac Lab イメージも構築します

KDE のログイン名はホストのユーザー名です。パスワードは setup のたびに入力し、BuildKit のシークレットとしてビルドに渡すので、平文はファイルに残りません。KDE イメージ `robot-dev-desktop:kde` には Web ログイン用の PBKDF2-HMAC-SHA256 ハッシュとセッション鍵が入るため、このイメージは公開しないでください。対話できない環境では `--password-file FILE` を使います（`/dev/stdin` も指定できます）。指定したファイルは変更しません。

KDE の表示言語は既定で英語です。日本語入力はどちらでも使えます。表示を日本語にするには `--language ja` を付けて setup をやり直します。

## 補助スクリプト

`dev-env/scripts/` にあり、ホストのリポジトリ直下から `./dev-env/scripts/名前` で実行します。どれも `--help` で引数を表示します。

| スクリプト | 用途 |
|---|---|
| `workspace` | 開発用の設定（`.env`、UID・GID、GPU の追加設定、作業領域のパス）で `docker compose` を実行します。`workspace gui` は GUI 一式の起動、`workspace check-encoder` は NVENC の試験です |
| `doctor` | `run-dev doctor` の本体 |
| `access-guide` | `run-dev urls` の本体 |
| `setup-gateway [--check [SECONDS]]` | TLS 証明書の作成と検査 |
| `trust-host-ca [--windows-guide]` | ローカル CA のホストへの登録。Windows 側の登録コマンドの表示 |
| `check-desktop` | KDE のショートカット、アイコン、依存コマンドの検査。停止やイメージの変更はしません |
| `check-web` | KDE、MCAP の部分取得、WebSocket を HTTPS で検査 |
| `check-browser-gpu [--lichtblick\|VIDEO.h264]` | Chrome の GPU 描画と動画復号の確認。[Webtop の構成](containers/webtop/README.md) |
| `fetch-sources GROUP`、`prepare-assets GROUP` | 外部ソースとモデルの取得。[02](../docs/MD/Technical/Environment/02-components.md) |
| `isaac ACTION` | Isaac Lab イメージの構築と実行。[06　学習の実行基盤](../docs/MD/Technical/Environment/06-learning.md) |
| `setup-s1-sim`、`setup-android`、`setup-s1-lwrcl` | S1 の SIM、Android SDK の取得とサンプルのビルド。[04　クロスコンパイル](../docs/MD/Technical/Environment/04-cross.md) |
| `setup-lwrcl-yocto`、`check-lwrcl-yocto`、`run-lwrcl-yocto` | Yocto 環境の準備・検査・実行 |
| `build-desktop-base`、`build-android-sdk`、`push-android-sdk`、`push-lwrcl-yocto` | 配布担当者向けのイメージ作成と公開。[16　LWRCL のイメージを作って公開する](../docs/MD/Technical/Environment/16-lwrcl-images.md) |

### 診断の内容

`run-dev doctor` は次を順に確認し、問題があれば対処のコマンドを表示します。

- Docker デーモン、Compose v2、Compose 設定の構文
- ローカル CA の期限と、サーバー証明書が 7 日後も有効か
- 主要イメージ（`robot-dev:jazzy`、`robot-dev-ros:jazzy`、`robot-dev-lwrcl:jazzy`、`robot-dev-gateway:local`、`robot-dev-lichtblick:local`、`robot-dev-s1-sim:jazzy`）の有無
- サンプル記録（`samples/s1/tour.mcap`、`samples/microduck/robotd-walk-forward.mcap`）と S1 のモデル
- 起動中なら、router の共有メモリ設定、KDE のショートカット、Web 接続、公開ポート、ブラウザ用の CA 登録

### 症状と確認するコマンド

| 症状 | 確認するコマンド |
|---|---|
| URL が分からない、接続できない | `./dev-env/scripts/run-dev status`。停止中なら `run-dev gui` |
| 証明書の警告が出る | `./dev-env/scripts/run-dev doctor`。CA の登録に失敗していれば `./dev-env/scripts/trust-host-ca` を実行してブラウザを再起動 |
| 証明書の期限切れで起動しない | `./dev-env/scripts/setup-gateway` の後に `./dev-env/scripts/trust-host-ca` |
| KDE に機種別フォルダやアイコンがない | `./dev-env/scripts/run-dev gui` を再実行（ショートカットを同期）。`./dev-env/scripts/check-desktop` で検査 |

## KDE デスクトップのショートカット

| アイコン | 操作 |
|---|---|
| Home / Trash | Dolphin でホームまたはゴミ箱を開く |
| Workspace | `/robo-dev-env/workspace`（自分のアプリ、学習設定、結果、機体の設定）を開く |
| Build Cache | `/robo-dev-env/dev-env/artifacts`（作り直せるビルド結果とキャッシュ）を開く |
| Robot Development Terminal | `/robo-dev-env/dev-env` で Konsole を開く |
| Robot Control Center | 下の表の操作と、Compose サービスの起動・停止・ログ・シェル |
| Google Chrome | browser コンテナで Chrome を開く |
| Lichtblick / MCAP Navigator | ライブ表示、または保存した記録の一覧を開く |
| RoboMaster S1 → S1 Tour | 同梱の `tour.mcap` を Navigator で再生 |
| RoboMaster S1 → S1 MuJoCo SIM | s1-sim コンテナで SIM とライブ画面を開く |
| RoboMaster S1 → S1 SIM + Record MCAP | SIM と同時に記録を開始。Ctrl+C で確定 |
| RoboMaster S1 → S1 Live / S1 MCAP Navigator | 起動中の S1 セッションの表示 / 保存した記録の選択 |
| Microduck → Microduck Live / Microduck MCAP Navigator | ライブ表示 / 記録の再生 |
| Microduck → Microduck SIL | ビルド済みの制御プログラムを選び、MuJoCo、Lichtblick、MCAP 記録を開始 |
| Microduck → Microduck robotd SIL | [純正 robotd](../docs/MD/Technical/Microduck/04-robotd.md) の SIL。稼働中なら観測画面を開き直す |
| Microduck → Microduck Isaac Sim | Konsole でライセンスを確認し、Isaac コンテナを実行 |
| Container Tools → Commit Container | 確認後、Desktop コンテナの変更をイメージに保存。共有ファイルは含まない |
| Container Tools → Flatten Container | 確認後、イメージを 1 レイヤーにまとめる。同じタグを上書きするので空き容量を確認する |
| Container Tools → Stop Container | 確認後、Desktop だけを止める。再開はホストで `run-dev gui` |
| Container Tools → Enable USB Devices | 確認後、Desktop 内に USB とシリアルのデバイスノードを作り、以後の接続の変化を監視する |

コンテナを操作する項目は、Compose のサービス ID と実行中の PID 名前空間を照合し、一致しなければ中止します。

### Robot Control Center

[robot_control.py](../sdk/tools/robot_control.py) が実装です。上部のタブと、Compose サービスの一覧からなります。

| タブ | 項目 |
|---|---|
| Development | New C++ App、Edit App、New Training Package、Train Package、Run in SIM、Quick Start、Terminal、Projects and Results |
| SDK and Guides | User Guide、Signal YAML Guide、SDK Sources、Samples (read-only)、VS Code Guide |
| Microduck | Build Sample、App SIL、Live、robotd SIL、Controller SIL、Isaac Sim |
| RoboMaster S1 | S1 Tour、S1 MuJoCo SIM、S1 SIM + Record MCAP、S1 Live、MCAP Navigator、S1 USB / ADB Tools |
| Test and Replay | SDK Unit Tests、Lichtblick、MCAP Navigator、Run Compiled App |

サービスの一覧はこのプロジェクトの Compose サービスだけで、状態と CPU・メモリの使用量を 3 秒ごとに更新します。行を選ぶと直近 100 行のログを表示します。Start、Restart、Stop、Shell、Refresh のボタンがあります。desktop、gateway、s1-sim、s1-foxglove はこの画面から止められないので、ホストの `run-dev` で操作します。

### Lichtblick の配色

Lichtblick と MCAP Navigator の配色を **System** にすると、KDE のウィンドウ配色に数秒で追従します。Light または Dark を選ぶとそちらが優先されます。Chrome は KDE と別のコンテナで動くため、KDE ログイン時に [配色の監視処理](scripts/desktop-color-scheme) が明暗の区分だけを `artifacts/s1-lichtblick/model/desktop-theme.txt` に書き出します。連動しないときはこのファイルの内容を確認してください。

## 関連資料

- [ドキュメント一覧](../docs/MD/README.md)
- [01　開発環境のシステム構成](../docs/MD/Technical/Environment/01-system.md)（コンテナ、ポート、通信経路）
- [18　開発環境の設定](../docs/MD/Technical/Environment/18-workspace-details.md)（`.env`、環境変数、HTTPS、ホストとの共有）
- [Webtop（KDE）イメージの構成と配布](containers/webtop/README.md)
