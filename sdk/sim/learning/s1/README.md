# RoboMaster S1 の目標位置到達を強化学習する

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

## 実機なしでプロジェクトを作る

[02 の手順](../../../../dev-env/docs/MD/User/RoboMaster-S1/02-project.md) に従い、desktop コンテナの VS Code 統合端末で実行します。

```bash
s1 project new training mytraining
s1 mytraining train
s1 project new inference mycontroller --from mytraining
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

--sim は PC でのビルド・配置・実行を指定します。結果は /workspace/artifacts/s1-sim/mycontroller/ に保存します。

## 別の実験をホストから実行する

実験名で重み、ビルドに使ったソース、検証結果、走行記録をまとめます。リポジトリ直下で実行します。PC は ROS 2 Jazzy、rmw_zenoh_cpp、rosbag2 の MCAP、NumPy、PyYAML、CMake と C++17 を用意します。初回は [Lichtblick の準備](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) を済ませ、実機を使う場合は [Wi-Fi Launcher](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) を設定します。

```text
SIM 学習 → 未学習の128条件で評価 → C++ アプリの SIL
                                      ├→ Android ビルド → Wi-Fi 配布 → 機体内推論
                                      └→ PC で同じ重みを実行 → 浮上試験
各段階の ROS 2 トピック → Lichtblick の Live と MCAP 記録
```

```bash
name=goal-01
./sdk/s1 policy train "$name" --seed 43
./sdk/s1 policy sil "$name" --live
./sdk/s1 policy deploy "$name"
./sdk/s1 policy real "$name" --live
```

1. **train** で新しい実験を作ります。再学習時は名前を変えます。
2. **sil** は MuJoCo と ROS 2 を使います。評価全件の到達と接触ゼロを確認し、PC 版 C++ アプリの速度出力をシミュレーターに戻します。目標は前方 20 cm、左 10 cm です。到達と、位置更新を中断した際のゼロ出力を確認します。
   C++ 版の制御周期は 20 Hz、物理計算は 500 Hz、カメラは 10 Hz です。MCAP に車輪、IMU、表示灯、H.264、復号画像も記録します。初回は [ROS 2 の準備](../../../robot/s1/ros2/README.md) に従い、MuJoCo をインストールします。
3. **deploy** は SIL に合格した重みとソースのハッシュを照合し、ARMv7 版を作成します。機体のユーザーアプリ枠が上書きされるため、以前のアプリを再配布できるよう保管してください。
4. **real** は機体の一般ユーザー権限で推論します。実測の位置、車輪、診断と推論速度を照合し、ログでモデル ID と正常終了を確認します。車輪への指令は送りません。

一括実行は新しい名前で `./sdk/s1 policy run goal-02 --seed 44` を使います。実機配布と推論確認まで行う場合は `./sdk/s1 policy run goal-03 --wifi --live` を使います。画面を開かず実行する場合は `--live` を省きます。記録はどちらでも残ります。

### 四輪を浮かせて実出力を確認する

四輪を浮かせて固定し、周囲を空け、別の操縦アプリやゲートウェイを終了します。異常時に電源を切れる状態で実施してください。前の real が成功した同じ実験と機体を指定します。

```bash
./sdk/s1 policy bench "$name" --raised --live
```

Launcher の機体内アプリ実行と実出力試験は排他です。bench では SIL と同じ PC バイナリを使い、前方 20 cm の目標に対する速度を最大 0.075 m/s に制限し、約 0.32 秒間だけ ROS 2 から送ります。停止指令を送り、車輪の角度変化と停止を確認します。地上での目標到達は試験範囲外です。

### ログを比較する

`dev-env/artifacts/s1-training/実験名/` に保存します。評価は evaluation.json、各段階の合格結果は sil.json、deployment.json、real.json、bench.json です。失敗時は段階名と日時のフォルダーで report.json と機体推論時の device.log を確認します。

MCAP Navigator の recordings → s1-training → 実験名 → 段階名と日時 → recording で recording_0.mcap を開きます。Live と同じ画面構成で、Goal の距離、Velocity の推論速度、Wheels の実測値を比較します。bench では /rl/cmd_vel が推論値、/cmd_vel が制限後の出力、/sdk/ack が応答です。/sdk/watchdog も確認します。

## 学習器だけを使ったオフライン検証

リポジトリのルートで実行します。学習には Python 3 と NumPy、推論の比較テストには C++17 対応の g++ が必要です。動作確認には Python 3.12 と NumPy 1.26.4 を使いました。

```bash
rl=sdk/sim/learning/s1
run=dev-env/artifacts/s1-policy-example
python3 "$rl/train.py" train --output "$run" --seed 42
python3 "$rl/train.py" evaluate "$run" --episodes 128 --seed 123
python3 "$rl/train.py" export "$run" --header "$run/weights.hpp"
python3 "$rl/test_policy.py"
```

`train` は新しいディレクトリを作ります。実験ごとに `run` を変えてください。学習終了時にヘッダーも出力するため、`export` は再出力時に使います。

| ファイル | 確認する内容 |
| --- | --- |
| metrics.jsonl | 各世代の集団平均報酬と固定検証セットでの最高報酬 |
| manifest.json | シード、個体数、世代数、評価結果、NumPy バージョン、重みファイルの SHA-256 |
| policy.npy | 32 個の float32 重み。評価と再出力時にハッシュ、型、形状、有限値を確認 |
| weights.hpp | 推論時に組み込む W1 と W2 |

同梱の重みを再現したい場合は `cmp "$run/weights.hpp" "$rl/weights.hpp"` で比較できます。実験用のヘッダーは policy sil が実験フォルダー内に生成します。SDK 同梱の重みは変更しません。

## 学習の仕組み

```text
目標と自己位置（odom）
        ↓ 車体座標に変換
     観測 2 要素 → 全結合 8 → 全結合 2 → 前後・左右の速度
        ↑                                      ↓
        └──── S1 Simulation ← 四輪への速度配分 ───┘
                      ↓ エピソード報酬
             上位個体から次世代の分布を更新
