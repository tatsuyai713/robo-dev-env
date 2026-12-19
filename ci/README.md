# シミュレーション CI

この文書は、GitHub Actions のワークフロー `Simulation and guides`（[simulation.yml](../.github/workflows/simulation.yml)）が何を試験し、何を成果物として残すかをまとめたものです。CI の結果を読む人と、試験を追加・変更する人を対象にしています。

ワークフローは pull request、main への push、手動実行（workflow_dispatch）で動きます。ランナーは GitHub の `ubuntu-24.04`（x86_64、CPU のみ）です。機体への接続、Isaac Sim の起動、実機への転送は行いません。

## ワークフローの構成

```mermaid
flowchart TD
  E["PR、main への push、手動実行"] --> J1["native（sil）"]
  E --> J2["native（qemu）"]
  E --> J3["training"]
  E --> J4["guides"]
  J1 --> A1["fetch-sources core"]
  A1 --> A2["Relay.Dockerfile でイメージを作る"]
  A2 --> A3["中継と pair の試験"]
  A3 --> A4["s1-safety.sh と認証付きの試験"]
  A4 --> A5["native.sh sil：ビルドと周期試験"]
  A5 --> A6["check_native.py で合否"]
  J2 --> Q1["native.sh qemu：Yocto SDK でビルド"]
  Q1 --> Q2["QEMU で aarch64 版を実行"]
  J3 --> T1["unittest とボール追跡の pytest"]
  T1 --> T2["train.sh：PPO を 2 反復"]
  J4 --> G1["pdf.sh：PDF の生成と検査"]
  A6 --> U["成果物 native-sil"]
  Q2 --> U2["成果物 native-qemu"]
  T2 --> U3["成果物 s1-microduck-cpu-ppo"]
  G1 --> U4["成果物 guides"]
```

3 つのジョブは互いに依存せず、並行して動きます。`native` は sil と qemu の 2 つの組み合わせ（matrix）で動き、片方が失敗してももう片方は続けます（`fail-fast: false`）。

## ジョブと試験内容

| ジョブ | 実行するもの | 試験内容 | 成果物（Artifacts） |
| --- | --- | --- | --- |
| `native`（sil） | `sdk/tests/onboard_relay/run.sh`、`sdk/tests/onboard_relay/group.sh`（IPC グループ内の中継の共存と重複の拒否）、`sdk/tests/pair/run.sh`（認識・計画ペアを rclcpp ノードとして Native で実行）、`ci/s1-safety.sh`、`S1_SIGNED_SIL=1 sdk/tests/onboard_relay/run.sh`、`ci/native.sh sil` | 機体内中継（Native と Zenoh の双方向転送、子プロセスの異常終了）、S1 の認証タグ・TLS 鍵違い・停止保持・制御権失効、認証付き IMU の転送、Native の周期試験 | `native-sil` |
| `native`（qemu） | `ci/native.sh qemu` | Yocto SDK で `samples/lwrcl/status.cpp` を AArch64 向けにビルドし、Yocto のルートファイルシステム上で `qemu-aarch64-static`（cortex-a57）で実行して `Native loopback OK` を確認 | `native-qemu` |
| `training` | `sdk/tests` の unittest 一括実行、学習コードの単体試験、`ci/train.sh` | 下の「学習ジョブ」 | `s1-microduck-cpu-ppo` |
| `guides` | `ci/pdf.sh` | 個別 PDF、分冊、合冊、ZIP の生成と、Markdown のリンク・旧コマンド・シェル例の検査 | `guides`（`docs/PDF/`、`docs/Bundle/`） |

ローカルで実行した場合も、試験結果は `dev-env/artifacts/ci/`、資料は `docs/PDF/` と `docs/Bundle/` に保存されます。

## 使うイメージと取得物

- sil: `dev-env/scripts/fetch-sources core` で LWRCL を取得し、`ghcr.io/tatsuyai713/robot-kde-base:1.0.2` の中で `ci/native/` を CMake でビルドします。ランナーの Python 仮想環境に PyYAML、ペア試験用の onnx、認証試験用の python-mbedtls を入れます。中継の試験には `ci/Relay.Dockerfile` から作る `robot-dev-lwrcl-native:local` を使います。`ci/s1-safety.sh` は mbedtls 3.6.8（固定コミット）を取得してビルドします。
- qemu: `ghcr.io/tatsuyai713/lwrcl-yocto-sdk:wrynose-c6e3a5c` と `ghcr.io/tatsuyai713/lwrcl-yocto:wrynose-c6e3a5c` を使います。
- training: Python 3.12 に、torch 2.9.1（CPU 版）、rsl-rl-lib 3.0.1、tensordict 0.10.0、mujoco 3.10.0、onnx、onnxruntime、pytest などを固定版で入れます。`dev-env/containers/setup-microduck-assets` で MuJoCo の機体モデルと歩行ポリシーを用意します。
- guides: `dev-env/scripts/fetch-sources` の `core`、`onnx2c`、`microduck` でリンク先を取得し、ランナーの Chrome、Noto CJK フォント、PyMuPDF・playwright・markdown-it-py を使います。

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

## CI で動かさない SIM の試験

SIM（MuJoCo の仮想機体）を使う試験の多くは、ROS 2 のビルドや開発デスクトップが要るため CI では動かしません。どこで動くかは次のとおりです。

