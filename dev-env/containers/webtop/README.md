# Robot 開発用 Webtop（KDE）イメージの構成と配布

この文書は、ブラウザから使う KDE デスクトップ（desktop サービス）と Chrome（browser サービス）のイメージの構成、共通イメージの選び方と公開手順、NVIDIA GPU による動画復号の確認方法をまとめたものです。対象は開発環境の保守担当者と、GPU 描画の不具合を調べる人です。通常の利用者は `./dev-env/scripts/run-dev setup` を実行するだけで、ここの作業は要りません。

土台は [tatsuyai713/kde-selkies-webtop-devcontainer](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer)（Webtop。KDE を Selkies でブラウザへ配信するコンテナ）の公開イメージです。通常のセットアップでは、上流リポジトリのクローンや Webtop 自体のビルドは要りません。このディレクトリには、Robot 用の Dockerfile、デスクトップ項目、コンテナ操作、USB、Chrome の起動、ログイン認証の調整と [GPL-3.0 ライセンス](LICENSE) を置いています。Selkies・Mesa・Xvfb のパッチ、PixelFlux の wheel、WSL カーネルのビルド用ファイルは [上流のソース](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/tree/9f4b9cfbb3f69eed1f201d4bc2aa0d517be3e301/files) で管理しています。

## イメージの 3 層

| 層 | 内容 | 置き場所 |
|---|---|---|
| 上流 Webtop | `ghcr.io/tatsuyai713/webtop-kde-base-amd64-u24.04:1.2.0` | GHCR から取得 |
| Robot KDE 共通層 | [files/robot-kde.base.dockerfile](files/robot-kde.base.dockerfile)。日本語入力、USB、ROS 2、Zenoh、LWRCL、Android NDK、シミュレーション環境を追加。ラベル `io.robot-dev.desktop.role=base` | ローカルの `robot-dev-desktop-base:local`、または GHCR の `ghcr.io/tatsuyai713/robot-kde-base:1.0.1` |
| ユーザー層 | [files/linuxserver-kde.user.dockerfile](files/linuxserver-kde.user.dockerfile)。ユーザー名、UID・GID、ホーム、表示言語、Web ログインの認証情報、手元の SDK とランチャー（`/usr/local/bin/s1`、`robot`、`duck`）を追加 | ローカル限定の `robot-dev-desktop:kde` |

ユーザー層には Web ログイン用の PBKDF2-HMAC-SHA256 ハッシュとセッション鍵が入るので、公開しないでください。共通層のビルドには、作業ツリーから依存リストと ROS の起動スクリプトだけを渡します。

### 共通層の選び方

`run-dev setup`（[desktop-base.sh](../../scripts/desktop-base.sh)）は次の順に共通層を決めます。

1. `ROBOT_DESKTOP_BASE_IMAGE` が指定されていれば、そのイメージ。取得できなければ止まります
2. ローカルの `robot-dev-desktop-base:local`
3. ローカルまたは GHCR の `ghcr.io/tatsuyai713/robot-kde-base:1.0.1`
4. どれも無ければ `build-desktop-base` でローカルに構築

GHCR のパッケージが非公開の場合は、先に `docker login ghcr.io` を実行します。タグを更新するときは、新しいタグを `ROBOT_DESKTOP_BASE_IMAGE` に指定して setup をやり直します。

## 共通層を作って公開する（保守担当者）

リポジトリ直下で実行します。ローカルで共通層だけを作る場合です。

```bash
./dev-env/scripts/build-desktop-base
```

`WEBTOP_BASE_IMAGE` で上流の KDE イメージを変えられます。GHCR に公開するときは標準の上流イメージだけが使えます（別のイメージを指定すると止まります）。OWNER は小文字で書きます。

```bash
docker login ghcr.io
./dev-env/scripts/build-desktop-base --push ghcr.io/OWNER/robot-kde-base:1.0.1
```

Webtop 自体を変更する場合は、[上流のビルド手順](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/blob/9f4b9cfbb3f69eed1f201d4bc2aa0d517be3e301/README_ja.md) でベースイメージを作り、そのタグを指定して共通層とユーザー層を順に作り直します。

