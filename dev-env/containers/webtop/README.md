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

利用者の PC では、セットアップがローカルにある共通イメージを優先して使います。ローカルになければ `ghcr.io/tatsuyai713/robot-kde-base:1.0.1` を取得し、取得できなければローカルで構築します。イメージが非公開の場合は、先に `docker login ghcr.io` を実行しておいてください。

```bash
./dev-env/scripts/run-dev setup
./dev-env/scripts/run-dev gui
```

別のイメージを使うときは、`ROBOT_DESKTOP_BASE_IMAGE` に指定します。このように明示したイメージを取得できなかった場合は、そこで処理を止めます。ほかの Compose サービスは、この指定に関係なく通常どおり構築します。タグを更新するときは、新しいバージョンを指定して setup を実行し直してください。

管理者がローカルで共通層だけを作るには、`./dev-env/scripts/build-desktop-base` を実行します。ローカルで構築するときは `WEBTOP_BASE_IMAGE` で上流の KDE を変えられますが、公開するときは標準の上流 KDE を使います。次のコマンドは、GHCR へ公開する場合にだけ実行してください。OWNER は小文字で書きます。

```bash
docker login ghcr.io
./dev-env/scripts/build-desktop-base --push ghcr.io/OWNER/robot-kde-base:1.0.1
```

Webtop 自体を変更する場合は、[上流のビルド手順](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/blob/9f4b9cfbb3f69eed1f201d4bc2aa0d517be3e301/README_ja.md) に従ってベースイメージを作成します。作成したタグを指定し、Robot KDE 共通層とユーザー層を順に作り直します。

```bash
WEBTOP_BASE_IMAGE=my-webtop:local ./dev-env/scripts/build-desktop-base
./dev-env/scripts/run-dev setup
```

共通層のビルドには、作業ツリーから依存リストと ROS 起動スクリプトだけを渡します。一方、ユーザー用の `robot-dev-desktop:kde` には Web ログイン用の PBKDF2-HMAC-SHA256 ハッシュとセッション鍵が含まれるので、公開しないでください。旧方式のイメージは `run-dev setup` で再ビルドします。

Chrome は独立した browser サービスで動かし、KDE の X11 に表示します。Lichtblick のアイコンには MCAP Navigator の同梱アセットを、Isaac Sim のアイコンには NVIDIA の同梱アセットを使っています。MuJoCo と Docker のアイコンは、それぞれ [MuJoCo](https://github.com/google-deepmind/mujoco/tree/main/doc/_static/favicons) と [Docker Docs](https://github.com/docker/docs/tree/main/static/assets/images) が公開しているものです。

## NVIDIA の動画復号を確認する

Linux amd64 の NVIDIA 環境では、セットアップ時にブラウザ用の `robot-dev-browser:nvidia` を作成します。既存の共通 KDE イメージを使う場合も、[上流 Webtop の NVDEC ビルド](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/commit/8e5ebede69051f1c697d6c843303c38e8374240e) からドライバーを取り込みます。初回の取得にはネット接続が必要です。ソフトウェア描画を選んだ場合はこのビルドを省略します。

### Linux・WSL2 の NVIDIA と Lichtblick

NVIDIA の browser サービスに Linux の `/dev/nvidiactl` または WSL2 の `/dev/dxg` がある場合、コンテナ内の `127.0.0.1:19574` で NVDEC を起動します。KDE の Chrome で開いた Lichtblick と MCAP Navigator が、低遅延 H.264（Annex B、8 bit、1 メッセージ 1 フレーム）の復号に使用します。映像はコンテナ内で NV12 に変換して Chrome に返します。フレームの並べ替えが必要な場合や復号に失敗した場合は、次のキーフレームから WebCodecs を使います。

```bash
./dev-env/scripts/check-browser-gpu --lichtblick
```

このコマンドはテスト映像を生成して復号サービスを確認します。実際の再生中は Chrome 開発者ツールの Network で `19574` を検索し、POST が継続して 200 を返すことを確認してください。この経路は Chrome 内蔵の復号器を通らないため、`chrome://media-internals` には NVDEC と表示されません。URL にクエリーパラメーター `noNvdec=1` を追加すると、WebCodecs のみで比較できます。

### ネイティブ Linux の VA-API

手元の 8 ビット H.264 ファイルをホストの `dev-env/artifacts/video.h264` に置き、GUI 起動後にホストのリポジトリ直下で次を実行します。機体との接続は不要です。

```bash
./dev-env/scripts/check-browser-gpu /robo-dev-env/dev-env/artifacts/video.h264
```

`NVDEC frames=` の後に正の枚数が出れば、コンテナ内で VA-API を介して NVIDIA の復号器を使えています。引数なしの場合は Chrome の描画デバイスを確認します。

WebCodecs への切り替え後、または `noNvdec=1` での動画再生中は Chrome の別タブで `chrome://media-internals` を開き、対象の `WebCodecs::VideoDecoder` の `kIsPlatformVideoDecoder` と `kVideoDecoderName` を確認します。DRI3 のない Xvfb では Chrome がハードウェア復号を選べず、`false` と `FFmpegVideoDecoder` が表示される場合があります。このときは CPU で復号しています。
