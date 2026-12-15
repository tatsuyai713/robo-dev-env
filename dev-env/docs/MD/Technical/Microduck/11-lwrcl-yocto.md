# 11　GHCR 版 lwrcl Yocto 開発環境

## イメージを準備する

```bash
./dev-env/scripts/run-dev lwrcl-yocto setup
./dev-env/scripts/run-dev lwrcl-yocto test
```

通常の `run-dev setup` と `setup --headless` にも組み込んでいます。個別 setup は KDE のパスワードとホスト証明書を変更しません。セットアップ時に次の 2 イメージを pull し、取得したダイジェストを `dev-env/artifacts/lwrcl-images.txt` に保存します。

| GHCR イメージ | 用途 |
|---|---|
| `ghcr.io/tatsuyai713/lwrcl-yocto-sdk:latest` | linux/amd64 上で動く Yocto SDK、CMake、Ninja、Cortex-A57 用 sysroot |
| `ghcr.io/tatsuyai713/lwrcl-yocto:latest` | linux/arm64 実行環境、lwrcl、RouDi |

同一版に固定するには個別 setup の前に `export LWRCL_YOCTO_TAG=wrynose-10c7496` を設定します。実行用イメージにはローカルの `robot-dev-lwrcl:yocto` タグを付けます。アプリのビルド・起動時は pull しません。SSD、BitBake 作業ディレクトリ、手動の SDK 展開は不要です。

公開 SDK に Zenoh C++ とスタンドアロン CDR がない場合、[派生イメージ](../../../../containers/LwrclYocto.Dockerfile)のビルドで Zenoh C のバージョン一致を確認し、ネイティブ環境の C++ ヘッダーと SDK 内の Cyclone DDS C++ ソースから ARM64 用 CDR を生成します。x86_64 の SIL はネイティブの lwrcl と Zenoh を使用します。

## CMake プロジェクトをビルドする

```bash
./sdk/build samples/lwrcl --target yocto --backend cyclonedds
./dev-env/scripts/run-dev lwrcl-yocto cyclonedds status
```

両コマンドで `native`、`fastdds`、`zenoh` も指定できます。[CMakeLists.txt](../../../../../samples/lwrcl/CMakeLists.txt) では `find_package(RobotSDK CONFIG REQUIRED)` と `RobotSDK::lwrcl` を使用します。出力先は `dev-env/artifacts/bin/lwrcl/<backend>/` です。KDE の Robot Control Center では `lwrcl-arm64` の Start からアプリを、`lwrcl-sdk` の Start から全方式の検証を実行できます。

ARM64 コンテナ内では QEMU の CPU を Cortex-A57 に設定します。ホストの binfmt 設定には触れません。Cyclone DDS は 512 MiB の共有メモリを設定し、同一コンテナで RouDi が準備完了してから起動します。QEMU の IP_MULTICAST_IF 制限により、この経路では Cyclone DDS のマルチキャストを無効にし、iceoryx PSMX を有効にします。外部参加者のマルチキャスト自動検出は使えません。

test は 4 方式でビルドし、ARM64 で /microduck/status の publish 呼び出しを確認します。Native では同一プロセス内と別プロセス間の受信も検査します。ゼロコピーの成立までは検査しません。qemuarm64 の rootfs は実機に書き込むファームウェアではありません。純正と独自構成の違いは [Microduck 開発手順](06-microduck-app.md) にまとめています。

## Native を Linux、Yocto、Android で使う

`native` は同一ホスト内で動く実験的な通信方式です。ROS 2 の別ノードや別の機体と直接通信する場合は Zenoh などを選びます。既定のバックエンドは変えていません。

Yocto の Native は GHCR の SDK と実行イメージに収録された `/opt/native-libs` を直接使います。CMake と単一 C++ ファイルの両方で `liblwrcl_native.so`、Native 用の型ライブラリ、yaml-cpp、スタンドアロン CDR をリンクします。旧イメージから移行する場合は SDK と実行環境をセットで更新してください。実機にも対応する Native ランタイムが必要です。

Linux SIL と Android では `config/sources.lock` で固定したコアを静的リンクし、Zenoh 用 SDK のメッセージ型と独立した CDR を再利用します。どの環境でも Native に Zenoh ルーターは不要です。

リポジトリのルートで実行します。初回は Yocto と Android のセットアップを済ませてください。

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

SIL の出力先は既存の `yocto/x86_64/` と共通です。同名の場合は最後にビルドした方式が有効です。診断ノードのビルドは対応するコンテナ内で `./scripts/build-native native` または `./scripts/build-native android-native` を実行します。

### Android API 24 以上

```bash
./sdk/build samples/lwrcl --target android --backend native --abi arm64-v8a
./sdk/s1 devices
# SERIAL に接続済みの端末番号を指定
S1_LWRCL_BACKEND=native ./sdk/s1 deploy "$SERIAL" status
S1_LWRCL_BACKEND=native ./sdk/s1 check "$SERIAL" status
S1_LWRCL_BACKEND=native ./sdk/s1 exec "$SERIAL" status
```

ARMv7 は `--abi armeabi-v7a` を指定します。両 ABI 対応の端末で ARMv7 を選ぶ場合は転送から実行まで `S1_LWRCL_ABI=armeabi-v7a` も設定します。KDE の S1 メニューでは Deploy、Verify、Run の Native LWRCL を選べます。

成果物は `dev-env/artifacts/bin/s1/native-<ABI>/` にあります。手動転送では実行ファイルと隣の `lib/` を一緒に配置してください。Android では抽象 Unix ソケットを使い、同じ UID の送信元を受け付けます。各プロセスで同じ `LWRCL_IPC_DIR` を設定し、書き込める短い絶対パスを使います。SDK 経由の実行時は `/data/local/tmp/robot-sdk/ipc` を設定します。別プロセス間の確認は同じディレクトリで `./status --receive` を起動し、5 秒以内に `./status --send` を実行します。