```bash
WEBTOP_BASE_IMAGE=my-webtop:local ./dev-env/scripts/build-desktop-base
./dev-env/scripts/run-dev setup
```

## Chrome（browser サービス）

Chrome は KDE とは別の browser サービスで動かし、KDE の X11 に表示します。名前空間サンドボックスと専用の seccomp を有効にし、Docker ソケットは渡しません。詳しくは [18　開発環境の設定](../../../docs/MD/Technical/Environment/18-workspace-details.md) の「ブラウザの分離」を見てください。

| 条件 | browser のイメージと WebGL |
|---|---|
| NVIDIA GPU なし、または `ROBOT_BROWSER_GPU=software` | `robot-dev-desktop:kde`。ANGLE の SwiftShader（CPU） |
| Docker が NVIDIA GPU を公開している（`ROBOT_BROWSER_GPU=auto` の既定） | `robot-dev-browser:nvidia`。ANGLE の Vulkan。X11 への合成は CPU |

`robot-dev-browser:nvidia` は、gui の起動時またはセットアップ時に [build-browser-nvidia](../../scripts/build-browser-nvidia) が作ります。共通層が古い場合も、[上流 Webtop の NVDEC ビルド](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer/commit/8e5ebede69051f1c697d6c843303c38e8374240e) からドライバーを取り込みます。初回はネット接続が必要です。

アイコンの出典: Lichtblick のアイコンは MCAP Navigator の同梱アセット、Isaac Sim のアイコンは NVIDIA の同梱アセットです。MuJoCo と Docker のアイコンは、それぞれ [MuJoCo](https://github.com/google-deepmind/mujoco/tree/main/doc/_static/favicons) と [Docker Docs](https://github.com/docker/docs/tree/main/static/assets/images) が公開しているものです。

## NVIDIA の動画復号を確認する

### Lichtblick の NVDEC 経路（Linux・WSL2）

NVIDIA 用の browser に Linux の `/dev/nvidiactl` または WSL2 の `/dev/dxg` がある場合、コンテナ内の `127.0.0.1:19574` で復号サービス（[nvdec.py](../../../sdk/observation/nvdec.py)）が起動します。KDE の Chrome で開いた Lichtblick と MCAP Navigator は、低遅延 H.264（Annex B、8 bit、1 メッセージ 1 フレーム）の復号にこのサービスを使います。映像はコンテナ内で NV12 に変換して Chrome に返します。フレームの並べ替えが必要な場合や復号に失敗した場合は、次のキーフレームから WebCodecs に切り替えます。

```bash
./dev-env/scripts/check-browser-gpu --lichtblick
```

このコマンドはテスト映像（30 フレーム）を生成して復号サービスを確認します。再生中に確かめるには、Chrome の開発者ツールの Network で `19574` を検索し、POST が 200 を返し続けることを見ます。この経路は Chrome 内蔵の復号器を通らないため、`chrome://media-internals` には NVDEC と表示されません。URL にクエリーパラメーター `noNvdec=1` を付けると、WebCodecs だけで比較できます。

### ネイティブ Linux の VA-API

8 ビット H.264 のファイルをホストの `dev-env/artifacts/video.h264` に置き、GUI の起動後にリポジトリ直下で実行します。機体は要りません。

```bash
./dev-env/scripts/check-browser-gpu /robo-dev-env/dev-env/artifacts/video.h264
```

`NVDEC frames=` の後に正の枚数が出れば、コンテナ内で VA-API を介して NVIDIA の復号器を使えています。引数なしで実行すると、Chrome の GPU プロセスが NVIDIA デバイスを開いているかを確認します（先に KDE で Lichtblick か MCAP Navigator を開いておきます）。

WebCodecs に切り替わった後、または `noNvdec=1` で再生中は、Chrome の別タブで `chrome://media-internals` を開き、`WebCodecs::VideoDecoder` の `kIsPlatformVideoDecoder` と `kVideoDecoderName` を確認します。DRI3 のない Xvfb では Chrome がハードウェア復号を選べず、`false` と `FFmpegVideoDecoder` が表示される場合があります。このときは CPU で復号しています。
