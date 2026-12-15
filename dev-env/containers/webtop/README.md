# Robot 開発用 Webtop

[tatsuyai713/kde-selkies-webtop-devcontainer](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) の公開イメージを土台にします。通常のセットアップでは、上流リポジトリのクローンや Webtop 自体のビルドは不要です。

このディレクトリには Robot 用の Dockerfile、デスクトップ項目、コンテナ操作、USB、Chrome 起動、ログイン認証の調整と [GPL-3.0 ライセンス](LICENSE) を残しています。Selkies・Mesa・Xvfb のパッチ、PixelFlux の wheel、WSL カーネルのビルド用ファイルは[上流のソース](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/tree/9f4b9cfbb3f69eed1f201d4bc2aa0d517be3e301/files)で管理します。

## GUI イメージ

上流の KDE と同じように、共通イメージを配布しておき、ユーザー用イメージは利用者の PC で作ります。このページのコマンドは、`sdk/` と `dev-env/` が並ぶリポジトリ直下で実行します。

| 段階 | 内容 | 配布先 |
|---|---|---|
| 上流 Webtop | `ghcr.io/tatsuyai713/webtop-kde-base-amd64-u24.04:1.2.0` | GHCR から取得 |
| Robot KDE 共通層 | `files/robot-kde.base.dockerfile` で日本語入力、USB、ROS 2、Zenoh、Android NDK、シミュレーション環境を追加 | ローカルまたは GHCR |
| ユーザー層 | `files/linuxserver-kde.user.dockerfile` でユーザー名、UID・GID、ホーム、表示言語、認証情報、手元の SDK とランチャーを追加 | ローカル限定 |

利用者の PC では、セットアップがローカルにある共通イメージを優先して使います。ローカルになければ `ghcr.io/tatsuyai713/robot-kde-base:1.0.0` を取得し、取得できなければローカルで構築します。イメージが非公開の場合は、先に `docker login ghcr.io` を実行しておいてください。

```bash
./dev-env/scripts/run-dev setup
./dev-env/scripts/run-dev gui
```

別のイメージを使うときは、`ROBOT_DESKTOP_BASE_IMAGE` に指定します。このように明示したイメージを取得できなかった場合は、そこで処理を止めます。ほかの Compose サービスは、この指定に関係なく通常どおり構築します。タグを更新するときは、新しいバージョンを指定して setup を実行し直してください。

管理者がローカルで共通層だけを作るには、`./dev-env/scripts/build-desktop-base` を実行します。ローカルで構築するときは `WEBTOP_BASE_IMAGE` で上流の KDE を変えられますが、公開するときは標準の上流 KDE を使います。次のコマンドは、GHCR へ公開する場合にだけ実行してください。OWNER は小文字で書きます。

```bash
docker login ghcr.io
./dev-env/scripts/build-desktop-base --push ghcr.io/OWNER/robot-kde-base:1.0.0
```

Webtop 自体を変更する場合は、[上流のビルド手順](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/blob/9f4b9cfbb3f69eed1f201d4bc2aa0d517be3e301/README_ja.md) に従ってベースイメージを作成します。作成したタグを指定し、Robot KDE 共通層とユーザー層を順に作り直します。

```bash
WEBTOP_BASE_IMAGE=my-webtop:local ./dev-env/scripts/build-desktop-base
./dev-env/scripts/run-dev setup
```

共通層のビルドには、作業ツリーから依存リストと ROS 起動スクリプトだけを渡します。一方、ユーザー用の `robot-dev-desktop:kde` には Web ログイン用の PBKDF2-HMAC-SHA256 ハッシュとセッション鍵が含まれるので、公開しないでください。旧方式のイメージは `run-dev setup` で再ビルドします。

Chrome は独立した browser サービスで動かし、KDE の X11 に表示します。Lichtblick のアイコンには MCAP Navigator の同梱アセットを、Isaac Sim のアイコンには NVIDIA の同梱アセットを使っています。MuJoCo と Docker のアイコンは、それぞれ [MuJoCo](https://github.com/google-deepmind/mujoco/tree/main/doc/_static/favicons) と [Docker Docs](https://github.com/docker/docs/tree/main/static/assets/images) が公開しているものです。
