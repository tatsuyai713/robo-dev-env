# RoboMaster S1 の目標到達と強化学習

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 実機なしでプロジェクトを作る

[02 の手順](../../../../dev-env/docs/MD/User/RoboMaster-S1/02-project.md) に従い、desktop コンテナの VS Code の統合ターミナルで実行します。

```bash
s1 project new training mytraining
s1 mytraining train
s1 project new inference mycontroller --from mytraining
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

--sim を付けると、ビルド、配置、実行を PC の上で行います。結果は /workspace/artifacts/s1-sim/mycontroller/ に保存されます。

## 別の実験をホストから実行する

重み、ビルドに使ったソース、検証結果、走行記録は、実験名ごとにまとめて扱います。コマンドはリポジトリ直下で実行します。PC には ROS 2 Jazzy、rmw_zenoh_cpp、rosbag2 の MCAP、NumPy、PyYAML、CMake と C++17 を用意しておきます。初回は [Lichtblick の準備](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) を済ませ、実機を使う場合は [Wi-Fi Launcher](../../../../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) も設定してください。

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

1. train で新しい実験を作ります。学習し直すときは、名前を変えてください。
2. sil は MuJoCo と ROS 2 を使う試験です。評価の全件で目標に到達し、接触がゼロであることを確かめ、PC 版 C++ アプリの速度出力をシミュレーターに戻します。目標は前方 20 cm、左 10 cm です。そこへ到達することと、位置の更新を止めたときに出力がゼロになることを調べます。
   C++ 版の制御周期は 20 Hz、物理計算は 500 Hz、カメラは 10 Hz です。MCAP には車輪、IMU、表示灯、H.264、復号画像も記録されます。初回は [ROS 2 の準備](../../../robot/s1/ros2/README.md) に従って、MuJoCo をインストールしてください。
3. deploy は、SIL に合格した重みとソースのハッシュを照合してから、ARMv7 版を作ります。機体のユーザーアプリ枠が上書きされるので、以前のアプリは再配布できるように保管しておいてください。
4. real は、機体の一般ユーザー権限で推論を実行します。実測の位置、車輪、診断と推論速度を照合し、ログでモデル ID と正常終了を確かめます。車輪への指令は送りません。

一括で実行するには、新しい名前を付けて `./sdk/s1 policy run goal-02 --seed 44` を使います。実機への配布と推論の確認まで進める場合は `./sdk/s1 policy run goal-03 --wifi --live` です。画面を開かずに実行したいときは `--live` を省きます。どちらの場合も記録は残ります。

### 四輪を浮かせて実出力を確認する

四輪を浮かせた状態で機体を固定し、周囲を空けて、別の操縦アプリやゲートウェイを終了しておきます。異常があれば電源を切れるようにしてから実行してください。**注意｜次のコマンドを実行すると実機の車輪が動きます。**実験と機体には、前の real が成功したものと同じものを指定します。

```bash
./sdk/s1 policy bench "$name" --raised --live
```

Launcher による機体内でのアプリ実行と、この実出力試験は、同時にはできません。bench は SIL と同じ PC バイナリを使い、前方 20 cm の目標に対する速度を最大 0.075 m/s に制限して、約 0.32 秒間だけ ROS 2 から送ります。その後に停止指令を送り、車輪の角度が変化したことと、止まったことを確かめます。地上で目標へ到達できるかどうかは、この試験の範囲外です。

### ログを比較する

ログは `dev-env/artifacts/s1-training/実験名/` に保存されます。評価は evaluation.json に、各段階の合格結果は sil.json、deployment.json、real.json、bench.json に入ります。失敗したときは、段階名と日時の付いたフォルダにある report.json と、機体推論時の device.log を調べます。

MCAP Navigator で recordings → s1-training → 実験名 → 段階名と日時 → recording とたどり、recording_0.mcap を開きます。画面構成は Live と同じなので、Goal の距離、Velocity の推論速度、Wheels の実測値を見比べます。bench の記録では、/rl/cmd_vel が推論値、/cmd_vel が制限後の出力、/sdk/ack が応答です。/sdk/watchdog も合わせて見てください。

## 学習器だけを使ったオフライン検証

リポジトリ直下で実行します。学習には Python 3 と NumPy、推論の比較テストには C++17 対応の g++ が必要です。動作確認には Python 3.12 と NumPy 1.26.4 を使いました。

```bash
rl=sdk/sim/learning/s1
run=dev-env/artifacts/s1-policy-example
python3 "$rl/train.py" train --output "$run" --seed 42
python3 "$rl/train.py" evaluate "$run" --episodes 128 --seed 123
python3 "$rl/train.py" export "$run" --header "$run/weights.hpp"
python3 "$rl/test_policy.py"
```

`train` は新しいディレクトリを作るので、実験ごとに `run` を変えてください。ヘッダーは学習が終わった時点でも出力されるため、`export` を使うのは出力し直すときです。

| ファイル | 確認する内容 |
| --- | --- |
| metrics.jsonl | 各世代の集団平均報酬と固定検証セットでの最高報酬 |
| manifest.json | シード、個体数、世代数、評価結果、NumPy バージョン、重みファイルの SHA-256 |
| policy.npy | 32 個の float32 重み。評価と再出力時にハッシュ、型、形状、有限値を確認 |
| weights.hpp | 推論時に組み込む W1 と W2 |

同梱の重みを再現できたかどうかは、`cmp "$run/weights.hpp" "$rl/weights.hpp"` で比べられます。実験用のヘッダーは、policy sil が実験フォルダの中に生成します。SDK 同梱の重みは書き換えません。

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

学習と 128 条件の評価には軽量な `s1_ros2.simulation.Simulation` を使います。環境は 4 m 四方の室内で、初期位置は各軸 ±0.8 m、目標までの距離は 0.15～0.85 m の範囲とし、初期方位と目標方向を変えます。1 試行は最長 16 秒で、目標から 5 cm 以内に入れば成功、壁に接触すれば失敗として終了します。

- 観測は、車体から目標への変位を、距離と 0.20 m のうち大きいほうの値で割ったベクトルです。前方を +x、左を +y とします。
- 活性化関数は 2 層とも tanh で、バイアスはありません。各軸の速度上限は 0.08 m/s、ヨー角速度はゼロです。目標の範囲内に入ると停止します。
- 各ステップの報酬は `(直前距離 − 現在距離) / 初期距離 − (Δt / 16) × (現在距離 / 初期距離 + 0.05)` です。到達時に 1 を加え、接触時に 2 を引きます。
- 方策は交差エントロピー法で探索します。既定では 20 世代で、各世代の 24 個体が共通の 6 課題を走り、上位 4 個体から重みの平均と標準偏差を更新します。保存するのは、固定の検証用 10 課題で最良だった重みです。規模は `--generations`、`--population`、`--batch` で変えられます。

時間の刻みは、学習が 0.25 秒、評価が 0.10 秒です。シード 42 で 2 回学習したところ、両方の policy.npy の SHA-256 が一致しました。次の表は、同梱モデルのシミュレーション結果です。

| 評価シード | 成功 | 壁接触 | 平均所要時間 | 終了時の平均残距離 |
| --- | ---: | ---: | ---: | ---: |
| 20261214 | 64 / 64 | 0 | 5.23 秒 | 4.71 cm |
| 123 | 128 / 128 | 0 | 5.01 秒 | 4.74 cm |

この課題は、障害物のない平面上の短距離移動に限っています。そのため、実機のスリップ、測位誤差、通信遅延や、障害物回避の性能は、この評価では分かりません。`test_policy.py` は、CPU の Python と C++ の出力を 150 組の入力で比べるほか、学習の再現性、到達率、停止、破損データの拒否も検査します。

## Lichtblick で走行を確認する

先に ROS 2 Jazzy と S1 の ROS 2 ワークスペースを読み込みます。MCAP を出力するには rosbag2_py、MCAP ストレージプラグイン、xacro、SciPy と各 ROS メッセージが必要です。次の例では、構築済みのワークスペースを使っています。

```bash
source /opt/ros/jazzy/setup.bash
source dev-env/artifacts/s1-ros2-jazzy/install/local_setup.bash
python3 "$rl/train.py" replay "$run" --bag "$run/replay" --seed 20261214
ros2 bag info "$run/replay"
```

Lichtblick で `$run/replay/replay_0.mcap` を開き、3D パネルの固定座標を `odom` にします。記録には、S1 の URDF に基づく `/tf_static`、`/tf` と `/joint_states` も入っています。次の 4 項目を時系列で見比べてください。

| Topic | 型 | 見方 |
| --- | --- | --- |
| /rl/goal | geometry_msgs/msg/Point | odom 上の目標 x, y（m） |
| /odom | nav_msgs/msg/Odometry | odom 上の車体位置と姿勢 |
| /rl/distance | std_msgs/msg/Float32 | 目標までの距離（m） |
| /rl/cmd_vel | geometry_msgs/msg/Twist | base_link 上の linear.x, linear.y（m/s） |

既定のシードでは、最終距離が約 0.0483 m になり、最後の速度は両軸ともゼロになります。別の目標を見たいときは、`--seed` と `--bag` の出力先を変えてください。

## 同梱モデルでの手動試験

ここからは、SDK 同梱の重みを使う個別の開発例です。実験で学習した重みを検証するときは、冒頭の policy コマンドを使ってください。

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

PC の ROS 2 Jazzy 環境で次を実行します。PC ではスカラー推論を使います。試験は、独立した Zenoh ルーターで目標と模擬位置を配信し、目標へ到達することと、位置の更新が途絶えたときに出力がゼロになることを検証します。

```bash
sdk/tools/s1-policy-test
./sdk/s1 app-build sdk/sim/learning/s1/onboard s1_policy
```

機体には、ROS 2 トピックに対応した Launcher が必要です。推論アプリは通常のユーザー権限で動きます。graphics グループの追加は要りません。

次の手順では、Wi-Fi 配布で現在のユーザーアプリ枠を置き換えます。端末 A でアプリを起動し、端末 B から目標を送ります。名前空間は既定のものを使います。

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

目標は odom 座標系の絶対位置で指定します。推論アプリは最後に受けた目標を保持し、約 20 Hz で 400 回、速度候補を配信します。目標をまだ受信していないとき、位置の受信から 200 ms 以上たったとき、目標まで 5 cm 以内のとき、終了するときは、出力がゼロになります。出力先は確認用の /rl/cmd_vel だけで、車輪の /cmd_vel にはつなぎません。/rl/distance はオフライン再生専用です。

### 起動時の推論方式の選択

S1 の GC320 は 2D 描画用です。推論アプリは EGL を初期化せず、CPU のスカラー演算と ARM NEON の SIMD 演算を使うので、VISION サービスが動いているかどうかには左右されません。

1. ARMv7 では、Linux の補助ベクトルを見て NEON に対応しているかを調べます。対応を確かめられない場合は、スカラー実装を使います。
2. 停止、短距離、全方向の 128 入力で、NEON 実装の出力をスカラー実装と比べます。NEON 実装は 4 要素を並列に処理し、tanh を連分数で近似しています。各軸の最大絶対誤差が 0.00001 m/s を超えた場合や、有限値、速度上限、停止のチェックに失敗した場合は、スカラー実装を使います。
3. 同じ 128 入力を 16 周ずつ処理し、実装を測る順序を交互に入れ替えながら 7 回測ります。1 推論あたりの所要時間の中央値が短いほうを使います。測るのはニューラルネットワークの計算と関数呼び出しの時間で、位置の受信や速度の送信は含みません。

ログの `NEON parity` に最大誤差、`median_ns_per_inference` に各実装の所要時間（ns）、`backend` に最終的な選択（`CPU NEON` または `CPU scalar`）が出ます。測定値は CPU の動作周波数や負荷によって変わります。

### 映像と推論を同時に試す

下のどちらかを実行します。標準では 1280×720 のまま直接圧縮します。通信量を抑えたい場合は 640×360 を選ぶと、GC320 が縮小を受け持ちます。圧縮するのはどちらも Hantro H1 です。起動したら、上の端末 B から目標を送り、速度候補を観察します。このモデルの入力は位置と目標で、画像は監視用に配信しています。

```bash
./sdk/s1 launch sdk/sim/learning/s1/onboard s1_policy --camera 60 --seconds 30
./sdk/s1 launch sdk/sim/learning/s1/onboard s1_policy --camera 60 --camera-size 640x360 --seconds 30
```

実機で測ったところ、128 入力の最大絶対誤差は約 0.000000040 m/s でした。所要時間の測定例はスカラー 1,929 ns、NEON 473 ns で、NEON が選ばれました。ROS 2 の圧縮パケットと復号画像は、各解像度で 60 件ずつ確かめました。この試験で、実車への走行指令は送っていません。
