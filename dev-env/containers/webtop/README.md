# Robot 開発用 Webtop

[tatsuyai713/kde-selkies-webtop-devcontainer](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) のコミット `9f4b9cfbb3f69eed1f201d4bc2aa0d517be3e301` から、ビルドに必要な `files/` と [GPL-3.0 ライセンス](LICENSE) を取り込んでいます。本リポジトリの変更はこのディレクトリで管理します。

## GUI イメージ

上流 KDE と同じく、共通イメージを配布し、利用者の PC でユーザー用イメージを作ります。以下のコマンドは、`sdk/` と `dev-env/` が並ぶリポジトリ直下で実行します。

| 段階 | 内容 | 配布先 |
|---|---|---|
| 上流 Webtop | `ghcr.io/tatsuyai713/webtop-kde-base-amd64-u24.04:1.2.0` | GHCR から取得 |
| Robot KDE 共通層 | `files/robot-kde.base.dockerfile` で日本語入力、USB、ROS 2、Zenoh、Android NDK、シミュレーション環境を追加 | ローカルまたは GHCR |
| ユーザー層 | `files/linuxserver-kde.user.dockerfile` でユーザー名、UID・GID、ホーム、表示言語、認証情報、手元の SDK とランチャーを追加 | ローカル限定 |

**利用者**　セットアップはローカルの共通イメージを優先して使います。ローカルにない場合は `ghcr.io/tatsuyai713/robot-kde-base:1.0.0` を取得し、取得できなければローカルで構築します。非公開の場合は先に `docker login ghcr.io` を実行します。

```bash
./dev-env/scripts/run-dev setup
./dev-env/scripts/run-dev gui
```

別のイメージを使う場合は `ROBOT_DESKTOP_BASE_IMAGE` に指定できます。明示指定したイメージの取得に失敗した場合は処理を停止します。ほかの Compose サービスは従来どおり構築します。タグを更新するときは新しいバージョンを指定して setup を再実行します。

**管理者**　ローカルで共通層だけを作るには `./dev-env/scripts/build-desktop-base` を実行します。ローカル構築時は `WEBTOP_BASE_IMAGE` で上流 KDE を変更できます。公開時は標準の上流 KDE を使います。以下は GHCR へ公開する場合だけ実行します。OWNER は小文字にしてください。

```bash
docker login ghcr.io
./dev-env/scripts/build-desktop-base --push ghcr.io/OWNER/robot-kde-base:1.0.0
```

共通層のビルドには依存リストと ROS 起動スクリプトだけを作業ツリーから渡します。**ユーザー用の `robot-dev-desktop:kde` は認証用ハッシュを含むため、公開しないでください。**

Chrome は独立した browser サービスで実行し、KDE の X11 に表示します。Lichtblick のアイコンは MCAP Navigator、Isaac Sim は NVIDIA の同梱アセットを使います。MuJoCo と Docker のアイコンは [MuJoCo](https://github.com/google-deepmind/mujoco/tree/main/doc/_static/favicons) と [Docker Docs](https://github.com/docker/docs/tree/main/static/assets/images) の公開アイコンです。
