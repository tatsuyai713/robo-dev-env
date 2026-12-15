# Windows の VS Code から WSL の開発コンテナに接続する

Windows に VS Code と Microsoft の **WSL**、**Dev Containers** 拡張機能を入れます。Docker は GUI を起動した WSL ディストリビューションから操作します。Docker Desktop を使う場合は、そのディストリビューションの WSL Integration を有効にします。

## robo-dev-env から開く

すでに WSL の VS Code で `robo-dev-env` を開いている場合は手順 3 に進みます。初回は先に [GUI のセットアップ](README.md) を済ませてください。

1. GUI を起動した WSL のターミナルで次を実行します。保存先が異なる場合はパスを読み替えます。

   ```bash
   cd ~/repos/robo-dev-env
   docker ps --filter label=com.docker.compose.service=desktop --format '{{.Names}}'
   code .
   ```

2. Windows の VS Code 左下に **WSL: Ubuntu** などの表示が出ることを確認します。出ない場合は F1 → **WSL: Connect to WSL using Distro...** で同じディストリビューションを選び、上記の `robo-dev-env` を開きます。
3. F1 → **Dev Containers: Reopen in Container** を選びます。[リポジトリ直下の設定](../.devcontainer/devcontainer.json) が `dev-env/scripts/workspace` でサービスの起動を確認し、既存の desktop を再利用します。`dev-env/` だけを開いている場合は、**ファイル → フォルダーを開く** で親フォルダーの `robo-dev-env` を開いてください。
4. **ターミナル → 新しいターミナル** で確認します。

   ```bash
   pwd                  # /robo-dev-env
   whoami               # WSL と同じユーザー名が望ましい
   command -v duck      # /usr/local/bin/duck（旧イメージでは ~/.local/bin/duck）
   command -v s1        # /usr/local/bin/s1
   s1 project list      # 組み込みの smooth-01 も表示
   ```

エクスプローラーと新しい統合ターミナルは `/robo-dev-env` で開きます。直下に `dev-env/`、`sdk/`、`samples/` が並びます。SDK が使う `/workspace` は `/robo-dev-env/dev-env` と同じディレクトリです。

既存の desktop に `/robo-dev-env` がない場合は、KDE の作業を保存してから WSL のリポジトリ直下で `dev-env/scripts/workspace --profile gui up -d --no-deps --force-recreate desktop` を実行し、再接続してください。

| コンテナ | WSL 側 |
|---|---|
| `/robo-dev-env` | リポジトリ直下 |
| `/workspace` | `dev-env/` |
| `/workspace/artifacts/s1-projects` | `dev-env/artifacts/s1-projects/` |
| `/workspace/artifacts/s1-training-packages` | `dev-env/artifacts/s1-training-packages/` |
| `/workspace/artifacts/s1-training` | `dev-env/artifacts/s1-training/` |
| `/workspace/artifacts/microduck-projects` | `dev-env/artifacts/microduck-projects/` |
| `/workspace/artifacts/microduck-training-packages` | `dev-env/artifacts/microduck-training-packages/` |
| `/workspace/artifacts/microduck-goal` | `dev-env/artifacts/microduck-goal/` |
| `/sdk` | `sdk/`（編集可） |
| `/samples` | `samples/`（読み取り専用） |

### VS Code のタスクで開発する

**ターミナル → タスクの実行** で **App · New C++ project** を選びます。機種は Microduck なら `duck`、RoboMaster S1 なら `s1` です。名前を入力し、[編集するファイル](docs/MD/User/quickstart.md) を保存したら **App · Build and run SIM** で同じ機種と名前を指定します。**App · List projects** は学習用を含む一覧を表示します。

学習用は **Training · New package** で作成します。これは `project new 名前 --training` に相当します。生成された [io.yaml](docs/MD/User/signals.md) を確認し、**Training · Train package** で同じ機種と名前を指定します。S1 の推論アプリはターミナルで `s1 project new mycontroller --from mytrain` と入力して作成します。`mytrain` は実際の学習名に置き換えます。

`duck` は Linux にも同名のツールがあるため、ホストの PATH は変更しません。上のタスクは SDK の絶対パスを使います。

ほかに SDK の単体テスト、Microduck サンプルの SIM ビルド、S1 プロジェクト一覧、S1 アプリの SIM ビルドを選択できます。S1 は作成済みアプリの名前を入力します。Microduck のビルド結果は KDE の **Robot Control Center → Microduck → App SIL** で `microduck_sample` を選んで実行できます。

## 起動済みコンテナを直接選ぶ場合

F1 → **Dev Containers: Attach to Running Container...** で手順 1 の docker ps で表示された名前（標準は `robot-dev-env-desktop-1`）を選びます。**ファイル → フォルダーを開く** で `/robo-dev-env` を指定します。

Attach で root になる場合は、F1 → **Dev Containers: Open Container Configuration File** で `"remoteUser": "tatsuyai"`（WSL の `id -un` の結果に変更）と `"workspaceFolder": "/robo-dev-env"` を設定し、接続し直します。root で生成すると WSL 側から編集できないことがあります。

コンテナが一覧にない場合は WSL ウィンドウのターミナルで `docker context show` と `docker ps` を確認し、起動時と同じ Docker に接続してください。Windows から直接 WSL の共有パスを開いた場合も左下の接続表示を確認します。

次は [S1 アプリ・学習・推論の作成](docs/MD/User/RoboMaster-S1/02-project.md) に進みます。

参考にした Microsoft の手順は [Dev Containers](https://code.visualstudio.com/docs/devcontainers/containers) と [起動中のコンテナへの接続](https://code.visualstudio.com/docs/devcontainers/attach-container) です。
