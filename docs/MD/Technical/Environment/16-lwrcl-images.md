# 16　LWRCL のイメージを作って公開する

この章は、LWRCL（[tatsuyai713/lwrcl](https://github.com/tatsuyai713/lwrcl)）を新しいコミットに上げるときに、配布担当者が行う作業です。アプリを作るだけの人は、この作業をする必要はありません。

この開発環境は、LWRCL をビルド済みのコンテナイメージとして GHCR（`ghcr.io/tatsuyai713`）から取得します。イメージは次の 4 つです。

| イメージ | 動く場所 | 使い道 |
|---|---|---|
| `lwrcl-android-sdk` | PC（linux/amd64） | Android 向けのクロスコンパイル。NDK、ヘッダー、リンク用ライブラリ |
| `lwrcl-android` | PC（中身は ARMv7 と ARM64 のライブラリ） | S1 などの機体へ配布する共有ライブラリ |
| `lwrcl-yocto-sdk` | PC（linux/amd64） | Yocto 向けのクロスコンパイル。SDK と Cortex-A57 用の sysroot |
| `lwrcl-yocto` | linux/arm64 | Yocto の実行環境。LWRCL と RouDi |

このほかに、LWRCL を中に含むイメージがもう一つあります。KDE デスクトップと CI の土台になる `ghcr.io/tatsuyai713/robot-kde-base:1.0.2` です。このイメージは、サブモジュール `dev-env/vendor/lwrcl` からビルドした `robot-dev-lwrcl:jazzy` の `/opt/zenoh` と `/opt/zenoh-libs` をコピーして作られます（[robot-kde.base.dockerfile](../../../../dev-env/containers/webtop/files/robot-kde.base.dockerfile)、作り方は [webtop の README](../../../../dev-env/containers/webtop/README.md)）。今の 1.0.2 は、LWRCL `642286e` で作りました（digest `sha256:dfbcedac…`）。イメージのラベルには LWRCL のコミットが入っていないので、イメージそのものからは確かめられません。中に `642286e` で増えた `rcl_interfaces` のヘッダー（`list_parameters_result.hpp` など）があることで見分けられます。LWRCL を上げたときは、このイメージも新しい版の番号で作り直して公開し、参照している [desktop-base.sh](../../../../dev-env/scripts/desktop-base.sh)、[ci/native.sh](../../../../ci/native.sh)、[ci/Relay.Dockerfile](../../../../ci/Relay.Dockerfile)、[ci/README.md](../../../../ci/README.md)、webtop の README を書き換えます。

全体の流れは次のとおりです。Android と Yocto は別々に進められます。

1. LWRCL の変更を GitHub に push する
2. この開発環境のサブモジュールを同じコミットに合わせる
3. Android の 2 つのイメージを作って公開する
4. Yocto の 2 つのイメージを作って公開する
5. この開発環境が使うタグを更新し、動作を確かめてコミットする

## タグの決まり

タグには LWRCL のコミットの先頭 7 桁が入ります。同じタグの中身は変えません。LWRCL を変えたら、新しいコミットで新しいタグを作ります。

| イメージ | タグの形 | タグを決めるもの |
|---|---|---|
| `lwrcl-android-sdk`、`lwrcl-android` | `armv7-api19-r23c-arm64-api31-r28c-コミット7桁-shm1` | `dev-env/config/lwrcl-android.rev` に書いたコミット。スクリプトがタグを作るので、手で入力しない |
| `lwrcl-yocto-sdk`、`lwrcl-yocto` | `wrynose-コミット7桁` | Yocto をビルドした LWRCL のフォルダの HEAD。スクリプトがタグを作るので、手で入力しない |

どちらも、固定タグと同じ中身に `latest` も付けて公開します。この開発環境は `latest` を使わず、固定タグを使います。

## 今の状態（2026 年 12 月 20 日に確認）

| 何が指すコミット | 値 |
|---|---|
| サブモジュール `dev-env/vendor/lwrcl` の HEAD | `c6e3a5c`（v0.5.0-24）。データ型は `ros-data-types-cyclonedds` が `4d8d4f5`、`ros-data-types-for-fastdds` が `e3e1c7a`、`ros-data-types-for-rtidds` が `f8fc807` |
| `dev-env/config/lwrcl-android.rev`（Android の 2 つのイメージ） | `642286e`。タグ `armv7-api19-r23c-arm64-api31-r28c-642286e-shm1` で公開済み |
| Yocto のイメージのタグ（`setup-lwrcl-yocto`、`LwrclYocto.Dockerfile`、`ci/native.sh`） | `wrynose-642286e`。公開済み |
| `robot-kde-base:1.0.2`（公開済み。digest `sha256:dfbcedac…`） | `642286e`。1.0.1 は `2433980` |

サブモジュールは `c6e3a5c` に上げましたが、Android と Yocto のイメージ、`robot-kde-base:1.0.2` は、まだ `642286e` で作ったものです（作り直す手順は下の「全体の流れ」）。`642286e` から `c6e3a5c` への変更は、LWRCL の中の作りの整理（5 つのビルドの構成への分割、機能とヘッダーの分離、バックエンドの間でのパラメーター、要求・応答、Executor の実装の共通化）と、Native のプロセスをまたいだグラフの発見の追加です（`c6e3a5c` は `4802e6f` に性能の測定結果を足しただけで、ソースは同じです）。データ型は変わっていません（変わったのは、この環境では使わない RTI DDS 用のものだけです）。そのため、サブモジュールをソースのままコンパイルするビルド（SIM、SIL、Microduck の既定の機体用ビルド）と、ビルド済みのイメージを使うビルドを混ぜても、通信できます。rclcpp 互換の拡張（型付きのパラメーター API とパラメーターのサービス、ライフサイクルノード、Action、ノードのインターフェース、Executor とコールバックグループ、`NodeOptions::context()`、データ型パッケージが生成する `rcl_interfaces` の型など）はこのコミットに入っていて、S1 の機体用のすべてのビルドと Microduck の `--backend native` も同じ API を使えます。範囲は [LWRCL の rclcpp 互換の範囲](21-lwrcl-rclcpp.md) にあります。

デスクトップと CI の土台 `robot-kde-base` も、`642286e` で作り直した 1.0.2 を公開しています。[desktop-base.sh](../../../../dev-env/scripts/desktop-base.sh) は、ローカルで作った `robot-dev-desktop-base:local` があればそれを、なければ `robot-kde-base:1.0.2` を土台に使います。

#### どのビルドがどの LWRCL を使うか

| ビルド | LWRCL の出どころ | 根拠 |
|---|---|---|
| SIM と SIL（`--target sil`。`s1 sim`、`s1 project start --sim`、`duck sim`、`duck project start --sim`、SIL の試験） | サブモジュールを `/lwrcl` にマウントしてコンパイル。メッセージのライブラリは土台のイメージ（`robot-dev-desktop-base:local` か `robot-kde-base:1.0.2`）から写した `/opt/zenoh-libs` | [build-project](../../../../sdk/tools/build-project) のマウント、[Lwrcl.cmake](../../../../sdk/cmake/Lwrcl.cmake) |
| Microduck の機体用の既定のビルド（`--target yocto --backend zenoh`。`duck project build`、`deploy`） | サブモジュールを `/lwrcl` にマウントし、Yocto SDK（`wrynose-642286e`）の sysroot のメッセージのライブラリと組み合わせてコンパイル | 同上 |
| Microduck の `--backend native` の機体用ビルド（`--target yocto --backend native`） | ビルド済みの Yocto Native SDK（`robot-dev-lwrcl-cross:local` の sysroot の `/opt/native-libs`、元は `lwrcl-yocto-sdk:wrynose-642286e`） | `build-project`（`yocto/native` はマウントしない）、`Lwrcl.cmake` の先頭 |
| S1 の機体用のすべてのビルド（`s1 project build`、`deploy`、`s1 bench`、`--backend native`、中継 `onboard_relay`。`--target s1-zenoh`、`s1-lwrcl`、`s1`、`android`） | ビルド済みの Android SDK イメージ（`lwrcl-android.rev` の `642286e`） | `build-project`（Android の SDK を `/runtime` に、ソースはマウントしない）、`Lwrcl.cmake` の `ANDROID` |
| `sdk/build lwrcl SOURCE.cpp` | `lwrcl-sdk` サービス（`robot-dev-lwrcl-cross:local`）の Yocto SDK の sysroot のヘッダーとライブラリ | [build](../../../../sdk/build)、[build-lwrcl](../../../../sdk/tools/build-lwrcl) |
| CI の SIL ジョブ（`ci/native.sh sil`、中継の試験） | 取得したサブモジュールのコミットを `/lwrcl` にマウントし、`robot-kde-base:1.0.2` の中でコンパイル | [simulation.yml](../../../../.github/workflows/simulation.yml)、[native.sh](../../../../ci/native.sh) |
| CI の QEMU ジョブ（`ci/native.sh qemu`） | ビルド済みの `lwrcl-yocto-sdk:wrynose-642286e` | `native.sh` |

`--target stock`（Microduck の純正 robotd だけを使う C++ アプリ）と `--target s1-host`（PC の ROS 2 Jazzy）は LWRCL を使いません。

#### LWRCL のビルドの構成（`6ccb645` から）

`6ccb645` 以降の LWRCL は、機能の範囲を 5 つの構成（`light`、`basic`、`standard`、`extended`、`all`）から選んでビルドします（LWRCL の `lwrcl/common/profiles.cmake` の `LWRCL_PROFILE`）。この開発環境は、どのビルドでも LWRCL の既定と同じ `all`（rclcpp 互換のすべての機能）を使います。

- LWRCL 自身の CMake でビルドするもの（Android と Yocto のイメージ、`robot-dev-lwrcl:jazzy`）は、何も指定しないので `all` になります。
- SDK がソースから直接コンパイルするもの（[Lwrcl.cmake](../../../../sdk/cmake/Lwrcl.cmake)、Android の Native 版の [build-android-native](../../../../dev-env/scripts/build-android-native)、テスト用のスクリプトが使う [lwrcl-runtime](../../../../sdk/tools/lwrcl-runtime)）は、LWRCL の雛形 `lwrcl_profile.hpp.in` から `all` の `lwrcl_profile.hpp` を作り、構成が足すソース（`parameter_yaml.cpp`、`clock_override.cpp`、`4802e6f` からは Native 用の `graph_discovery.cpp`）も一緒にコンパイルします。

`4802e6f` からは、`all` に「グラフの発見」（`LWRCL_HAS_GRAPH_DISCOVERY`）も入ります。Native のノードは、同じ機械の別のプロセスのノードを見つけ、`count_publishers()`、`count_subscribers()`、`get_node_names()`、`get_topic_names_and_types()` の答えにそれらを含めます。Zenoh には前から自前の発見があり、このファイルは使いません。見つけ合えるのは `4802e6f` 以降の Native のプロセスどうしだけです。ビルド済みのイメージ（`642286e`）で作ったプロセスはこれらの一覧に出てきませんが、メッセージのやり取りには影響しません。

`lwrcl_profile.hpp` は、ライブラリだけでなくアプリからも見える必要があります。LWRCL のヘッダーは、このファイルにある `LWRCL_HAS_…` のマクロを `#if` で調べます。そのため、このファイルが見えないアプリは、エラーにならないまま、ライブラリより機能の少ない API でコンパイルされます。

`642286e` 以降の `rclcpp.hpp` は、パラメーター API のメッセージ（`ParameterDescriptor`、`ListParametersResult` など）をデータ型パッケージが生成する `rcl_interfaces` から読み込みます。メッセージのライブラリを土台のイメージから取るビルド（SIM、SIL、CI の SIL ジョブ）は、この型を持つ `robot-kde-base:1.0.2` 以降か、同じ LWRCL で作った `robot-dev-desktop-base:local` が必要です。LWRCL の `2433980` で作った 1.0.1 では、これらのビルドは通りません。

## ビルドが LWRCL を取る場所

アプリのビルドは、`sdk/build PROJECT --target ターゲット [--backend 方式]`（中身は [build-project](../../../../sdk/tools/build-project)）が、ターゲットと方式の組からビルド用のイメージを選び、使い捨てのコンテナで [cmake-build](../../../../sdk/tools/cmake-build) を実行します。CMake の中では [Lwrcl.cmake](../../../../sdk/cmake/Lwrcl.cmake) が、LWRCL をソースからコンパイルするか、ビルド済みのものをリンクするかを決めます。`s1 project build`、`duck project build`、`s1 sim`、`duck sim` は、どれもこの経路を通ります。

```mermaid
flowchart TD
  SUB["dev-env/vendor/lwrcl"]
  A["sil、yocto（zenoh ほか）"]
  B["yocto --backend native"]
  C["s1-zenoh、s1-lwrcl、s1、android"]
  D["stock"]
  S["ソースをコンパイル"]
  P2["Yocto Native SDK をリンク"]
  P1["Android SDK をリンク"]
  N["LWRCL を使わない"]
  SUB -->|"/lwrcl にマウント"| S
  A --> S
  B --> P2
  C --> P1
  D --> N
```

| ターゲットと方式 | ビルド用のイメージ | LWRCL のヘッダーと本体 | メッセージのライブラリ |
|---|---|---|---|
| `sil`（`zenoh`、`native`） | `robot-dev-lwrcl-native:local` | サブモジュールのソース（`/lwrcl/lwrcl`）から、静的ライブラリ `robot_lwrcl` としてコンパイル | イメージの `/opt/zenoh-libs` と `/opt/zenoh` |
| `yocto`（`zenoh`、`cyclonedds`、`fastdds`） | `robot-dev-lwrcl-cross:local` | 同じくサブモジュールのソースからコンパイル | Yocto SDK の sysroot |
| `yocto` と `native` | `robot-dev-lwrcl-cross:local` | Yocto Native SDK に入っている `liblwrcl_native.so`（sysroot の `/opt/native-libs`）。サブモジュールはマウントしない | 同じ SDK |
| `s1-zenoh`、`s1-lwrcl`、`android` | `robot-dev-s1:ndk-r23c`（ARMv7）、`robot-dev-android:ndk-r28c`（ARM64） | Android SDK イメージの `/opt/android/zenoh/ABI` にある `liblwrcl.so`（Zenoh）または `liblwrcl_native.a`（Native） | 同じ場所。実行時のライブラリは `lwrcl-android` から展開した `/runtime` と照合して同梱 |
| `stock` | `robot-dev-microduck-app:local` | 使わない（純正 robotd のソケットだけを使う C++ アプリ） | — |

`sil` と `yocto` の Zenoh 版はサブモジュールの作業フォルダーをそのままコンパイルするので、コミットしていない変更も入ります。ビルド済みの Android SDK イメージと Yocto Native SDK は、それぞれ `lwrcl-android.rev` と、Yocto をビルドしたときの LWRCL のコミットで固定されています。サブモジュールを上げたときにこれらのイメージを作り直さないと、ビルドによって使える API が変わります（今はどれも `642286e`。上の「今の状態」）。

ビルド用のイメージどうしの関係は次のとおりです。

```mermaid
flowchart TB
  SUB["サブモジュール dev-env/vendor/lwrcl"] -->|"containers/Dockerfile の lwrcl ステージ"| L["robot-dev-lwrcl:jazzy"]
  L -->|"/opt/zenoh と /opt/zenoh-libs をコピー"| K["robot-kde-base:1.0.2（GHCR）"]
  K -->|"キャッシュがあれば LwrclPrebuilt.Dockerfile で写す"| L
  L -->|"LwrclYocto.Dockerfile の native ステージ"| N["robot-dev-lwrcl-native:local（SIL 用）"]
  YS["lwrcl-yocto-sdk（GHCR）"] -->|"cross ステージ"| C["robot-dev-lwrcl-cross:local（Yocto 用）"]
  N -->|"Zenoh C++ のヘッダーと CDR"| C
  YR["lwrcl-yocto（GHCR）"] -->|"docker tag"| R["robot-dev-lwrcl:yocto（ARM64 の実行環境）"]
  AS["lwrcl-android-sdk（GHCR）"] -->|"android-sdk ensure が別名を付ける"| A["robot-dev-s1:ndk-r23c、robot-dev-android:ndk-r28c"]
  AR["lwrcl-android（GHCR）"] -->|"展開"| RT["dev-env/artifacts/android-runtime"]
```

- `robot-dev-lwrcl:jazzy` は、サブモジュールから作るか（[Dockerfile](../../../../dev-env/containers/Dockerfile) の `lwrcl` ステージ）、デスクトップの土台 `robot-kde-base` がキャッシュにあれば、その `/opt/zenoh` と `/opt/zenoh-libs` を [LwrclPrebuilt.Dockerfile](../../../../dev-env/containers/LwrclPrebuilt.Dockerfile) で写して作ります（[setup-lwrcl-yocto](../../../../dev-env/scripts/setup-lwrcl-yocto)）。今の `robot-kde-base:1.0.2` は、LWRCL `642286e` で作ってあります（上の「今の状態」）。
- [setup-lwrcl-yocto](../../../../dev-env/scripts/setup-lwrcl-yocto) が、[LwrclYocto.Dockerfile](../../../../dev-env/containers/LwrclYocto.Dockerfile) の `native`、`cross`、`emulator` の 3 つのステージから `robot-dev-lwrcl-native:local`、`robot-dev-lwrcl-cross:local`、`robot-dev-lwrcl-emulator:local` を作ります。
- CI の SIL ジョブは、`robot-kde-base:1.0.2` の中でビルドし、中継の試験には `ci/Relay.Dockerfile` で同じ土台から作った `robot-dev-lwrcl-native:local` を使います（[CI の文書](../../../../ci/README.md)）。

Microduck のアプリは、同じソースから 2 つの実行ファイルを作ります。`duck sim` は `--target sil` で `simapp_名前`（x86_64）を、`duck project build` と `deploy` は `--target yocto --backend zenoh` で `app_名前`（aarch64）を作ります（[duck_project.py](../../../../sdk/tools/duck_project.py) の `build`）。

## 1　LWRCL の変更を push する

LWRCL のリポジトリで変更をコミットし、GitHub の main に入れます。以降の手順は、そのコミットを使います。コミットの番号を確かめておきます。

```bash
cd ~/repos/lwrcl
git status --short
git rev-parse HEAD
```

`git status --short` に、追跡しているファイルの変更が出ないことを確かめます。`bitbake/`、`openembedded-core/`、`build/` は Yocto のビルドが作るフォルダで、コミットには含めません。

## 2　サブモジュールを合わせる

この開発環境のリポジトリ直下で実行します。`コミット` は手順 1 で確かめた 40 桁の番号に置き換えます。

```bash
git -C dev-env/vendor/lwrcl fetch origin
git -C dev-env/vendor/lwrcl checkout --detach コミット
git -C dev-env/vendor/lwrcl status --short
```

最後のコマンドで何も表示されなければ、サブモジュールはそのコミットの状態です。

## 3　Android のイメージ

リポジトリ直下で実行します。

1. Android 用のコミットの指定を、サブモジュールと同じにします。

   ```bash
   git -C dev-env/vendor/lwrcl rev-parse HEAD > dev-env/config/lwrcl-android.rev
   ```

2. 2 つのイメージをビルドします。[build-android-sdk](../../../../dev-env/scripts/build-android-sdk) は、サブモジュールの作業フォルダーではなく、`lwrcl-android.rev` に書いたコミットを `git archive` で取り出してビルドします（入れ子のサブモジュールも、そのコミットが指す版を取り出します）。サブモジュールの HEAD と違っても、未コミットの変更があっても止まらないので、この手順の 1 で両者を同じにしたことを、`git -C dev-env/vendor/lwrcl rev-parse HEAD` と `cat dev-env/config/lwrcl-android.rev` で確かめてください。

   ```bash
   ./dev-env/scripts/build-android-sdk
   ```

3. できたイメージを検査します。2 つの ABI（armeabi-v7a は API 19、arm64-v8a は API 31）と、S1 用の共有メモリの対応を確かめます。

   ```bash
   ./dev-env/scripts/android-sdk check
   ```

4. 公開で実行されるコマンドを、送信せずに確かめます。タグに新しいコミットの 7 桁が入っていることを見ます。

   ```bash
   ./dev-env/scripts/push-android-sdk --dry-run
   ```

5. 公開します。固定タグと `latest` を、2 つのパッケージに順に送ります。

   ```bash
   docker login ghcr.io
   ./dev-env/scripts/push-android-sdk
   ```

   送信が途中で止まったら、`./dev-env/scripts/push-android-sdk --resume` で続きから送ります。

6. 公開されたものが手元と同じであることを確かめます。2 行とも、同じ `sha256:` の値が 2 つ並べば一致しています。

   ```bash
   for name in name runtime-name; do
     image=$(./dev-env/scripts/android-sdk "$name")
     echo "$(docker buildx imagetools inspect "$image" --format '{{.Manifest.Digest}}') $(docker image inspect --format '{{.Id}}' "$image")"
   done
   ```

7. 文書に書いてある Android のタグとコミットを新しい値にします。`古い7桁` を Android の古いコミット（`lwrcl-android.rev` の変更前の先頭 7 桁）に置き換えて実行します。

   ```bash
   git grep -n "古い7桁" -- docs/MD README.md sdk dev-env/README.md
   ```

   出てきた行（今は `04-cross.md` と `02-components.md`）のタグ、コミットの番号、リンクを、新しいコミットに書き換え、変更された行を `git diff` で確かめます。`docs/MD/LICENSES.md` の LWRCL の行は、Android のコミットではなくサブモジュールのコミット（8 桁）を書いています。手順 2 でサブモジュールを上げたときに、同じように `git grep` で古いサブモジュールのコミットを探して書き換えます。

## 4　Yocto のイメージ

Yocto のビルドは、サブモジュールではなく、LWRCL を別の場所に clone したフォルダで行います（以下 `~/repos/lwrcl`）。ビルドがそのフォルダの中に作業用のフォルダを作るためです。フォルダは手順 1 のコミットにしておきます。初回のビルドは数時間かかり、ディスクを約 65 GB 使います。

### 準備（PC ごとに 1 回）

```bash
sudo apt install -y kas zstd chrpath diffstat
```

Ubuntu 24.04 では、BitBake が使うユーザー名前空間が既定で制限されています。次のコマンドで外します。PC を再起動すると元に戻るので、ビルドの前に毎回実行します。

```bash
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
```

### ビルド

```bash
cd ~/repos/lwrcl
git rev-parse --short=7 HEAD
kas shell yocto/kas/lwrcl-qemuarm64.yml -c "bitbake lwrcl-image && bitbake lwrcl-image -c populate_sdk"
```

途中で止まったときは、同じコマンドをもう一度実行すると続きから進みます。終わると、次の 2 つができます。

| できるもの | 場所（`~/repos/lwrcl/build/tmp/deploy/` の下） | 大きさの目安 |
|---|---|---|
| ルートファイルシステム | `images/qemuarm64/lwrcl-image-qemuarm64.rootfs.tar.zst` | 約 70 MB |
| SDK のインストーラー | `sdk/oecore-lwrcl-image-x86_64-cortexa57-qemuarm64-toolchain-nodistro.0.sh` | 約 490 MB |

### イメージの作成と公開

この開発環境のリポジトリ直下で実行します。LWRCL のフォルダが `~/repos/lwrcl` 以外なら、`--lwrcl フォルダ` を付けます。

1. イメージを作って検査します。この段階では何も送信しません。

   ```bash
   ./dev-env/scripts/push-lwrcl-yocto
   ```

   スクリプトは、次のどれかに当てはまると、イメージを作らずに止まります。

   | 確かめること | 止まる場合 |
   |---|---|
   | LWRCL のフォルダ | 追跡しているファイルに未コミットの変更がある |
   | ビルドの出力 | 2 つのファイルのどちらかが無い、小さすぎる、HEAD のコミットより古い |
   | 公開の状態 | 同じタグがすでに GHCR にある |

   イメージを作ったあとは、実行環境のイメージが arm64 で起動すること、SDK のイメージでクロスコンパイラが動くことを確かめます。最後に、できた 2 つのイメージのタグと大きさを表示します。実行環境は約 320 MB、SDK は約 5.4 GB です。

2. 公開します。同じ検査をもう一度行い、通った場合だけ、固定タグと `latest` を 2 つのパッケージに送ります。

   ```bash
   docker login ghcr.io
   ./dev-env/scripts/push-lwrcl-yocto --push
   ```

3. 公開されたものが手元と同じであることを確かめます。`新しい7桁` を置き換えて実行します。2 行とも、同じ `sha256:` の値が 2 つ並べば一致しています。

   ```bash
   tag=wrynose-新しい7桁
   for image in lwrcl-yocto lwrcl-yocto-sdk; do
     echo "$(docker buildx imagetools inspect ghcr.io/tatsuyai713/$image:$tag --format '{{.Manifest.Digest}}') $(docker image inspect --format '{{.Id}}' ghcr.io/tatsuyai713/$image:$tag)"
   done
   ```

### この開発環境が使うタグを更新する

**公開が終わってから**行います。先に書き換えると、まだ無いタグを取得しようとしてビルドが失敗します。`古い7桁` と `新しい7桁` を置き換えて実行します。

```bash
old=wrynose-古い7桁
new=wrynose-新しい7桁
sed -i "s/$old/$new/g" \
  dev-env/scripts/setup-lwrcl-yocto \
  dev-env/containers/LwrclYocto.Dockerfile \
  ci/native.sh \
  ci/README.md \
  docs/MD/Technical/Microduck/01-microduck-architecture.md \
  docs/MD/Technical/Microduck/11-lwrcl-yocto.md
git grep -n "$old" -- dev-env docs/MD
```

最後の `git grep` で何も表示されなければ、古いタグは残っていません。続けて、新しいイメージからビルド環境を作り直します。

```bash
./dev-env/scripts/setup-lwrcl-yocto
```

終わりに、取得した 2 つのイメージの番号が表示され、`dev-env/artifacts/lwrcl-images.txt` に保存されます。

## 5　確かめてコミットする

リポジトリ直下で実行します。

```bash
./dev-env/scripts/android-sdk check
DUCK_DOCKER_TESTS=1 python3 -B sdk/test test_duck_project
python3 -B sdk/test
python3 dev-env/scripts/pdf/check.py
```

| コマンド | 確かめること |
|---|---|
| `android-sdk check` | Android のイメージが、指定したコミットと API でできている |
| `DUCK_DOCKER_TESTS=1 … test_duck_project` | 生成した Microduck のアプリが、x86_64 と Yocto の aarch64 の両方でビルドできる |
| `python3 -B sdk/test` | SDK 全体のテスト |
| `pdf/check.py` | 文書のリンクとコマンド例 |

すべて通ったら、次のファイルをコミットします。

| ファイル | 変わる内容 |
|---|---|
| `dev-env/vendor/lwrcl`（サブモジュール） | 新しいコミット |
| `dev-env/config/lwrcl-android.rev` | Android 用のコミット |
| `dev-env/scripts/setup-lwrcl-yocto`、`dev-env/containers/LwrclYocto.Dockerfile`、`ci/native.sh`（`qemu` の `tag=`）、`ci/README.md` | Yocto のタグ |
| `dev-env/scripts/desktop-base.sh`、`ci/native.sh`、`ci/Relay.Dockerfile`、`ci/README.md`、`dev-env/containers/webtop/README.md` | `robot-kde-base` の版（作り直した場合） |
| `docs/MD/Technical/Environment/04-cross.md`、`02-components.md` | Android のタグとコミットの記載 |
| `docs/MD/LICENSES.md` | サブモジュールのコミットとリンク |
| `docs/MD/Technical/Microduck/01-microduck-architecture.md`、`11-lwrcl-yocto.md` | Yocto のタグの記載 |

## うまくいかないとき

| 表示や症状 | 原因と対処 |
|---|---|
| `kas: command not found` | `sudo apt install -y kas` を実行する |
| BitBake が「required tools … unavailable in PATH」で止まる | 表示されたツール（`chrpath`、`diffstat` など）を `apt` で入れる |
| BitBake が起動直後に、ユーザー名前空間のエラーで止まる | `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0` を実行する |
| `push-lwrcl-yocto` が「no root filesystem」「expected exactly one SDK installer」で止まる | Yocto のビルドが終わっていない。ビルドのコマンドをもう一度実行する |
| `push-lwrcl-yocto` が「is older than commit」で止まる | ビルドのあとに LWRCL をコミットした。ビルドをやり直す |
| `push-lwrcl-yocto` が「is already published」で止まる | そのコミットのタグは公開済み。中身を変えるなら、LWRCL に新しいコミットを作る |
| `docker push` が `denied` で止まる | `docker login ghcr.io` を、パッケージに書き込めるアカウントで実行する |
| 公開後の確認で 2 つの値が違う | 公開のあとに手元でイメージを作り直した。`docker pull` で公開済みのタグを取得し直す |

誤ったタグを公開したときは、GitHub のプロフィールの Packages から該当のパッケージを開き、バージョンの一覧でそのバージョンを削除します。`latest` が同じバージョンを指しているときは、先に正しいイメージへ `latest` を付け直して push してから削除します。

[技術資料の一覧](../README.md)
