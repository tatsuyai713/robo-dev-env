# 04　クロスコンパイル（Android）

この章では、PC で Android 向け（RoboMaster S1 と Android ARM64）にビルドする仕組みと、使うイメージ、ABI と API の組み合わせを説明します。対象は、S1 のアプリのビルドの中身を知りたい開発者と、LWRCL の Android イメージを更新する配布担当者です。S1 のアプリを作って配る手順は [RoboMaster S1 開発ガイド](../../User/RoboMaster-S1/00-start.md)、Yocto（Microduck）のクロスビルドは [lwrcl の Yocto SDK と実行環境](../Microduck/11-lwrcl-yocto.md) にあります。

## 使うイメージ

LWRCL（ROS 2 互換の C++ 通信ライブラリ）の Android 版は、ビルド済みのイメージとして GHCR（`ghcr.io/tatsuyai713`）から取得します。`run-dev setup` と `setup-android` が `./dev-env/scripts/setup-s1-lwrcl --api 19`（中身は `android-sdk ensure`）で確認し、ローカルに固定タグが無ければ取得します。

| GHCR パッケージ | 役割 | ローカルの別名 |
|---|---|---|
| `lwrcl-android-sdk` | PC でのクロスコンパイル用。NDK、ヘッダー、リンク用ライブラリ | `robot-dev-s1:ndk-r23c`、`robot-dev-android:ndk-r28c` |
| `lwrcl-android` | 機体への配布用。ARMv7 と ARM64 の共有ライブラリと `SHA256SUMS` | — |

タグは `armv7-api19-r23c-arm64-api31-r28c-コミット7桁-shm1` の形で、[lwrcl-android.rev](../../../../dev-env/config/lwrcl-android.rev) に書いた LWRCL のコミットから [android-sdk](../../../../dev-env/scripts/android-sdk) が組み立てます。現在は `93bdaaa` です。`shm1` は S1 用の共有メモリ対応版を表します。

| 実行先 | ABI | Android API | NDK |
|---|---|---|---|
| RoboMaster S1（L1860） | armeabi-v7a | 19 | r23c |
| Android ARM64 | arm64-v8a | 31 | r28c |

`./dev-env/scripts/android-sdk` のサブコマンドは次のとおりです。

| サブコマンド | 処理 |
|---|---|
| `ensure`（既定） | 2 つのイメージが無ければ取得し、`check` と同じ検査と展開を行って、ローカルの別名を付ける |
| `pull` | 2 つのイメージを取得し直し、`ensure` と同じ処理を行う |
| `check` | イメージのラベル（LWRCL のコミット、API 19 と 31）、両 ABI のライブラリ、ELF に記録された API、S1 用の Zenoh SHM 関数を検査し、配布用の `/runtime` を `dev-env/artifacts/android-runtime/` に展開してチェックサムを照合 |
| `name`、`runtime-name` | 2 つのイメージのタグを表示 |

取得に失敗した場合は、タグの公開状況と読み取り権限を確認します。非公開の場合は `docker login ghcr.io` でログインします。

## S1 のアプリのビルドと配布

`s1 project build` は SDK のイメージでアプリをコンパイルし、実行に必要な共有ライブラリを展開済みの配布用イメージから選び、チェックサムとリンク時のライブラリの一致を確かめます。`s1 project deploy` は、実行ファイルと選んだライブラリを Wi-Fi で機体に送ります（[S1 の Wi-Fi 配布と機体内実行](../RoboMaster-S1/12-s1-deployment.md)）。機体の Android OS はそのまま使い、機体上で Docker は動かしません。

S1 の機体内では Zenoh の共有メモリ（SHM）を使い、機体外の PC へは TCP で配信します。S1 向けのビルドでは、Zenoh の共有メモリ実装を Android API 19 に移植しています。機体には POSIX の `shm_open` がないため、tmpfs 上のファイルを mmap します。移植はイメージのビルド中に行い、サブモジュールの作業ツリーは変えません。

LWRCL を更新したときは、SDK イメージと配布用イメージを同じ版にそろえ、ユーザーアプリも再ビルドして配り直します。

## Android ARM64 の診断ノード

Android ARM64（NDK r28c、API 31、`arm64-v8a`）向けには、LWRCL の Zenoh 診断ノードを `android` サービス（プロファイル `cross`）でビルドできます。`dev-env` で実行します。

```bash
./scripts/android-sdk ensure
./scripts/workspace --profile cross run --rm --pull never android
file artifacts/container-build/android/robot_diagnostic
```

KDE の端末では、`/robo-dev-env/dev-env` で `./scripts/build-native android`（Native IPC 版は `android-native`）を実行しても同じものを作れます。ARMv7 と ARM64 を選べる Native のビルドと ADB での転送は [lwrcl の Yocto SDK と実行環境](../Microduck/11-lwrcl-yocto.md) にあります。

診断ノードを動かすには、同じ ABI の依存共有ライブラリと、到達できる開発用の Zenoh ルーターが必要です。Compose のルーターは外部に公開していません。配置と動作確認は LWRCL の [Android 手順](https://github.com/tatsuyai713/lwrcl/blob/93bdaaad8da32accb22b84407338935960923392/README_JA.md) を参照してください。NDK の利用条件は [Android NDK](https://developer.android.com/ndk/downloads) で確かめられます。

## イメージを更新する（配布担当者）

LWRCL を新しいコミットに上げたときの、Android イメージの作成、検査、公開の手順は [16　LWRCL のイメージを作って公開する](16-lwrcl-images.md) の「3　Android のイメージ」にあります。使うスクリプトは次のとおりです。

| スクリプト | 処理 |
|---|---|
| `build-android-sdk` | SDK と配布用の 2 つのイメージを作る。サブモジュールと `lwrcl-android.rev` が違うか、サブモジュールに未コミットの変更があると止まる |
| `build-android-runtime` | SDK イメージから配布用イメージだけを作り直す |
| `push-android-sdk [--dry-run] [--resume]` | `android-sdk check` の後、固定タグと `latest` を 2 つのパッケージに送る。`--dry-run` は送らずにコマンドを表示、`--resume` は公開済みの SDK を飛ばして再開 |
