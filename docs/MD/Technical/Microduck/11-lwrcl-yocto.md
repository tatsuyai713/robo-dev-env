# 11　lwrcl の Yocto SDK と実行環境

## イメージを準備する

```bash
./dev-env/scripts/run-dev lwrcl-yocto setup
./dev-env/scripts/run-dev lwrcl-yocto test
```

この準備は、通常の `run-dev setup` と `setup --headless` にも組み込んであります。個別の setup を実行しても、KDE のパスワードとホスト証明書は変わりません。セットアップには次の 2 イメージが必要です。同じタグとプラットフォームのイメージがローカルにあれば再利用し、なければ GHCR から取得します。使用したイメージの ID と、取得時のダイジェストがあればその値を `dev-env/artifacts/lwrcl-images.txt` に保存します。

| GHCR イメージ | 用途 |
|---|---|
| `ghcr.io/tatsuyai713/lwrcl-yocto-sdk:wrynose-c6e3a5c` | linux/amd64 上で動く Yocto SDK、CMake、Ninja、Cortex-A57 用 sysroot |
| `ghcr.io/tatsuyai713/lwrcl-yocto:wrynose-c6e3a5c` | linux/arm64 実行環境、lwrcl、RouDi |

GHCR が `unauthorized` を返したら、表示されたタグとパッケージの読み取り権限を確認してください。非公開パッケージの場合は、読み取り権限のあるアカウントで `docker login ghcr.io` を実行してからセットアップを再実行します。

別の版を使うときは、個別 setup の前に `export LWRCL_YOCTO_TAG=latest` のようにタグを設定します。実行用イメージには、ローカルの `robot-dev-lwrcl:yocto` タグが付きます。アプリのビルドや起動のときには pull しません。SSD、BitBake の作業ディレクトリ、手動での SDK 展開は要りません。

公開 SDK に Zenoh C++ とスタンドアロン CDR が入っていない場合は、[派生イメージ](../../../../dev-env/containers/LwrclYocto.Dockerfile)のビルドで補います。このビルドは、Zenoh C のバージョンが一致することを確かめたうえで、ネイティブ環境の C++ ヘッダーと SDK 内の Cyclone DDS C++ ソースから ARM64 用の CDR を生成します。x86_64 の SIL は、ネイティブの lwrcl と Zenoh を使います。

## CMake プロジェクトをビルドする

```bash
./sdk/build samples/lwrcl --target yocto --backend cyclonedds
./dev-env/scripts/run-dev lwrcl-yocto cyclonedds status
```

どちらのコマンドでも、`native`、`fastdds`、`zenoh` を指定できます。[CMakeLists.txt](../../../../samples/lwrcl/CMakeLists.txt) では、`find_package(RobotSDK CONFIG REQUIRED)` と `RobotSDK::lwrcl`（`RobotSDK::rclcpp` の旧名で、同じターゲット）を使います。新しいアプリでは `RobotSDK::rclcpp` を使ってください。出力先は `dev-env/artifacts/bin/lwrcl/<backend>/` です。KDE の Robot Control Center では、`lwrcl-arm64` の Start でアプリを、`lwrcl-sdk` の Start で全方式の検証を実行できます。

ARM64 コンテナの中では、QEMU の CPU を Cortex-A57 に設定します。ホストの binfmt 設定は変更しません。Cyclone DDS には 512 MiB の共有メモリを設定し、同じコンテナで RouDi の準備が終わってから起動します。QEMU には IP_MULTICAST_IF の制限があるため、この経路では Cyclone DDS のマルチキャストを無効にし、iceoryx PSMX を有効にしています。そのため、外部の参加者をマルチキャストで自動検出することはできません。

test は 4 方式でビルドし、ARM64 で /microduck/status の publish 呼び出しが通ることを確かめます。Native では、同一プロセス内と別プロセス間の受信も検査します。ゼロコピーが成立しているかどうかまでは検査しません。なお、qemuarm64 の rootfs は、実機に書き込むファームウェアではありません。純正と独自構成の違いは、[制御方式の比較と選び方](05-microduck-control-workflows.md) にまとめてあります。

## Native を Linux、Yocto、Android で使う

`native` は、同じホストの中で動く実験的な通信方式です。ROS 2 の別ノードや別の機体と直接通信する場合は、Zenoh などを選んでください。既定のバックエンドは Zenoh です。

Yocto の Native は、GHCR の SDK と実行イメージに入っている `/opt/native-libs` をそのまま使います。CMake でも単一の C++ ファイルでも、`liblwrcl_native.so`、Native 用の型ライブラリ、yaml-cpp、スタンドアロン CDR をリンクします。SDK と実行環境のイメージは、セットで更新してください。実機にも、対応する Native ランタイムが必要です。

Android では [GHCR のビルド済み SDK](../Environment/04-cross.md) を使います。Linux SIL では、`dev-env/vendor/lwrcl` のサブモジュールのコアを静的リンクし、Zenoh 用 SDK のメッセージ型と独立した CDR を再利用します。どの環境でも、Native に Zenoh ルーターは要りません。

コマンドはリポジトリ直下で実行します。初回は、Yocto と Android のセットアップを先に済ませてください。

```bash
./dev-env/scripts/run-dev lwrcl-yocto setup
./dev-env/scripts/run-dev s1 setup
./dev-env/scripts/check-lwrcl
```

検証コマンドは SIL の Native 受信テスト、Yocto の 4 方式、Android の Native と Zenoh の両 ABI のビルド、S1 の ABI 選択テストを実行します。端末への転送は行いません。

```bash
./sdk/build samples/lwrcl --target sil --backend native
./sdk/build samples/lwrcl --target yocto --backend native
./dev-env/scripts/run-dev lwrcl-yocto native status
./sdk/build lwrcl samples/lwrcl/status.cpp --backend native --name status_single
./dev-env/scripts/run-dev lwrcl-yocto native status_single
```

SIL の出力先は、ほかの方式と同じ `yocto/x86_64/` です。同じ名前でビルドすると、最後にビルドした方式のものが有効になります。診断ノードをビルドするときは、対応するコンテナの中で `./scripts/build-native native` または `./scripts/build-native android-native` を実行します。

### Android ARMv7 は API 19、ARM64 は API 31

```bash
./sdk/build samples/lwrcl --target android --backend native --abi arm64-v8a
s1 devices
# SERIAL に接続済みの端末番号を指定
S1_LWRCL_BACKEND=native s1 deploy "$SERIAL" status
S1_LWRCL_BACKEND=native s1 check "$SERIAL" status
S1_LWRCL_BACKEND=native s1 exec "$SERIAL" status
```

ARMv7 向けには `--abi armeabi-v7a` を指定します。両方の ABI に対応した端末で ARMv7 を選ぶ場合は、転送から実行まで `S1_LWRCL_ABI=armeabi-v7a` も設定してください。KDE の S1 メニューでは、Deploy、Verify、Run のそれぞれで Native LWRCL を選べます。

成果物は `dev-env/artifacts/bin/s1/native-<ABI>/` にあります。手動で転送する場合は、実行ファイルと隣の `lib/` を一緒に配置してください。Android では抽象 Unix ソケットを使い、同じ UID の送信元を受け付けます。各プロセスには同じ `LWRCL_IPC_DIR` を設定し、値には書き込める短い絶対パスを使います。SDK 経由で実行する場合は、`/data/local/tmp/robot-sdk/ipc` が設定されます。別プロセス間の通信を確かめるには、同じディレクトリで `./status --receive` を起動し、5 秒以内に `./status --send` を実行します。