```

学習と 128 条件の評価には軽量な `s1_ros2.simulation.Simulation` を使います。4 m 四方の室内で、初期位置の各軸を ±0.8 m、目標までの距離を 0.15～0.85 m とし、初期方位と目標方向を変えます。1 試行は最長 16 秒です。目標から 5 cm 以内で成功、壁への接触で失敗として終了します。

- 観測は車体から目標への変位を大きい方の値（距離または 0.20 m）で割ったベクトルです。前方を +x、左を +y とします。
- 2 層とも活性化関数は tanh、バイアスはありません。各軸の速度上限は 0.08 m/s、ヨー角速度はゼロです。目標範囲内では停止します。
- 各ステップの報酬は `(直前距離 − 現在距離) / 初期距離 − (Δt / 16) × (現在距離 / 初期距離 + 0.05)` です。到達時に 1 を加え、接触時に 2 を引きます。
- 交差エントロピー法で方策を探索します。既定では 20 世代、各世代 24 個体が共通の 6 課題を走り、上位 4 個体から重みの平均と標準偏差を更新します。固定の検証用 10 課題で最良の重みを保存します。規模は `--generations`、`--population`、`--batch` で変更できます。

学習の刻みは 0.25 秒、評価は 0.10 秒です。シード 42 で 2 回学習し、両方の policy.npy の SHA-256 が一致しました。同梱モデルのシミュレーション結果を示します。

| 評価シード | 成功 | 壁接触 | 平均所要時間 | 終了時の平均残距離 |
| --- | ---: | ---: | ---: | ---: |
| 20261214 | 64 / 64 | 0 | 5.23 秒 | 4.71 cm |
| 123 | 128 / 128 | 0 | 5.01 秒 | 4.74 cm |

この課題は障害物のない平面上の短距離移動に限定しています。実機のスリップ、測位誤差、通信遅延や障害物回避の性能はこの評価では確認できません。`test_policy.py` は CPU の Python と C++ の出力を 150 組の入力で比較し、学習の再現性、到達率、停止、破損データの拒否も確認します。

## Lichtblick で走行を確認する

ROS 2 Jazzy と S1 の ROS 2 ワークスペースを読み込みます。MCAP 出力には rosbag2_py、MCAP ストレージプラグイン、xacro、SciPy と各 ROS メッセージが必要です。次の例では構築済みワークスペースを使います。

```bash
source /opt/ros/jazzy/setup.bash
source dev-env/artifacts/s1-ros2-jazzy/install/local_setup.bash
python3 "$rl/train.py" replay "$run" --bag "$run/replay" --seed 20261214
ros2 bag info "$run/replay"
```

Lichtblick で `$run/replay/replay_0.mcap` を開き、3D パネルの固定座標を `odom` にします。S1 の URDF に基づく `/tf_static`、`/tf` と `/joint_states` を同梱しています。次の 4 項目を時系列で比較してください。

| Topic | 型 | 見方 |
| --- | --- | --- |
| /rl/goal | geometry_msgs/msg/Point | odom 上の目標 x, y（m） |
| /odom | nav_msgs/msg/Odometry | odom 上の車体位置と姿勢 |
| /rl/distance | std_msgs/msg/Float32 | 目標までの距離（m） |
| /rl/cmd_vel | geometry_msgs/msg/Twist | base_link 上の linear.x, linear.y（m/s） |

既定シードでは最終距離が約 0.0483 m となり、最後の速度が両軸ともゼロになることを確認できます。別の目標を見るには `--seed` と `--bag` の出力先を変えます。

## 同梱モデルでの手動試験

以下は SDK 同梱の重みを使う個別の開発例です。実験で学習した重みの検証には冒頭の policy コマンドを使います。

```mermaid
flowchart LR
 A[PC で学習] --> B[weights.hpp]
 B --> C[Android ARMv7 アプリ]
 D[ROS 2 /odom] -->|Zenoh| C
 E[ROS 2 /rl/goal] -->|Zenoh| C
 C --> F[CPU スカラーまたは ARM NEON]
 F --> G[ROS 2 /rl/cmd_vel]
 G --> H[Lichtblick]
