# robo-dev-env

[初めての方へ](docs/MD/README.md) ｜ [操作手順](docs/MD/User/README.md) ｜ [技術仕様](docs/MD/Technical/README.md) ｜ [試験記録](docs/MD/Research/README.md) ｜ [English](README.en.md)

Microduck と RoboMaster S1 向けの開発環境と SDK です。Docker で開発用デスクトップを起動し、シミュレーション、学習、C++ アプリのビルド、実機への配布を行えます。動作の観測には Lichtblick、記録には MCAP を使います。

RoboMaster S1 を初めて使う方は、[ユーザーガイドの 2 つのコース](docs/MD/User/README.md#最初に選ぶコース) のどちらかから始めます。強化学習が初めての方には、コース A「テンプレートで作る基本の流れ」（[01](docs/MD/User/RoboMaster-S1/01-drive.md) → 02 → 03 または 04 → 05 → 06 → 07 → 08）を勧めます。コース B「画像でボールを追う応用」は [00](docs/MD/User/RoboMaster-S1/00-start.md) → [10](docs/MD/User/RoboMaster-S1/10-ball-pair.md) の順に進みます。

Microduck を初めて使う方は、[Microduck のコース](docs/MD/User/README.md#microduck-のコース) のどちらかから始めます。強化学習が初めての方には、コース M1「目標点サンプルで学習の流れを通す」（[01 の 1〜3](docs/MD/User/Microduck/01-drive.md) → 02 → 04 → 05 の 1〜2 → 07 → PPO 実習）を勧めます。コース M2「学習なしで C++ アプリを書く」は [01 の 1〜3](docs/MD/User/Microduck/01-drive.md) → [初めての C++ アプリ](docs/MD/User/quickstart.md) → 05 の 4 → 07 の順に進みます。

## セットアップ

Ubuntu 24.04 の PC に Git、Docker Engine、Compose v2 を用意します。初めて取得するときは次を実行します。

```bash
git clone --branch main https://github.com/tatsuyai713/robo-dev-env.git
cd robo-dev-env
```

LWRCL、Lichtblick、MCAP Navigator は Git サブモジュールです。セットアップ時に自動で初期化します。すでにクローンしてある場合もリポジトリ直下で実行してください。

```bash
./dev-env/scripts/run-dev setup  # 初回のみ
./dev-env/scripts/run-dev gui
```

VS Code で `robo-dev-env` を開いたまま、F1 → **Dev Containers: Reopen in Container** で desktop に接続できます。Windows では [WSL からの接続手順](dev-env/VSCode-WSL.md) を参照してください。

端末に表示された KDE の URL をブラウザで開き、ホストのユーザー名とセットアップ時のパスワードでログインします。

### VS Code の拡張機能を自動で導入する

ホストの端末で `./dev-env/scripts/run-dev gui` を実行すると、起動前に拡張機能の自動導入を確認します。

- **Yes（y）** を選ぶと、ホストで取得した拡張機能の ID と依存関係を Git 管理外の `.devcontainer/host-extensions.txt` に保存します。ホストの一覧を更新するには再度 Yes を選びます。
- **No（n または Enter）** を選ぶと保存した一覧を削除します。導入済みの拡張機能は残ります。
- 非対話実行時と `run-dev start` では設定を変更しません。ホストの CLI が失敗した場合も前回の設定を維持します。

VS Code で **Dev Containers: Reopen in Container** を実行すると、接続時に未導入の拡張機能を、依存先から順に追加します。依存関係を記録していない以前の一覧では順序を決められないため、一度 Yes を選び直してください。GUI だけの起動ではインストールは行いません。Remote Development 関連のホスト用拡張機能は除外します。バージョンや個人設定は同期しません。

WSL では端末の `code`、WSL 内の VS Code Server、Windows の標準インストール先にある VS Code ランチャーの順に `--list-extensions` を試し、最初に取得できた一覧を使います。端末によって取得元が異なる場合があります。取得できなかった場合は Windows の VS Code で **WSL: Connect to WSL** を選び、リポジトリ直下を開いて統合ターミナルで次を実行し、`y` を選びます。GUI の再起動は不要です。

```bash
bash .devcontainer/extensions.sh configure
```

[プロジェクト設定](.devcontainer/devcontainer.json) の C/C++、Python、CMake Tools は選択にかかわらず自動で導入されます。

#### AI 拡張機能のログインをホストと共有する

Dev Container は `~/host_home` を通じてホスト（WSL ではその WSL ディストリビューション）のログインを使います。

- **Claude Code** はホストの `~/.claude/.credentials.json` を直接読み書きします。共有するのはログイン情報だけで、設定と会話履歴はコンテナに残ります。未ログインなら、どちらか一方でログインすれば両方で使えます。コンテナでログアウトするとホストもログアウトします。
- **Codex** は接続時にホストの `~/.codex/auth.json` へリンクします。先にホストでログインしてください。コンテナに別のログインがあれば `auth.json.container-*` として残します。
- **GitHub Copilot** は VS Code 本体の GitHub アカウントを使うため、設定は不要です。`No access to GitHub Copilot found` と表示される場合は、そのアカウントに Copilot の利用権があるか確認してください。

`ROBOT_HOST_HOME` を変更した場合は、そのディレクトリのログインを使います。`ROBOT_HOST_HOME_READ_ONLY=true` ではトークンを更新できないため、共有は使えません。Claude Code をコンテナ内だけでログインさせるには、`devcontainer.json` の `CLAUDE_SECURESTORAGE_CONFIG_DIR` を削除します。

#### すべての Dev Container に共通の設定

個人用の拡張機能を毎回追加するには、ホスト側の VS Code で **Preferences: Open User Settings (JSON)** を開き、次の設定を追加します。この設定はほかの Dev Container にも適用されます。

```json
{
  "dev.containers.defaultExtensions": [
    "ms-python.black-formatter",
    "charliermarsh.ruff"
  ]
}
```

拡張機能の ID はホストの端末で `code --list-extensions` を実行して確認できます。Windows と WSL を併用する場合、Windows 側の一覧は PowerShell で確認してください。

ホストにある拡張機能をまとめて選ぶには、接続後に拡張機能ビューの **Local - Installed** で雲のアイコンから **Install Local Extensions in Dev Container** を選びます。この操作は一度限りで、その後の追加や削除は同期されません。テーマなどホスト側で動く拡張機能は、コンテナへの追加が不要です。[VS Code 公式ガイド](https://code.visualstudio.com/docs/devcontainers/containers#_managing-extensions)

### 既存の環境を更新する

サブモジュールを編集中の場合は、変更を各リポジトリの作業ブランチに保存してから実行してください。

```bash
git pull --ff-only
git submodule sync --recursive
git submodule update --init --depth 1
git submodule update --init --recursive --depth 1 -- dev-env/vendor/lwrcl
git submodule status
```

[各リポジトリの配置と更新手順](docs/MD/Technical/Environment/02-components.md) に、参照コミットの変更方法とビルド対象をまとめています。

## フォルダ構成

| フォルダ | 中身 | 利用者が編集するか |
|---|---|---|
| [workspace/](docs/MD/Technical/Environment/20-workspace-data.md) | 自分のアプリ、学習設定、学習結果、記録、機体の登録情報 | **する。バックアップもここだけ** |
| [docs/](docs/MD/README.md) | 文書。`MD` が原稿、`PDF` が 1 文書ごとの PDF、`Bundle` がまとめ版の PDF と ZIP | しない |
| [samples/](samples/README.md) | 同梱のサンプルコードと記録 | しない（KDE からは読み取り専用） |
| [sdk/](sdk/README.md) | `s1`、`duck` のコマンドと、機体・シミュレーション用のライブラリ | 通常はしない |
| [dev-env/](dev-env/README.md) | 開発環境のコンテナ、設定、スクリプト。`artifacts/` は作り直せるビルド結果とキャッシュ、`vendor/` は取得した外部ソース | 通常はしない |

`s1 project new` や `duck project new` で作ったものは、必ず `workspace/` に入ります。`dev-env/artifacts/` は消しても、セットアップとビルドをやり直せば元に戻ります。

## SDK コマンドの実行場所

開発コンテナのターミナルでは `s1` と `duck` をそのまま使えます。ホストや WSL で実行する手順では、リポジトリ直下で次の設定を一度行います。現在の端末だけで SDK のコマンドを優先します。

```bash
export PATH="$PWD/sdk:$PATH"
s1 --help
```

## 最初の C++ アプリ

[作成・編集・SIM 実行の手順](docs/MD/User/quickstart.md) を開き、KDE または Dev Container のターミナルで、使う機種の行を実行します。作成は初回のみです。

| 機種 | 新規作成 | io.yaml を編集した後のコード生成 | 編集後のビルドと SIM 実行 |
|---|---|---|---|
| Microduck | `duck project new myduck` | `duck project generate myduck` | `duck sim myduck` |
| RoboMaster S1 | `s1 project new myapp` | `s1 project generate myapp` | `s1 sim myapp` |

`project new` は io.yaml を作るだけです。io.yaml で信号を選んでから `project generate` を実行すると、app.hpp などのコードができます。生成前に `sim` を実行すると、「node.hpp がまだありません」と表示して止まります。

ビルドは `s1 project build myapp --sim` です。学習用は `s1 project new mytrain --training --example goal` で作成し、`s1 train mytrain` で学習します（`--example` を付けずに作った場合は、io.yaml、model.py、train.py を書いてから学習します）。コンテナの Bash では `s1` と `duck` の操作名や登録済みの名前を Tab で補完できます。[作成と補完の手順](docs/MD/User/quickstart.md)

## デモ

| 機種 | デモ | ガイド |
|---|---|---|
| Microduck | [立ち上がりと歩行](docs/MD/User/Microduck/01-drive.md) | [Microduck](docs/MD/User/Microduck/00-start.md) |
| RoboMaster S1 | [セットアップから画像入力 CNN・PPO によるボール追従まで](docs/MD/User/RoboMaster-S1/00-start.md) | [RoboMaster S1 開発ガイド PDF](docs/PDF/User/RoboMaster-S1/00-start.pdf) |

デモは PC のシミュレーターで動きます。S1 のデモは KDE の Konsole からも起動できます。

```bash
s1 demo
```

デモの終了時に MCAP が保存され、保存先が端末に表示されます。

キーボードで手動操縦することもできます。端末だけで動き、押している間だけ動いて、Space で止まり、Q で終わります（[S1](docs/MD/User/RoboMaster-S1/01-drive.md#6キーボードで手動操縦する)、[Microduck](docs/MD/User/Microduck/01-drive.md#6キーボードで手動操縦する)）。`--live` を付けると SIM と Lichtblick も起動します。実機では `--sim` を外します（確認あり。実機では未確認）。

```bash
s1 teleop --sim --live
duck teleop --sim --live
```

URL の再表示は `./dev-env/scripts/run-dev urls`、診断は `./dev-env/scripts/run-dev doctor`、停止は `./dev-env/scripts/run-dev stop` を使います。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## ドキュメント

- [ユーザーガイド](docs/MD/User/README.md)・[S1 の C++ アプリと学習プロジェクト](docs/MD/User/RoboMaster-S1/02-project.md)
- [技術資料](docs/MD/Technical/README.md)・[共通の推論 API](docs/MD/Technical/Environment/17-policy-api.md)
- [試験・調査記録](docs/MD/Research/README.md)・[ライセンス一覧](docs/MD/LICENSES.md)
- [ライセンス（Apache License 2.0）](LICENSE)・[開発に参加する](CONTRIBUTING.md)・[脆弱性の報告](SECURITY.md)
