# 04　クロスコンパイル

[RoboMaster S1 ｜ Android C++ アプリの作成・Wi-Fi 転送・観測](../RoboMaster-S1/04-robomaster-s1.md)

KDE の中でビルドする場合は、ターミナルで `cd /robo-dev-env/dev-env` に移動してから `./scripts/build-native android` を実行します。この章の残りは、専用コンテナを使う場合の手順です。

## Android 版 LWRCL を GHCR から取得する

ホストのリポジトリ直下で実行します。S1 の通常セットアップとアプリのビルドでも同じイメージを確認します。

```bash
./dev-env/scripts/setup-s1-lwrcl --api 19
```

`./dev-env/scripts/run-dev setup` は次の 2 イメージを使います。ローカルに固定タグがなければ GHCR から取得します。

| GHCR パッケージ | 役割 |
|---|---|
| `lwrcl-android-sdk` | PC でのクロスコンパイル用。NDK、ヘッダー、リンク用ライブラリを収録 |
| `lwrcl-android` | 実機への配布用。ARMv7 と ARM64 の共有ライブラリ、チェックサムを収録 |

取得済みならそのまま再利用します。失敗した場合はタグの公開状況と読み取り権限を確認してください。非公開の場合は `docker login ghcr.io` でログインします。強制的に取得し直すには `./dev-env/scripts/android-sdk pull` を実行します。

| 実行先 | ABI | API | NDK |
|---|---|---|---|
| RoboMaster S1（L1860） | armeabi-v7a | 19 | r23c |
| Android ARM64 | arm64-v8a | 31 | r28c |

S1 の機体内では Zenoh の共有メモリ（SHM）を有効にし、機体外の PC へは TCP で配信します。PC で実機用イメージの /runtime を artifacts/android-runtime/ に展開します。`s1 project build` は SDK でアプリをコンパイルし、実行に必要な共有ライブラリを実機用イメージから選びます。チェックサムとリンク時のライブラリとの一致を確認します。`s1 project deploy` は実行ファイルと選んだライブラリを機体に転送します。機体の Android OS はそのまま使い、機体上で Docker は起動しません。

### 配布担当者が初回と更新時に行うこと

Yocto のイメージも含めた全体の手順は、[16　LWRCL のイメージを作って公開する](16-lwrcl-images.md) にあります。

ホストのリポジトリ直下で LWRCL サブモジュールと dev-env/config/lwrcl-android.rev のリビジョンを揃えてから実行します。

```bash
./dev-env/scripts/build-android-sdk
./dev-env/scripts/android-sdk check
./dev-env/scripts/push-android-sdk --dry-run
```

ビルド結果の API と送信先を確認し、公開するときだけ次を実行します。

```bash
docker login ghcr.io
./dev-env/scripts/push-android-sdk
```

build-android-sdk は両方のイメージを作成します。SDK 作成後に配布用だけを作り直す場合は `./dev-env/scripts/build-android-runtime` を実行します。push-android-sdk は ghcr.io/tatsuyai713 の両パッケージに固定タグ `armv7-api19-r23c-arm64-api31-r28c-50be258-shm1` と `latest` を順に送ります。50be258 は LWRCL のコミット、shm1 は S1 用 SHM 対応版を示します。送信が中断したら `./dev-env/scripts/push-android-sdk --resume` で再開します。

S1 向けのビルドでは、コンテナ内で Zenoh の共有メモリ実装を Android API 19 に移植します。機体には POSIX の shm_open がないため、tmpfs 上のファイルを mmap します。サブモジュールの作業ツリーは変えません。SDK とランタイムを同じ版に更新し、ユーザーアプリも再ビルドして再配布してください。

## Android ARM64

[Native のビルドと ADB 転送](../Microduck/11-lwrcl-yocto.md)では、ARM64 と ARMv7 のどちらかを選べます。ここで扱うのは、Zenoh の診断ノードの手順です。

```bash
cd dev-env
./scripts/android-sdk ensure
./scripts/workspace --profile cross run --rm --pull never android
file artifacts/container-build/android/robot_diagnostic
```

基準にしているのは Android NDK r28c、API 31、`arm64-v8a` です。GHCR から取得した SDK のライブラリを使って、 `scripts/build-native android` が同じ診断ノードを Android ELF にします。前提になる利用条件は、[Android NDK](https://developer.android.com/ndk/downloads) で確かめられます。

コンテナの中のライブラリは、`./scripts/workspace --profile cross run --rm android bash` でシェルに入ると見られます。配置と動作確認は、upstream の [Android 手順](https://github.com/tatsuyai713/lwrcl/blob/50be258e2758e055a288bf9a91d364da24153610/README_JA.md)に従ってください。診断ノードを動かすには、同じ ABI の依存共有ライブラリと、アクセスできる開発用の Zenoh router が必要です。なお、既定の Compose router は外部に公開していません。

