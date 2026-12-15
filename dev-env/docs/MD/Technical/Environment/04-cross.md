# 04　クロスコンパイル

[RoboMaster S1 ｜ Android C++ アプリの作成・Wi-Fi 転送・観測](../RoboMaster-S1/04-robomaster-s1.md)

KDE の中でビルドする場合は、ターミナルで `cd /workspace` に移動してから `./scripts/build-native android` を実行します。この章の残りは、専用コンテナを使う場合の手順です。

## Android ARM64

[Native のビルドと ADB 転送](../Microduck/11-lwrcl-yocto.md)では、ARM64 と ARMv7 のどちらかを選べます。ここで扱うのは、Zenoh の診断ノードの手順です。

```bash
./scripts/workspace build android
./scripts/workspace --profile cross run --rm --pull never android
file artifacts/container-build/android/robot_diagnostic
```

基準にしているのは Android NDK r28c、API 31、`arm64-v8a` です。コンテナでは、upstream の `build_all_android.sh zenoh` で Zenoh C/C++、CDR、lwrcl、型定義をクロスビルドし、そのうえで `scripts/build-native android` が同じ診断ノードを Android ELF にします。前提になる利用条件は、[Android NDK](https://developer.android.com/ndk/downloads) で確かめられます。

コンテナの中のライブラリは、`./scripts/workspace --profile cross run --rm android bash` でシェルに入ると見られます。配置と動作確認は、upstream の [Android 手順](https://github.com/tatsuyai713/lwrcl/blob/10c7496f6b988479033bf5d4367971b2712ff72d/README_JA.md)に従ってください。診断ノードを動かすには、同じ ABI の依存共有ライブラリと、アクセスできる開発用の Zenoh router が必要です。なお、既定の Compose router は外部に公開していません。

