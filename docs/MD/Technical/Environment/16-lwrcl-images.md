# 16　LWRCL のイメージを作って公開する

この章は、LWRCL（[tatsuyai713/lwrcl](https://github.com/tatsuyai713/lwrcl)）を新しいコミットに上げるときに、配布担当者が行う作業です。アプリを作るだけの人は、この作業をする必要はありません。

この開発環境は、LWRCL をビルド済みのコンテナイメージとして GHCR（`ghcr.io/tatsuyai713`）から取得します。イメージは次の 4 つです。

| イメージ | 動く場所 | 使い道 |
|---|---|---|
| `lwrcl-android-sdk` | PC（linux/amd64） | Android 向けのクロスコンパイル。NDK、ヘッダー、リンク用ライブラリ |
| `lwrcl-android` | PC（中身は ARMv7 と ARM64 のライブラリ） | S1 などの機体へ配布する共有ライブラリ |
| `lwrcl-yocto-sdk` | PC（linux/amd64） | Yocto 向けのクロスコンパイル。SDK と Cortex-A57 用の sysroot |
| `lwrcl-yocto` | linux/arm64 | Yocto の実行環境。LWRCL と RouDi |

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

2. 2 つのイメージをビルドします。サブモジュールと `lwrcl-android.rev` が違うか、サブモジュールに未コミットの変更があると、ここで止まります。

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

7. 文書に書いてあるタグとコミットを新しい値にします。`古い7桁` と `新しい7桁` を置き換えて実行し、変更された行を `git diff` で確かめます。

   ```bash
   grep -rn "古い7桁" docs/MD/Technical/Environment/04-cross.md docs/MD/LICENSES.md
   ```

   出てきた行のタグ、コミットの番号、リンクを、新しいコミットに書き換えます。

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
| `dev-env/scripts/setup-lwrcl-yocto`、`dev-env/containers/LwrclYocto.Dockerfile` | Yocto のタグ |
| `docs/MD/Technical/Environment/04-cross.md`、`docs/MD/LICENSES.md` | Android のタグとコミットの記載 |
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
| `build-android-sdk` が「LWRCL submodule must match …」で止まる | 手順 2 と、手順 3 の 1 をやり直す |
| `docker push` が `denied` で止まる | `docker login ghcr.io` を、パッケージに書き込めるアカウントで実行する |
| 公開後の確認で 2 つの値が違う | 公開のあとに手元でイメージを作り直した。`docker pull` で公開済みのタグを取得し直す |

誤ったタグを公開したときは、GitHub のプロフィールの Packages から該当のパッケージを開き、バージョンの一覧でそのバージョンを削除します。`latest` が同じバージョンを指しているときは、先に正しいイメージへ `latest` を付け直して push してから削除します。

[技術資料の一覧](../README.md)
