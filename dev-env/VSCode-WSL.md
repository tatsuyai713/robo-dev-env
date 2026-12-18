# Windows の VS Code から WSL の開発コンテナに接続する

Windows の VS Code から、WSL で起動した開発環境の desktop コンテナ（Dev Containers）に接続する手順です。接続すると、VS Code の編集画面と統合ターミナルで、KDE と同じ SDK（`s1`、`duck`）とファイルを使えます。

前提として、WSL の Ubuntu で [リポジトリ直下の README](../README.md) のセットアップ（`./dev-env/scripts/run-dev setup`）を済ませ、`./dev-env/scripts/run-dev gui` で起動しておきます。Windows には VS Code と、Microsoft の **WSL** と **Dev Containers** の拡張機能を入れます。Docker は GUI を起動した WSL ディストリビューションから操作します。Docker Desktop を使う場合は、そのディストリビューションの WSL Integration を有効にします。

## robo-dev-env から開く

すでに WSL の VS Code で `robo-dev-env` を開いている場合は手順 3 に進みます。

1. GUI を起動した WSL で、`sdk` と `dev-env` が並んでいるリポジトリ直下にターミナルを開き、次を実行します。1 行目で desktop コンテナの名前（標準は `robot-dev-env-desktop-1`）が表示されれば、起動しています。

   ```bash
   docker ps --filter label=com.docker.compose.service=desktop --format '{{.Names}}'
   code .
   ```

2. Windows の VS Code の左下に **WSL: Ubuntu** などの表示が出ることを確認します。出ない場合は F1 → **WSL: Connect to WSL using Distro...** で同じディストリビューションを選び、`robo-dev-env` を開きます。
3. F1 → **Dev Containers: Reopen in Container** を選びます。[リポジトリ直下の設定](../.devcontainer/devcontainer.json) の `initializeCommand` が、ホスト側の `dev-env/scripts/workspace` で router、desktop、foxglove、lichtblick の起動を待ちます。起動中の desktop はそのまま再利用します。`dev-env/` だけを開いている場合は、**ファイル → フォルダーを開く** で親フォルダーの `robo-dev-env` を開き直してください。
4. **ターミナル → 新しいターミナル** を開き、次を実行して確認します。

   ```bash
   pwd                  # /robo-dev-env
   whoami               # WSL と同じユーザー名
   command -v duck      # /usr/local/bin/duck
   command -v s1        # /usr/local/bin/s1
   s1 project list      # プロジェクトの一覧
   ```

接続後のユーザーは WSL のユーザー名（`remoteUser`）、作業フォルダーは `/robo-dev-env` です。初回の接続時に、C/C++、Python、CMake Tools の拡張機能が自動で入ります。ホストの拡張機能を引き継ぐ設定も、同じ README にあります。

既存の desktop に `/robo-dev-env` が無い場合（古い版で起動したコンテナ）は、KDE の作業を保存してから、WSL のリポジトリ直下で次を実行し、接続し直してください。

```bash
dev-env/scripts/workspace --profile gui up -d --no-deps --force-recreate desktop
```

### コンテナと WSL のフォルダーの対応

| コンテナ | WSL 側 |
|---|---|
| `/robo-dev-env` | リポジトリ直下 |
| `/robo-dev-env/dev-env` | `dev-env/` |
| `/robo-dev-env/workspace` | 作業領域（自分のアプリ、学習、結果、設定）。場所は [作業データの置き場所](../docs/MD/Technical/Environment/20-workspace-data.md) |
| `/sdk` | `sdk/`（編集可） |
| `/samples` | `samples/`（読み取り専用） |

## VS Code のタスク

**ターミナル → タスクの実行** から次のタスクを選べます。定義は `.vscode/tasks.json` です。実行時に機種（Microduck は `duck`、RoboMaster S1 は `s1`）と名前を尋ねられます。

| タスク | 実行するコマンド |
|---|---|
| App · New C++ project | `project new 名前` |
| App · List projects | `project list` |
| App · Build for SIM | `project build 名前 --sim` |
| App · Build and run SIM | `sim 名前` |
| App · Build and run SIM with Lichtblick | `sim 名前 --live` |
| Training · New package | `project new 名前 --training` |
| Training · Train package | `train 名前` |
| SDK · Show settings | `config` |
| SDK · Unit tests | `/sdk/test` |
| Microduck · Build sample for SIM | `/sdk/build /samples/microduck-app --target sil` |

アプリの作り方と編集するファイルは [C++ アプリを作って SIM で試す](../docs/MD/User/quickstart.md)、学習用プロジェクトの入出力は [YAML で信号を選ぶ](../docs/MD/User/signals.md) にあります。タスクは SDK を絶対パス（`/sdk/${input:robot}`）で呼びます。Linux には別の `duck` コマンドがあるため、ホストの PATH は変更しません。

## 起動済みコンテナを直接選ぶ場合

1. F1 → **Dev Containers: Attach to Running Container...** で、手順 1 で表示された名前を選びます。
2. **ファイル → フォルダーを開く** で `/robo-dev-env` を指定します。
3. root で接続された場合は、F1 → **Dev Containers: Open Container Configuration File** を開き、`"remoteUser"` に WSL の `id -un` の結果を、`"workspaceFolder"` に `"/robo-dev-env"` を設定して接続し直します。root で作ったファイルは WSL 側から編集できないことがあります。

## うまくいかないとき

| 症状 | 確認すること |
|---|---|
| コンテナが一覧に出ない | WSL のターミナルで `docker context show` と `docker ps` を実行し、GUI を起動したときと同じ Docker に接続しているか |
| Reopen in Container で失敗する | WSL で `./dev-env/scripts/run-dev status` を実行し、desktop が起動しているか。止まっていれば `run-dev gui` |
| Windows から WSL の共有パスを直接開いた | 左下の接続表示が **WSL** か。違う場合は手順 2 からやり直す |

次は [S1 アプリ・学習プロジェクトの作成](../docs/MD/User/RoboMaster-S1/02-project.md) または [Microduck の開発ガイド](../docs/MD/User/Microduck/00-start.md) に進みます。

参考にした Microsoft の手順は [Dev Containers](https://code.visualstudio.com/docs/devcontainers/containers) と [起動中のコンテナへの接続](https://code.visualstudio.com/docs/devcontainers/attach-container) です。
