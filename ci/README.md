# シミュレーション CI

GitHub Actions の `Simulation and guides` は pull request、main への push、手動実行で動く。Linux x86_64 上の CPU と Docker を使う。機体への接続、Isaac Sim の起動、実機向けの転送は行わない。

| コマンド | 試験内容と成果物 |
| --- | --- |
| `ci/native.sh sil` | `dev-env/scripts/fetch-sources core` で取得した LWRCL を使用する。`samples/lwrcl/status.cpp` の Native 送受信を CTest で確認し、周期試験の `native.csv` と `native.json` を保存する。 |
| `ci/native.sh qemu` | Yocto SDK で同じサンプルを AArch64 向けにビルドし、Yocto のルートファイルシステム上で `qemu-aarch64-static` を使って実行する。`qemu.log` に受信確認を記録する。 |
| `ci/train.sh` | S1 と Microduck の PPO を MuJoCo の CPU 8 環境で 2 反復学習する。S1 の ONNX を通常条件と外乱条件で各 8 回評価し、モデルのハッシュと試行数を検査する。両機種の ONNX から生成した C をコンパイルして学習時の参照値と照合する。短時間の動作確認のため、成功率は合否に使わない。 |
| `ci/pdf.sh` | `dev-env/scripts/fetch-sources microduck` でリンク先を取得し、ワークフロー指定の Chrome、フォント、Python パッケージを用意して実行する。個別 PDF、分冊、合冊、ZIP を生成し、Markdown のリンクとシェル例を検査する。 |

GitHub Actions の各実行の Artifacts から、`native-sil`、`native-qemu`、`s1-microduck-cpu-ppo`、`guides` を取得できる。ローカルでは試験結果を `dev-env/artifacts/ci/`、資料を `docs/PDF/` と `docs/Bundle/` に保存する。

CI は `sdk/tests` の unittest を一括実行する。SIL ジョブは `ci/Relay.Dockerfile` で専用イメージを作り、`sdk/tests/onboard_relay/run.sh` で Native と Zenoh の双方向通信と子プロセスの異常終了を検査する。学習ジョブでは `dev-env/containers/setup-microduck-assets` で MuJoCo の機体モデルと歩行ポリシーを用意する。

## Native の周期試験

独立した 2 プロセスが Native IPC で通信する。計測側が 20 ms ごとに連番を発行し、応答側が同じ連番を返信する。先頭 20 回のウォームアップを除き、300 回を定常時計で測る。`latency_us` は publish 直前から返信を受けたコールバックで時刻を記録するまで、`completion_us` は予定発行時刻から同じ終了時刻までの時間で、OS の起床遅延も含む。受信欠落、連番の不一致、不正な測定値は失敗となる。

既定の上限は遅延の 99 パーセンタイルが 1,000 µs、予定時刻から 20 ms を超えた割合が 0.01（300 回中 3 回まで）。どちらかを超えるとジョブを失敗にする。GitHub のリポジトリ変数またはシェル環境変数 `NATIVE_MAX_P99_US` と `NATIVE_MAX_MISS_RATE` で指定できる。これらは共有ランナー上のサンプルに対する退行検知の目安であり、実機や QEMU の制御性能を保証しない。