```

PC の ROS 2 Jazzy 環境で次を実行します。PC ではスカラー推論を使用します。試験は独立した Zenoh ルーターで目標と模擬位置を配信し、到達と位置更新が途絶えた場合のゼロ出力を検証します。

```bash
sdk/tools/s1-policy-test
./sdk/s1 app-build sdk/sim/learning/s1/onboard s1_policy
```

機体は ROS 2 トピック対応の Launcher が必要です。推論アプリは通常のユーザー権限で動作します。graphics グループの追加は不要です。

Wi-Fi 配布で現在のユーザーアプリ枠を置き換えます。端末 A で起動し、端末 B で目標を送ります。既定の名前空間を使います。

```bash
# A
./sdk/s1 launch sdk/sim/learning/s1/onboard s1_policy --seconds 30
```

```bash
# B
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic pub --times 3 /rl/goal geometry_msgs/msg/Point '{x: 0.2, y: 0.0, z: 0.0}'
./sdk/s1 ros2 topic echo /rl/cmd_vel geometry_msgs/msg/Twist
```

目標は odom 座標系の絶対位置です。推論アプリは最後の目標を保持し、約 20 Hz で 400 回、速度候補を配信します。目標未受信、位置受信から 200 ms 以上経過、目標まで 5 cm 以内、終了時はゼロです。出力は確認用の /rl/cmd_vel に限り、車輪の /cmd_vel には接続しません。/rl/distance はオフライン再生専用です。

### 起動時の推論方式の選択

S1 の GC320 は 2D 描画用です。推論アプリは EGL の初期化を行わず、CPU のスカラー演算と ARM NEON の SIMD 演算を使います。VISION サービスの稼働状況に依存しません。

1. ARMv7 では Linux の補助ベクトルから NEON 対応を調べます。能力を確認できない場合はスカラー実装を使います。
2. 停止・短距離・全方向の 128 入力でスカラー実装と比較します。NEON では 4 要素を並列処理し、tanh を連分数で近似します。各軸の最大絶対誤差が 0.00001 m/s を超える場合や、有限値・速度上限・停止のチェックに失敗した場合はスカラー実装を使います。
3. 同じ 128 入力を 16 周ずつ処理し、実装の測定順序を交互に入れ替えて 7 回測ります。1 推論あたりの所要時間の中央値が短い方を使います。比較範囲はニューラルネットワークの計算と関数呼び出しで、位置の受信や速度の送信は含みません。

ログの `NEON parity` で最大誤差、`median_ns_per_inference` で各実装の所要時間（ns）、`backend` で最終選択（`CPU NEON` または `CPU scalar`）を確認できます。測定値は CPU の動作周波数や負荷によって変わります。

### 映像と推論を同時に試す

以下のどちらかを実行します。標準は 1280×720 の直接圧縮です。通信量を抑えたい場合は 640×360 を選ぶと GC320 が縮小処理を担当します。両方とも Hantro H1 が圧縮します。上の端末 B から目標を送信し、速度候補を観察します。このモデルは位置と目標を入力に使い、画像は監視用に配信します。

```bash
./sdk/s1 launch sdk/sim/learning/s1/onboard s1_policy --camera 60 --seconds 30
./sdk/s1 launch sdk/sim/learning/s1/onboard s1_policy --camera 60 --camera-size 640x360 --seconds 30
```

実機で 128 入力の最大絶対誤差は約 0.000000040 m/s でした。測定例はスカラー 1,929 ns、NEON 473 ns で、NEON を選択しました。ROS 2 の圧縮パケットと復号画像は、各解像度で 60 件ずつ確認しました。実車への走行指令は送っていません。
