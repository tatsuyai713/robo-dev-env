# シミュレーション CI

この文書は、GitHub Actions のワークフロー `Simulation and guides`（[simulation.yml](../.github/workflows/simulation.yml)）が何を試験し、何を成果物として残すかをまとめたものです。CI の結果を読む人と、試験を追加・変更する人を対象にしています。

ワークフローは pull request、main への push、手動実行（workflow_dispatch）で動きます。ランナーは GitHub の `ubuntu-24.04`（x86_64、CPU のみ）です。機体への接続、Isaac Sim の起動、実機への転送は行いません。

## ジョブと試験内容

| ジョブ | 実行するもの | 試験内容 | 成果物（Artifacts） |
| --- | --- | --- | --- |
| `native`（sil） | `sdk/tests/onboard_relay/run.sh`、`ci/s1-safety.sh`、`S1_SIGNED_SIL=1 sdk/tests/onboard_relay/run.sh`、`ci/native.sh sil` | 機体内中継（Native と Zenoh の双方向転送、子プロセスの異常終了）、S1 の認証タグ・TLS 鍵違い・停止保持・制御権失効、認証付き IMU の転送、Native の周期試験 | `native-sil` |
| `native`（qemu） | `ci/native.sh qemu` | Yocto SDK で `samples/lwrcl/status.cpp` を AArch64 向けにビルドし、Yocto のルートファイルシステム上で `qemu-aarch64-static`（cortex-a57）で実行して `Native loopback OK` を確認 | `native-qemu` |
| `training` | `sdk/tests` の unittest 一括実行、学習コードの単体試験、`ci/train.sh` | 下の「学習ジョブ」 | `s1-microduck-cpu-ppo` |
| `guides` | `ci/pdf.sh` | 個別 PDF、分冊、合冊、ZIP の生成と、Markdown のリンク・旧コマンド・シェル例の検査 | `guides`（`docs/PDF/`、`docs/Bundle/`） |

ローカルで実行した場合も、試験結果は `dev-env/artifacts/ci/`、資料は `docs/PDF/` と `docs/Bundle/` に保存されます。

## 使うイメージと取得物

- sil: `dev-env/scripts/fetch-sources core` で LWRCL を取得し、`ghcr.io/tatsuyai713/robot-kde-base:1.0.1` の中で `ci/native/` を CMake でビルドします。中継の試験には `ci/Relay.Dockerfile` から作る `robot-dev-lwrcl-native:local` を使います。`ci/s1-safety.sh` は mbedtls 3.6.8（固定コミット）を取得してビルドします。
- qemu: `ghcr.io/tatsuyai713/lwrcl-yocto-sdk:wrynose-2433980` と `ghcr.io/tatsuyai713/lwrcl-yocto:wrynose-2433980` を使います。
- training: Python 3.12 に、torch 2.9.1（CPU 版）、rsl-rl-lib 3.0.1、tensordict 0.10.0、mujoco 3.10.0、onnx、onnxruntime などを固定版で入れます。`dev-env/containers/setup-microduck-assets` で MuJoCo の機体モデルと歩行ポリシーを用意します。
- guides: `dev-env/scripts/fetch-sources microduck` でリンク先を取得し、ランナーの Chrome、Noto CJK フォント、PyMuPDF・playwright・markdown-it-py を使います。

## 学習ジョブ

`ci/train.sh` は、S1 と Microduck の PPO を MuJoCo、CPU、8 環境、seed 43 で 2 反復だけ学習します。

- S1 の ONNX を通常条件と外乱条件で各 8 回評価し、評価に使ったモデルの SHA-256 と試行数（到達・接触・時間切れの合計が 8）を検査します。
- 両機種の ONNX から onnx2c で生成した C をコンパイル・実行し、学習時の参照値と照合します。
- 短時間の動作確認なので、成功率は合否に使いません。

## Native の周期試験

独立した 2 プロセスが LWRCL の Native IPC で通信します。計測側が 20 ms ごとに連番を発行し、応答側が同じ連番を返します。先頭 20 回をウォームアップとして除き、続く 300 回を定常時計で測ります。

| 値 | 意味 |
| --- | --- |
| `latency_us` | publish の直前から、返信を受けたコールバックで時刻を記録するまで |
| `completion_us` | 予定発行時刻から同じ終了時刻まで。OS の起床遅延も含む |

受信の欠落、連番の不一致、不正な測定値は失敗になります。結果は `native.csv`（全サンプル）と `native.json`（集計）に保存します。

合否の上限は [check_native.py](check_native.py) が判定します。既定は、遅延の 99 パーセンタイルが 1,000 µs、`completion_us` が 20 ms を超えた割合が 0.01（300 回中 3 回まで）です。GitHub のリポジトリ変数、またはシェルの環境変数 `NATIVE_MAX_P99_US` と `NATIVE_MAX_MISS_RATE` で変えられます。これは共有ランナー上での退行検知の目安で、実機や QEMU での制御性能を保証するものではありません。
