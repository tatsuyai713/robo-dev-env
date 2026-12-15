# 05　SIL・GUI・MCAP

[Microduck アプリの SIL と実機転送](../Microduck/06-microduck-app.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../Microduck/04-robotd.md)

## Lockstep SIL

`sdk/sim/sil.py` が MuJoCo の `InvertedPendulum-v5` を進め、標準入出力で 選択した C++ 実行ファイル（既定は `artifacts/bin/pendulum/balance`） と step ID を照合します。制御側の応答期限は実時間 2 秒です。シミュレーション時刻は整数 ns で進み、物理モデルを reset すると episode ID が増えます。既定は描画なしで 500 ステップです。記録時は既定で毎秒 100 ステップまでに抑え、停止後に step ID の連続性と各必須トピックの件数を検証します。

```bash
./scripts/workspace exec dev ./scripts/run-sil artifacts/sil-seed42 --steps 200 --seed 42 --realtime
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info artifacts/sil-seed42
./scripts/workspace exec dev ./scripts/replay artifacts/sil-seed42
```

| ROS 2 トピック | 型 | 内容 |
|---|---|---|
| `/sil/joint_states` | `sensor_msgs/msg/JointState` | シミュレーション時刻付き関節位置・速度 |
| `/sil/clock` | `rosgraph_msgs/msg/Clock` | シミュレーション時刻 |
| `/sil/step` | `std_msgs/msg/String` | JSON v1 の step、episode、seed、結果状態、requested/applied action、reward、終了理由 |
| `/sil/lwrcl_status` | `std_msgs/msg/String` | lwrcl 診断ノード起動時の heartbeat |

`rosbag2_storage_mcap` が ROS 2 CDR を Zstd チャンク圧縮で保存します。bag の受信時刻と `JointState.header.stamp` や `sim_time_ns` は用途が異なります。欠損の確認には `/sil/step` の step ID を用います。単一の実行でディレクトリが一つ作られます。再生は `/replay/*` にリマップします。別プロセスで記録する場合は Ctrl+C で停止し、`metadata.yaml` の生成を待ちます。

## lwrcl と ROS 2 の疎通

```bash
./scripts/workspace --profile lwrcl up -d --build lwrcl
./scripts/workspace logs -f lwrcl
# 別の端末
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 topic echo --once /sil/lwrcl_status std_msgs/msg/String
```

KDE の端末から診断ノードを起動する場合は `./scripts/run-lwrcl-diagnostic` を使用します。
lwrcl と ROS 2 は起動時に同じ router と ROS ドメインを使います。`lwrcl` のプロファイルは Zenoh、CDR、lwrcl をソースから構築します。

## Lichtblick で SIL をライブ観測