| 試験 | 内容 | 実行される場所 |
| --- | --- | --- |
| `sdk/tests/test_s1_sim_nodes.py` | ノードを持つプロジェクトを SIM で起動する部品（[s1_once.py](../sdk/tools/s1_once.py)）。ROS ノード名、`S1_ONESHOT=1` を時間を区切った実行だけに渡すこと、準備中に SIM が終わったときの `wait_sim` のエラー。Docker も SIM も使わない | CI の `training` ジョブ（`python3 -m unittest discover -s sdk/tests` が拾う） |
| `s1 ros2 test`（`sdk/robot/s1/ros2/s1_ros2/test/` の unittest 一式） | 走行の上限（`test_drive_limits.py`）、カメラ HAL の代役（`test_camera_broker.py`、`test_sim_camera.py`）、ボールのある世界（`test_ball_world.py`）、実機のソースとのトピック・型・QoS の一致（`test_contract.py`）など | 開発デスクトップで手動。`s1 ros2 build` の後に実行する。CI のワークフローには含まれない |
| `sdk/robot/s1/ros2/s1_ros2/test/lwrcl_contract.sh` | 実機と同じ LWRCL 版のプログラムを同じ検査にかける。`fixedsized_hash.cpp` で、LWRCL の `FixedImage360pYuy2` の型ハッシュが SIM の `fixedsized_msgs` と一致することも確かめる | Docker を使えるホストで手動。CI には含まれない |
| `sdk/tests/test_rclcpp_conformance.py`（中身は `sdk/tests/rclcpp_conformance/run.sh`） | LWRCL の rclcpp 適合試験 `test_rclcpp_conformance.cpp` を、SIM のビルドと同じくサブモジュールのソースから Zenoh と Native でビルドして実行する。ROS 2 Jazzy があれば本物の rclcpp でも同じソースをビルドする | `/opt/zenoh-libs` と `/opt/zenoh` がある開発デスクトップで手動。CI の `training` ジョブも `unittest discover` で拾うが、ランナーにはこのライブラリがないので常に skip になる。試験のソースがない古い LWRCL を取得した環境では、理由を示して skip する。`run.sh` は `std::string` を `%s` に渡すと LWRCL の static_assert の文面で拒否されること、`rclcpp.hpp` と rcl_interfaces のヘッダーをどちらの順で含めてもビルドできること、`main()` の後に破棄されるノードが（AddressSanitizer があればその下で）正常に終わることも確かめる。手順: `bash sdk/tests/rclcpp_conformance/run.sh` |
| LWRCL の gtest（`dev-env/vendor/lwrcl/test/`） | 時刻と Duration、ノード、名前空間、ロガー（引数を 1 回だけ評価する、時計が戻った後の throttle、レベル変更と並行ログ）、プロセス内転送（transient-local の再送の順序と連番）など | `/opt/zenoh-libs` と `/opt/zenoh` がある開発デスクトップで手動。リポジトリの外の作業フォルダーでビルドする（例: `cmake -S dev-env/vendor/lwrcl/test -B /tmp/lwrcl-test -DLWRCL_CORE_ONLY=ON && cmake --build /tmp/lwrcl-test && ctest --test-dir /tmp/lwrcl-test`。Zenoh 版はライブラリもサブモジュールからビルドする）。`test_zenoh_compat` はドメイン 0 とマルチキャストを使うので、他の SIM と同じネットワークでは動かさない。CI には含まれない |
| `sdk/tests/sim_nodes/run.sh` | 2 つのノードを持つプロジェクトを作り、`s1 sim` と `s1 project` の `deploy`、`start`、`status`、`logs`、`stop`、`remove`（いずれも `--sim`） を通して動かす | 開発デスクトップの SIM が必要。手動。CI には含まれない |

## 自動試験のない機体側の処理

次の処理は CI でも `sdk/tests` でも試験していません。機体のカメラ HAL、GPU、Launcher のプロセス構成が必要なためで、確認は実機でだけ行っています。変更したときは、`s1 setup` と機体の再起動の後に実機で確かめてください。仕組みは [S1 のカメラの処理経路](../docs/MD/Technical/RoboMaster-S1/02-s1-services.md) にあります。

| 処理 | 実装 | 実機での確認 |
| --- | --- | --- |
| `s1_camera` から IPC グループの Native アプリへのカラー画像の直接配信（`NativeCamera`） | `sdk/robot/s1/onboard/preview.hpp` | 今のソースでは実機で動かしていない。グループへの直接配信はソースをまとめ直す前のビルドで確かめ、同じクラスに加えた Zenoh の `camera/image_yuy2` の配信は実機で一度も確かめていない。同じ `preview.hpp` を PC 用にビルドした SIM の `s1_camera` では、Zenoh の配信が動く（CI では試験しない） |
| `s1_camera` の配信失敗の扱い（フレームを捨てて続ける、IPC グループへの書き込みの休止と再試行、作り直したグループへの再参加） | `sdk/robot/s1/onboard/preview.hpp` | 実機でも PC でも確かめていない |
| 低速なカメラセッションの検出と再起動（終了コード 3） | `sdk/robot/s1/wifi/capture.hpp` | 確認済み（12 回のセッション開始がすべて約 30 Hz） |