1. [Lichtblick](https://127.0.0.1:8080/) を開きます。Lichtblick は同じホスト・ポートの `/live` から Foxglove WebSocket に接続します。
2. KDE のアプリメニューから **MuJoCo SIL** を起動します。ホストのターミナルでは `./scripts/run-dev sil` でも起動できます。既定は 1,500 ステップで、MuJoCo のウィンドウを開いて MCAP を記録します。
3. **Topics** で `/sil/joint_states`、`/sil/clock`、`/sil/step` を確認します。**Plot** パネルでは、例として `/sil/joint_states.position[1]` に倒立振子の角度が表示されます。

Lichtblick Desktop から直接接続する場合は **Foxglove WebSocket** を選び、`wss://127.0.0.1:8765` を指定します。ポートを変更した場合は `.env` の `FOXGLOVE_PORT` に合わせます。リアルタイムモードは壁時計に合わせてステップを進めます。描画や計算が周期に収まらない場合はシミュレーションが遅くなります。

## Lichtblick で MCAP を閲覧

[MCAP Navigator](https://127.0.0.1:8081/) の左ペインから保存済みの `.mcap` を選びます。ライブ画面と同時に利用できます。`artifacts/` は読み取り専用でマウントされます。別ポートを使用する場合は `.env` の `LICHTBLICK_PORT` と `MCAP_NAVIGATOR_PORT` を変更します。外部の公開データで試すには [公開 MCAP サンプル](07-public-mcap.md) を参照してください。

## KDE / Selkies GUI

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

ブラウザで [KDE デスクトップ](https://127.0.0.1:6443/) を開きます。ログインユーザーはホストのユーザー名、パスワードはセットアップ時に入力したものです。証明書は 開発用 CA が署名した証明書です。KDE の端末で次を実行します。

```bash
cd /workspace
./scripts/run-sil artifacts/gui-01 --gui --realtime
ros2 launch /sdk/sim/view.launch.py
```

RViz を先に起動する場合は別ターミナルを使います。Fixed Frame を `world` に設定し、RobotModel を追加して `/robot_description` を選択すると倒立振子を表示できます。KDE の GUI は Selkies WebRTC で配信されます。

[containers/webtop/](../../../../containers/webtop/README.md) に取り込んだ Webtop ソースを直接編集できます。ローカルのユーザー Dockerfile が ROS 2 と開発ツールを同じイメージに導入し、KDE のアプリメニューに `Robot Development Terminal`、`MuJoCo SIL`、`Microduck SIL` を追加します。Compose の開発用 Zenoh router は内部ネットワークを利用し、GUI、Lichtblick、Foxglove はホストの loopback に公開されます。

Lichtblick、Isaac Lab、ROS 2 コンテナは同じワークスペースの `artifacts/` を参照します。Isaac Lab の GPU コンテナはホストから `scripts/isaac` で実行します。同じ ROS ドメインで複数の SIL を同時に動かす場合は、各実行に別の `ROS_DOMAIN_ID` を設定してください。

## コンテナ内で手動実行

```bash
./scripts/run-dev start
./scripts/run-dev shell
# 以降は dev コンテナのシェル内
./scripts/run-sil artifacts/sil-run
```


### KDE の画面配信と NVENC

Linux では初回の `./scripts/run-dev setup` で NVIDIA Container Toolkit と NVIDIA ドライバーの DRM レンダーノードを検出し、[Desktop 用 Compose 設定](../../../../compose.desktop-nvidia.yaml) を選ぶ。KDE イメージ作成後、同じ GPU 設定の一時コンテナで H.264 を 1440×900、30 フレーム実際にエンコードする。ヘッドレス専用セットアップは対象外。通常の `gui` は再ビルドや試験を行わず、初回から自動選択したエンコーダーで配信する。Xvfb 上の KWin の画面合成を停止し、透過やウィンドウのアニメーションによる CPU 負荷を抑える。

```bash
# 初回テストだけを再実行
./scripts/workspace check-encoder
# KDE にブラウザで接続してから実際の配信方式を確認
./scripts/workspace logs --no-color desktop | grep 'Stream settings active' | tail -1
```

配信ログの `Encoder: NVENC` が有効化の目印。NVIDIA のデバイスがない場合は CPU の x264 を使用する。NVENC を検出した後で圧縮試験に失敗した場合はセットアップをエラー終了する。自動判定を変更する場合はホストで `export ROBOT_DESKTOP_ENCODER=software` または `export ROBOT_DESKTOP_ENCODER=nvenc` を設定してからセットアップと起動を行う。後者は NVIDIA のデバイスが見つからない場合に停止する。`unset ROBOT_DESKTOP_ENCODER` で自動判定に戻る。設定変更時は Desktop コンテナが再作成されるので、作業を保存しておく。

### Chrome の WebGL

ホストの Docker が NVIDIA GPU を CDI または NVIDIA ランタイムとして公開している場合、`scripts/workspace` は `compose.browser-nvidia.yaml` を追加します。ブラウザは ANGLE と Vulkan で WebGL を処理し、仮想 X11 への合成は CPU が担当します。これは KDE 全体や MuJoCo のネイティブウィンドウの GPU 化とは別の設定です。

KDE で Microduck の 3D パネルを開き、ホストの `dev-env` で `./scripts/check-browser-gpu` を実行すると、Chrome の GPU プロセスと NVIDIA デバイスの接続、GPU 全体の使用状況が分かります。明示指定は `ROBOT_BROWSER_GPU=nvidia ./scripts/run-dev gui`、ソフトウェア描画は `ROBOT_BROWSER_GPU=software ./scripts/run-dev gui` です。切替時はブラウザが再作成されるため、作業を保存してから実行します。
